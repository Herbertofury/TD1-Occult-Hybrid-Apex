"""Read-only mod discovery and DBPF/TS4Script metadata for a bound Sims profile."""

from collections import Counter, OrderedDict, defaultdict
from contextlib import contextmanager
import fnmatch
from functools import lru_cache
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import re
import stat
import struct
from threading import Lock
import zipfile
import zlib


_EXTENSIONS = {'.package': 'package', '.ts4script': 'script', '.dll': 'native',
               '.cfg': 'config', '.ini': 'config', '.json': 'config'}
_MAX_TREE_ENTRIES = 500_000
_MAX_PATH = 512
_MAX_TEXT = 65_536
_MAX_SCRIPT_BYTES = 64 * 1024**2
_MAX_SCRIPT_MEMBERS = 20_000
_MAX_INDEX_ROWS = 1_000_000
_MAX_CACHED_ROWS = 250_000
_MAX_HASH_BYTES = 16 * 1024**3
_MAX_RESOURCE_BYTES = 32 * 1024**2
_INDEX_HEADER = struct.Struct('<24I')
_U32 = struct.Struct('<I')
_ZIP_EOCD = struct.Struct('<4s4H2IH')
_TGI = re.compile(r'[0-9a-f]{8}:[0-9a-f]{8}:[0-9a-f]{16}', re.I)
_VERSION = re.compile(r'\d{1,8}(?:[._-]\d{1,8}){1,4}(?:[a-z](?![a-z0-9]))?', re.I)
_PART = re.compile(r'[^<>:"/\\|?*\x00-\x1f\x7f]+')
_DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])', re.I)
_TYPES = {
    'casp': 0x034AEECB, 'stbl': 0x220557DA, 'cas-thumbnail': 0x3C1AF1F2,
    'modifier': 0xC5F6763E, 'hotspot': 0x8B18FF6E, 'sculpt': 0x9D1AB874,
    'preset': 0xEAA32ADD, 'gfx': 0x62ECC59A,
}
_FAMILIES = {
    'tyjokr': ('Tyjokr Color Sliders', r'tyjokr[_ .-]*color[_ .-]*sliders'),
    'simplicity': ('Simplicity CAS', r'simplicity[_ .-]*(?:cas|ui)(?![a-z0-9])|\bcas[_ .-]*simplicity'),
    'simmattically': ('SimMattically CAS UI Expansion', r'simmattically[_ .-]*cas[_ .-]*ui[_ .-]*expansion'),
    'maru': ('Maru Dynamic CAS Companion', r'dynamic[_ .-]*cas[_ .-]*companion'),
    'mccc': ('MC Command Center', r'(?:^|/)(?:mccc/|mccmdcenter(?:[_ /]|$)|mc_cmd_center\.|'
             r'mc_(?:career|cas|cheats|cleaner|clubs|control|dresser|gedcom|occult|population|pregnancy|tuner)\.ts4script$)'),
    'apex': ('Apex', r'(?:^|/)apex/|apex[_ .-]*(?:occult[_ .-]*hybrid|overlay)'),
    'hybrid': ('TwelfthDoctor1 Hybrid and occult unlocker',
               r'(?:^|/)hybrid/|lord[_ .-]*percival|twelfthdoctor1[_ .-]*occult[_ .-]*(?:hybrid|turnactions)|\[td1-ic\].*hybrid'),
    'crilender': ('Crilender CAS Unlocks', r'crilender[_ .-]*cas[_ .-]*unlocks|(?:^|/)cas[_ .-]*unlocks(?:/|\.)'),
}
_FAMILIES = {key: (title, re.compile(pattern, re.I))
             for key, (title, pattern) in _FAMILIES.items()}
_REVIEWED_RELEASES = {'simmattically': '0.4', 'mccc': '2026.6.0', 'tyjokr': '130-87'}
_PIN = Path('tools/compatibility/pack-1.130.87.json')
_PIN_SHA = 'd87666e857fd22dcf685f22f0f630db23326dc9b05a7fe5ad435eb56276ba7eb'


def _parts(path):
    if not isinstance(path, str) or not path or len(path) > _MAX_PATH:
        raise ValueError('Expected a bounded path relative to Mods.')
    parts = path.replace('\\', '/').split('/')
    if any(not _PART.fullmatch(part) or part in ('.', '..') or part.endswith(('.', ' '))
           or _DEVICE.fullmatch(part.partition('.')[0].rstrip()) for part in parts):
        raise ValueError('Expected a normal path relative to Mods.')
    return parts


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _checked(path, directory=False):
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Invalid profile binding.')
    try:
        for parent in reversed(path.parents):
            info = parent.lstat()
            if _linked(info) or not stat.S_ISDIR(info.st_mode):
                raise ValueError('Profile binding includes a linked or invalid directory.')
        info = path.lstat()
    except OSError:
        raise ValueError('Bound profile path is unavailable.') from None
    if _linked(info):
        raise ValueError('Linked profile paths are unsupported.')
    if directory and not stat.S_ISDIR(info.st_mode):
        raise ValueError('Expected a directory in the bound profile.')
    if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise ValueError('Expected a regular, unshared profile file.')
    return info


@lru_cache(maxsize=1)
def _win_path_getter():
    import ctypes
    from ctypes import wintypes

    getter = ctypes.WinDLL('kernel32', use_last_error=True).GetFinalPathNameByHandleW
    getter.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    getter.restype = wintypes.DWORD
    return getter


def _win_open_path(stream):
    import ctypes
    import msvcrt

    buffer = ctypes.create_unicode_buffer(32768)
    length = _win_path_getter()(msvcrt.get_osfhandle(stream.fileno()), buffer, len(buffer), 0)
    if not 0 < length < len(buffer):
        raise ValueError('Unable to verify the opened file path.')
    final = buffer.value
    if final.startswith('\\\\?\\UNC\\'):
        final = '\\\\' + final[8:]
    elif final.startswith('\\\\?\\'):
        final = final[4:]
    return Path(final)


def _open_posix(path):
    # Resolve each component against a directory descriptor without following links.
    directory = os.open(path.anchor, os.O_DIRECTORY | os.O_RDONLY)
    try:
        for component in path.parts[1:-1]:
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=directory)
            os.close(directory)
            directory = child
        handle = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
        return os.fdopen(handle, 'rb')
    finally:
        os.close(directory)


@contextmanager
def _binary(path, checked_stamp=None):
    before = _stamp(_checked(path)) if checked_stamp is None else checked_stamp
    try:
        stream = path.open('rb') if os.name == 'nt' else _open_posix(path)
        with stream:
            if os.name == 'nt' and _win_open_path(stream) != path:
                raise ValueError('Opened file resolves outside its bound path.')
            info = os.fstat(stream.fileno())
            opened = _stamp(info)
            # Windows lstat and fstat can report different creation/change timestamps.
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or opened[:4] != before[:4]:
                raise ValueError('Profile file changed before reading.')
            yield stream, before
            if _stamp(os.fstat(stream.fileno())) != opened or _stamp(_checked(path)) != before:
                raise ValueError('Profile file changed while reading.')
    except OSError:
        raise ValueError('Bound profile file could not be read.') from None


def _small_text(path):
    # A missing optional file, a linked file, and an invalid file are distinct.
    try:
        path.lstat()
    except FileNotFoundError:
        return None, 'missing'
    except OSError:
        return None, 'unavailable'
    try:
        with _binary(path) as (stream, identity):
            if identity[2] > _MAX_TEXT:
                return None, 'oversized'
            raw = stream.read(_MAX_TEXT + 1)
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            return raw.decode('utf-16'), 'read'
        return raw.decode('utf-8-sig'), 'read'
    except (UnicodeError, ValueError):
        return None, 'unreadable'


def _digest(stream, size):
    if size > _MAX_HASH_BYTES:
        raise ValueError('File exceeds the digest byte limit.')
    stream.seek(0)
    digest = hashlib.sha256()
    remaining = size
    while remaining:
        block = stream.read(min(remaining, 1024**2))
        if not block:
            raise ValueError('File changed during hashing.')
        digest.update(block)
        remaining -= len(block)
    return digest.hexdigest()


def _page(items, offset, limit):
    if offset < 0 or offset > _MAX_INDEX_ROWS or not 1 <= limit <= 200:
        raise ValueError('Offset must be 0–1000000 and limit 1–200.')
    end = offset + limit
    return {'items': items[offset:end], 'total': len(items), 'offset': offset,
            'next_offset': end if end < len(items) else None}


def _pattern(value):
    pieces = value.replace('\\', '/').split('/')
    if len(value) > _MAX_PATH or any(not piece or piece in ('.', '..') or
            any(char in piece for char in ':<>|[]"\0') for piece in pieces):
        raise ValueError('Unsupported PackedFile path pattern.')
    return tuple(re.compile(fnmatch.translate(piece.casefold())) for piece in pieces)


def _config(profile, root):
    text, state = _small_text(root / 'Resource.cfg')
    options, options_state = _small_text(profile / 'Options.ini')
    observed = defaultdict(set)
    for line in (options or '').splitlines():
        key, assignment, value = line.partition('=')
        key, value = key.strip().casefold(), value.strip()
        if assignment and key in ('modsdisabled', 'scriptmodsenabled'):
            observed[key].add(value)
    option_values = {}
    for key in ('modsdisabled', 'scriptmodsenabled'):
        option_values[key] = (observed[key] == {'1'} if observed[key] in ({'0'}, {'1'}) else None)

    rules, issues, priority = [], [], None
    for number, raw in enumerate((text or '').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(('#', '//', ';')):
            continue
        words = line.split(maxsplit=1)
        directive = words[0].casefold()
        value = words[1].strip() if len(words) == 2 else ''
        try:
            if directive == 'priority':
                priority = None
                if not re.fullmatch(r'-?\d{1,10}', value):
                    raise ValueError
                priority = int(value)
                if not -(2**31) <= priority < 2**31:
                    priority = None
                    raise ValueError
            elif directive == 'packedfile' and priority is not None and len(rules) < 256:
                matchers = _pattern(value)
                rules.append(({'line': number, 'priority': priority, 'pattern': value}, matchers))
            else:
                raise ValueError
        except ValueError:
            if len(issues) < 50:
                issues.append({'line': number, 'reason': 'Unsupported or malformed directive.'})
    if issues:
        state = 'partial'
    version, version_state = _small_text(profile / 'GameVersion.txt')
    version = (version or '').strip('\x00 \n\r\t')
    return {'state': state, 'rules': rules, 'issues': issues, 'options_state': options_state,
            'options': option_values,
            'profile_game_version': version if _VERSION.fullmatch(version) else None,
            'profile_game_version_state': version_state}


def _load_state(config, path, kind):
    disabled = config['options']['modsdisabled']
    if kind == 'package':
        relative = path.casefold().split('/')
        matched = [row for row, patterns in config['rules'] if len(relative) == len(patterns)
                   and all(pattern.fullmatch(part) for pattern, part in zip(patterns, relative))]
        priorities = sorted({row['priority'] for row in matched}, reverse=True)
        eligible = None if config['state'] != 'read' else bool(matched)
        result = {'matching_lines': [row['line'] for row in matched[:20]],
                  'config_matches_total': len(matched),
                  'declared_priorities': priorities,
                  'priority': priorities[0] if len(priorities) == 1 and eligible else None,
                  'priority_ambiguous': len(priorities) > 1}
    elif kind == 'script':
        eligible = path.count('/') <= 1
        result = {'script_depth': path.count('/'), 'script_depth_limit': 1,
                  'scripts_enabled': config['options']['scriptmodsenabled']}
    else:
        return {'status': 'auxiliary_file', 'eligible': None}

    scripts_disabled = kind == 'script' and result['scripts_enabled'] is False
    settings_known = disabled is not None and (kind == 'package' or result['scripts_enabled'] is not None)
    status = 'indeterminate'
    if disabled or scripts_disabled:
        status = 'disabled_in_options'
    elif eligible is False:
        status = 'outside_loading_rules'
    elif eligible and settings_known:
        status = 'eligible'
    result.update(status=status, eligible=eligible)
    return result


def _scan(root):
    entries, skipped, stack, count = [], Counter(), [root], 0
    while stack:
        directory = stack.pop()
        try:
            info = _checked(directory, directory=True)
            with os.scandir(directory) as files:
                batch = list(islice(files, _MAX_TREE_ENTRIES - count + 1))
            if _stamp(_checked(directory, directory=True)) != _stamp(info):
                skipped['changed_directories'] += 1
                continue
        except (OSError, ValueError):
            skipped['unavailable_directories'] += 1
            continue
        count += len(batch)
        if count > _MAX_TREE_ENTRIES:
            raise ValueError('The Mods inventory exceeds the supported tree size.')
        for entry in batch:
            path = Path(entry.path)
            try:
                if entry.is_symlink() or (os.name == 'nt' and
                        _linked(entry.stat(follow_symlinks=False))):
                    skipped['linked_entries'] += 1
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(path)
                    continue
                kind = _EXTENSIONS.get(path.suffix.casefold())
                if kind is None or not entry.is_file(follow_symlinks=False):
                    continue
                relative = path.relative_to(root).as_posix()
                _parts(relative)
                entries.append((relative, kind, entry.stat(follow_symlinks=False).st_size))
            except (OSError, ValueError):
                skipped['unavailable_entries'] += 1
    return sorted(entries, key=lambda row: (row[0].casefold(), row[0])), dict(skipped)


def _families(path):
    return [key for key, (_, pattern) in _FAMILIES.items() if pattern.search(path)]


def _version_labels(path):
    return sorted({match[0] for match in _VERSION.finditer(path)
                   if match.start() == 0 or path[match.start() - 1] in 'vV_ -'})[:8]


def _row(config, path, kind, size):
    families = _families(path)
    row = {'path': path, 'kind': kind, 'bytes': size, 'families': families,
           'version_labels': _version_labels(path), 'load': _load_state(config, path, kind)}
    if 'tyjokr' in families and 'classic' in path.casefold():
        row['edition_label'] = 'Classic'
    return row


def _package(stream, file_size):
    """Read only the DBPF header and index, using the Apex catalog layout."""
    raw = stream.read(_INDEX_HEADER.size)
    if len(raw) != _INDEX_HEADER.size or raw[:4] != b'DBPF':
        raise ValueError('Not a DBPF package.')
    header = _INDEX_HEADER.unpack(raw)
    major, minor = header[1:3]
    count, start, length = header[9], header[16] or header[10], header[11]
    if major != 2 or minor not in (0, 1) or count > _MAX_INDEX_ROWS:
        raise ValueError('Unsupported DBPF version or index row count.')
    version = '{}.{}'.format(major, minor)
    if not count and not length and not start and file_size == _INDEX_HEADER.size:
        return version, {}
    if not count or start < _INDEX_HEADER.size or not 4 <= length <= 32 * count + 16:
        raise ValueError('Invalid DBPF index bounds.')
    if start + length > file_size:
        raise ValueError('DBPF index extends beyond the file.')
    stream.seek(start)
    raw = stream.read(length)
    if len(raw) != length:
        raise ValueError('Truncated DBPF index.')
    cursor = 0

    def integer():
        nonlocal cursor
        if cursor + 4 > length:
            raise ValueError('Truncated DBPF index row.')
        value = _U32.unpack_from(raw, cursor)[0]
        cursor += 4
        return value

    flags = integer()
    if flags & ~7:
        raise ValueError('Unknown DBPF shared-index flags.')
    shared = [integer() if flags & (1 << field) else None for field in range(3)]
    entries = {}
    fields = len([item for item in shared if item is None]) + 4
    uniform = length - cursor in (count * fields * 4, count * (fields + 1) * 4)
    if uniform:
        extended = length - cursor == count * (fields + 1) * 4
        rows = struct.iter_unpack('<' + 'I' * (fields + extended), memoryview(raw)[cursor:])
        cursor = length
    else:
        def variable_rows():
            for _ in range(count):
                values = tuple(integer() for _ in range(fields))
                yield values + ((integer(),) if values[-2] & 0x80000000 else ())
        rows = variable_rows()

    for row in rows:
        fields_iterator = iter(row)
        kind, group, high = (value if value is not None else next(fields_iterator) for value in shared)
        low, offset, stored_size, size = row[fields - 4:fields]
        extended = len(row) == fields + 1
        if extended != bool(stored_size & 0x80000000):
            raise ValueError('Invalid DBPF compression flag in index row.')
        compression = row[-1] & 0xffff if extended else 0
        stored_size &= 0x7fffffff
        if compression == 0xffe0:  # Deleted record.
            continue
        key = (kind, group, (high << 32) | low)
        empty = offset == stored_size == size == compression == 0
        end = offset + stored_size
        if key in entries or (not empty and (offset < _INDEX_HEADER.size or end > file_size
                or not (end <= start or offset >= start + length))):
            raise ValueError('Duplicate key or invalid DBPF resource extent.')
        entries[key] = (offset, stored_size, size, compression)
    if cursor != length:
        raise ValueError('Unexplained DBPF index bytes.')
    return version, entries


def _script(stream, file_size):
    if file_size > _MAX_SCRIPT_BYTES:
        raise ValueError('TS4Script archive exceeds the metadata read limit.')
    length = min(file_size, 65_535 + _ZIP_EOCD.size)
    stream.seek(file_size - length)
    tail = stream.read(length)
    position = len(tail)
    while position >= 0:
        position = tail.rfind(b'PK\x05\x06', 0, position)
        if position < 0:
            raise ValueError('Missing TS4Script central directory.')
        if position + _ZIP_EOCD.size <= len(tail):
            _, disk, central_disk, disk_count, count, size, start, comment = _ZIP_EOCD.unpack_from(tail, position)
            if position + _ZIP_EOCD.size + comment == len(tail):
                break
    if (disk or central_disk or disk_count != count or count > _MAX_SCRIPT_MEMBERS or
            size > 8 * 1024**2 or start + size != file_size - length + position):
        raise ValueError('Unsupported or oversized TS4Script central directory.')
    members, seen, skipped = [], set(), Counter()
    try:
        with zipfile.ZipFile(stream) as archive:
            if len(archive.infolist()) != count:
                raise ValueError('TS4Script central-directory count mismatch.')
            for info in archive.infolist():
                name = info.filename
                if stat.S_ISLNK(info.external_attr >> 16) or name != info.orig_filename:
                    skipped['invalid_names_or_links'] += 1
                    continue
                try:
                    parts = _parts(name[:-1] if info.is_dir() else name)
                    name = '/'.join(parts)
                except ValueError:
                    skipped['invalid_names_or_links'] += 1
                    continue
                if info.is_dir():
                    continue
                key = name.casefold()
                if key in seen:
                    skipped['duplicate_names'] += 1
                    continue
                seen.add(key)
                member = {'member': name, 'stored_bytes': info.compress_size,
                          'bytes': info.file_size, 'encrypted': bool(info.flag_bits & 1)}
                stem, extension = os.path.splitext(parts[-1])
                module = parts[:-1] + ([stem] if stem != '__init__' else [])
                if extension.lower() in ('.py', '.pyc') and module and all(part.isidentifier() for part in module):
                    member['module'] = '.'.join(module)
                members.append(member)
    except (zipfile.BadZipFile, NotImplementedError, UnicodeError, struct.error):
        raise ValueError('Invalid TS4Script metadata.') from None
    return sorted(members, key=lambda member: (member['member'].casefold(), member['member'])), dict(skipped)


def _tgi(key):
    return '{:08X}:{:08X}:{:016X}'.format(*key)


def _resource(key, entries):
    _, stored, size, compression = entries[key]
    return {'tgi': _tgi(key), 'type': '{:08X}'.format(key[0]), 'type_name': next(
            (name for name, kind in _TYPES.items() if kind == key[0]), None),
            'group': '{:08X}'.format(key[1]), 'instance': '{:016X}'.format(key[2]),
            'stored_bytes': stored, 'bytes': size, 'compression': '{:04X}'.format(compression)}


def _exact_tgi(value):
    if not _TGI.fullmatch(value):
        raise ValueError('Expected a resource TGI as eight:eight:sixteen hexadecimal digits.')
    return tuple(int(part, 16) for part in value.split(':'))


def _resource_type(value):
    key = value.casefold().removeprefix('0x')
    if key in _TYPES:
        return _TYPES[key]
    if not re.fullmatch(r'[0-9a-f]{8}', key):
        raise ValueError('Expected an eight-digit hexadecimal resource type or known type name.')
    return int(key, 16)


def _pins(apex):
    try:
        text, state = _small_text(apex / _PIN)
        if state != 'read' or hashlib.sha256(text.replace('\r\n', '\n').encode()).hexdigest() != _PIN_SHA:
            return {}, False
        pins = json.loads(text)
    except (TypeError, ValueError):
        return {}, False
    return pins, True


def _identity_evidence(path, size, digest, pins):
    rows = []
    for name, (source, pin_size, pin_digest) in pins.items():
        if size == pin_size and digest == pin_digest:
            family = next(iter(_families(name)), None)
            row = {'method': 'reviewed_sha256_match', 'reference': name, 'reference_source': source,
                   'version': _REVIEWED_RELEASES.get(family), 'family': family}
            if family == 'tyjokr' and '_patreon/' in source.casefold():
                row['edition'] = 'New Color Sliders Windows Patreon'
            rows.append(row)
    if not rows:
        for label in _version_labels(path):
            rows.append({'method': 'path_label', 'version': label})
    return rows


class _Mods:
    def __init__(self, ctx):
        self.ctx = ctx
        self._cache = OrderedDict()
        self._cache_rows = 0
        self._lock = Lock()

    def binding(self, name):
        if name not in ('disposable', 'original'):
            raise ValueError('Profile must be disposable or original.')
        profile = self.ctx.profile if name == 'disposable' else self.ctx.original
        if profile is None:
            raise ValueError('The requested profile is unbound.')
        profile = Path(profile)
        _checked(profile, directory=True)
        mods = profile / 'Mods'
        _checked(mods, directory=True)
        return profile, mods

    def index(self, path):
        identity = _stamp(_checked(path))
        key = (path, identity)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached
        with _binary(path, identity) as (stream, identity):
            result = _package(stream, identity[2])
        rows = len(result[1])
        if rows <= _MAX_CACHED_ROWS:
            key = (path, identity)
            with self._lock:
                if key not in self._cache:
                    self._cache[key] = result
                    self._cache_rows += rows
                while self._cache_rows > _MAX_CACHED_ROWS or len(self._cache) > 8_192:
                    _, (_, removed) = self._cache.popitem(last=False)
                    self._cache_rows -= len(removed)
        return result

    def index_script(self, path):
        with _binary(path) as (stream, identity):
            return _script(stream, identity[2])

    @staticmethod
    def select(rows, query, kind='', family=''):
        if len(query) > 256:
            raise ValueError('Search text exceeds 256 characters.')
        if kind and kind not in _EXTENSIONS.values():
            raise ValueError('Kind must be package, script, native or config.')
        if family and family not in _FAMILIES:
            raise ValueError('Unknown mod family.')
        needle = query.casefold().replace('\\', '/')
        return [(path, candidate_kind, size) for path, candidate_kind, size in rows
                if (not kind or kind == candidate_kind) and needle in path.casefold()
                and (not family or family in _families(path))]


def _window(service, root, query, kind, package_offset, package_limit):
    if package_offset < 0 or package_offset > _MAX_TREE_ENTRIES or not 1 <= package_limit <= 1000:
        raise ValueError('File scan offset must be 0–500000 and file limit 1–1000.')
    files, skipped = _scan(root)
    names = service.select(files, query, kind)
    scoped = names[package_offset:package_offset + package_limit]
    after = package_offset + len(scoped)
    window = {'file_offset': package_offset, 'files_in_window': len(scoped),
              'matching_files': len(names), 'next_file_offset': after if after < len(names) else None,
              'skipped_entries': skipped}
    return scoped, window


def _archive_metadata(service, path, kind):
    if kind == 'package':
        return service.index(path)[1]
    members, _ = service.index_script(path)
    return {member['module']: member for member in members if 'module' in member and not member['encrypted']}


def _relative_file(root, path, allowed):
    relative = '/'.join(_parts(path))
    file = root.joinpath(*relative.split('/'))
    kind = _EXTENSIONS.get(file.suffix.casefold())
    if kind not in allowed:
        raise ValueError('Unsupported mod file extension for this operation.')
    return relative, file, kind


def _resource_digest(path, key):
    from cas_resource_catalog import decode_resource

    with _binary(path) as (stream, identity):
        _, entries = _package(stream, identity[2])
        if key not in entries:
            raise ValueError('Resource changed since indexing.')
        offset, stored, size, compression = entries[key]
        if max(stored, size) > _MAX_RESOURCE_BYTES:
            raise ValueError('Resource exceeds the content comparison limit.')
        stream.seek(offset)
        try:
            return hashlib.sha256(decode_resource(stream.read(stored), size, compression)).hexdigest()
        except zlib.error:
            raise ValueError('Invalid compressed resource content.') from None


def _declared_provider(providers, complete):
    included = [item for item in providers if item['load']['status'] not in (
        'disabled_in_options', 'outside_loading_rules')]
    if not complete or any(item['load']['status'] != 'eligible' or item['load']['priority'] is None
                           for item in included):
        return {'state': 'unresolved', 'path': None}
    if not included:
        return {'state': 'no_eligible_provider', 'path': None}
    highest = max(item['load']['priority'] for item in included)
    winners = [item['path'] for item in included if item['load']['priority'] == highest]
    if len(winners) != 1:
        return {'state': 'equal_priority', 'path': None, 'priority': highest}
    return {'state': 'unique_declared_priority', 'path': winners[0], 'priority': highest}


def _rows_on_disk(root, config, selected):
    found, skipped = [], 0
    for path, kind, _ in selected:
        try:
            info = _checked(root / path)
        except ValueError:
            skipped += 1
            continue
        found.append(_row(config, path, kind, info.st_size))
    return found, skipped


def _overlay_version(root, row):
    if row['path'].casefold() != 'apex/native/apexoverlay.dll':
        return []
    raw, status = _small_text(root / 'Apex/Native/overlay-manifest.json')
    if status != 'read':
        return []
    try:
        manifest = json.loads(raw)
        if (not isinstance(manifest, dict) or manifest.get('file') != 'ApexOverlay.dll' or
                manifest.get('bytes') != row['bytes'] or type(manifest.get('protocol')) is not int):
            return []
        with _binary(root / row['path']) as (stream, identity):
            digest = _digest(stream, identity[2])
        if digest != manifest.get('sha256'):
            return []
    except ValueError:
        return []
    return [{'method': 'adjacent_manifest_sha256_match', 'sha256': digest,
             'protocol': manifest['protocol'], 'reference': 'Apex/Native/overlay-manifest.json'}]


def register(api, ctx):
    """Register the same read-only mod operations for CLI, HTTP and MCP."""
    service = _Mods(ctx)

    @api.operation('mods_installed_cas')
    def installed_cas(snapshot: str = "installed-current") -> dict:
        """Verify the private CAS snapshot and compare effective UI keys and script names with the companion deployment."""
        from effective_cas_mods import analyze
        return analyze(ctx.apex, snapshot)

    @api.operation('mods_ui_compatibility')
    def ui_compatibility(snapshot: str = "installed-current", details: bool = False) -> dict:
        """Compare actual local CAS symbol bindings and feature paths under each reviewed provider order."""
        from cas_mod_ui_comparison import analyze
        return analyze(ctx.apex, snapshot, details=details)

    @api.operation('mods_search')
    def mods_search(query: str = '', profile: str = 'disposable', kind: str = '',
                    family: str = '', offset: int = 0, limit: int = 50) -> dict:
        """Search Mods-relative paths. Filter by kind or a named compatibility family."""
        bound, root = service.binding(profile)
        files, skipped = _scan(root)
        selected = service.select(files, query, kind, family)
        result = _page(selected, offset, limit)
        result['items'], omitted = _rows_on_disk(root, _config(bound, root), result['items'])
        return {'profile': profile, **result, 'skipped_entries': skipped,
                'unavailable_files_on_page': omitted}

    @api.operation('mods_load_config')
    def mods_load_config(profile: str = 'disposable', path: str = '', offset: int = 0,
                         limit: int = 50) -> dict:
        """Read Resource.cfg rules and mod toggles. Optionally evaluate a Mods-relative file."""
        bound, root = service.binding(profile)
        config = _config(bound, root)
        file_row = None
        if path:
            relative, file, kind = _relative_file(root, path, set(_EXTENSIONS.values()))
            file_row = _row(config, relative, kind, _checked(file).st_size)
        rules = _page([row for row, _ in config.pop('rules')], offset, limit)
        return {'profile': profile, **config, 'packed_file_rules': rules, 'file': file_row,
                'limitations': ['Competing matching priorities are reported as ambiguous.',
                                'Configuration guides eligibility and priority. Actual game load order requires runtime evidence.']}

    @api.operation('mods_inspect')
    def mods_inspect(path: str, profile: str = 'disposable', sha256: bool = True,
                     offset: int = 0, limit: int = 50) -> dict:
        """Inspect a mod file, with DBPF index or TS4Script member metadata and optional SHA-256."""
        bound, root = service.binding(profile)
        relative, file, kind = _relative_file(root, path, set(_EXTENSIONS.values()))
        with _binary(file) as (stream, identity):
            size = identity[2]
            content = {}
            if kind == 'package':
                version, entries = _package(stream, size)
                resources = _page(sorted(entries), offset, limit)
                resources['items'] = [_resource(key, entries) for key in resources['items']]
                content = {'dbpf_version': version, 'resources': resources,
                           'resource_type_counts': [
                               {'type': '{:08X}'.format(key), 'count': count}
                               for key, count in Counter(key[0] for key in entries).most_common(200)]}
            elif kind == 'script':
                members, skipped = _script(stream, size)
                content = {'members': _page(members, offset, limit), 'skipped_members': skipped,
                           'inspection': 'ZIP central-directory metadata only'}
            digest = _digest(stream, size) if sha256 else None
        pins, reviewed = _pins(Path(ctx.apex)) if sha256 else ({}, False)
        row = _row(_config(bound, root), relative, kind, size)
        return {'profile': profile, **row, **content, 'sha256': digest,
                'reviewed_manifest_available': reviewed,
                'version_evidence': _identity_evidence(relative, size, digest, pins) +
                (_overlay_version(root, row) if sha256 else [])}

    @api.operation('mods_resources')
    def mods_resources(path: str, profile: str = 'disposable', resource_type: str = '',
                       tgi: str = '', offset: int = 0, limit: int = 50) -> dict:
        """Page DBPF resource keys. Filter by exact TGI, hex type or known type name such as casp."""
        _, root = service.binding(profile)
        relative, file, _ = _relative_file(root, path, {'package'})
        kind = _resource_type(resource_type) if resource_type else None
        target = _exact_tgi(tgi) if tgi else None
        version, entries = service.index(file)
        keys = sorted(key for key in entries if (kind is None or key[0] == kind)
                      and (target is None or key == target))
        result = _page(keys, offset, limit)
        result['items'] = [_resource(key, entries) for key in result['items']]
        return {'profile': profile, 'path': relative, 'dbpf_version': version, **result}

    @api.operation('mods_providers')
    def mods_providers(tgi: str, profile: str = 'disposable', query: str = '', file_offset: int = 0,
                       file_limit: int = 500, offset: int = 0, limit: int = 50,
                       compare_contents: bool = False) -> dict:
        """Find installed package providers of one exact resource TGI over a bounded Mods window."""
        if compare_contents and limit > 25:
            raise ValueError('Content comparisons require an output limit of 25 or fewer.')
        key = _exact_tgi(tgi)
        bound, root = service.binding(profile)
        scoped, window = _window(service, root, query, 'package', file_offset, file_limit)
        config = _config(bound, root)
        providers, errors, failed = [], [], 0
        for relative, kind, size in scoped:
            try:
                _, entries = service.index(root / relative)
            except ValueError as exc:
                failed += 1
                if len(errors) < 20:
                    errors.append({'path': relative, 'reason': str(exc)})
                continue
            if key in entries:
                providers.append({**_row(config, relative, kind, size), 'resource': _resource(key, entries)})
        full_window = file_offset == 0 and window['next_file_offset'] is None
        complete = full_window and not failed and not window['skipped_entries'] and not query
        result = _page(providers, offset, limit)
        if compare_contents:
            for item in result['items']:
                try:
                    item['resource_sha256'] = _resource_digest(root / item['path'], key)
                except ValueError as exc:
                    item['content_comparison_error'] = str(exc)
        return {'profile': profile, 'tgi': _tgi(key), **result, 'scan': window,
                'scan_errors': errors, 'scan_error_count': failed, 'complete_profile_scan': bool(complete),
                'declared_provider': _declared_provider(providers, complete),
                'limitations': ['Providers come from Mods. Game packages and runtime hooks are outside this scan.',
                                'Both file windows and result pages have independent offsets.']}

    @api.operation('mods_overlap')
    def mods_overlap(left: str, right: str, profile: str = 'disposable', right_profile: str = '',
                     resource_type: str = '', offset: int = 0, limit: int = 50) -> dict:
        """Compare two installed packages by resource TGI or two TS4Scripts by import name."""
        _, left_root = service.binding(profile)
        right_profile = right_profile or profile
        _, right_root = service.binding(right_profile)
        left_relative, left_path, kind = _relative_file(left_root, left, {'package', 'script'})
        right_relative, right_path, _ = _relative_file(right_root, right, {kind})
        if resource_type and kind != 'package':
            raise ValueError('Resource type only applies to DBPF packages.')
        wanted_type = _resource_type(resource_type) if resource_type else None
        first = _archive_metadata(service, left_path, kind)
        second = _archive_metadata(service, right_path, kind)
        shared = sorted(key for key in first.keys() & second.keys()
                        if wanted_type is None or key[0] == wanted_type)
        result = _page(shared, offset, limit)
        if kind == 'package':
            result['items'] = [{**_resource(key, first), 'right': _resource(key, second)}
                               for key in result['items']]
        else:
            result['items'] = [{'module': key, 'left_member': first[key]['member'],
                                'right_member': second[key]['member']} for key in result['items']]
        return {'profile': profile, 'path': left_relative, 'right_profile': right_profile,
                'right_path': right_relative, 'kind': kind, 'left_count': len(first),
                'right_count': len(second), **result,
                'limitations': ['Shared keys or module names identify overlap. Contents and runtime interactions may differ.']}

    @api.operation('mods_conflicts')
    def mods_conflicts(profile: str = 'disposable', kind: str = 'package', query: str = '',
                       anchor_path: str = '', resource_type: str = '', file_offset: int = 0,
                       file_limit: int = 250, offset: int = 0, limit: int = 30) -> dict:
        """Find repeated package keys or script import names. Anchor to one file for a multi-window comparison."""
        if kind not in ('package', 'script') or (resource_type and kind != 'package'):
            raise ValueError('Use package or script conflicts. Resource type applies to packages.')
        bound, root = service.binding(profile)
        config = _config(bound, root)
        wanted_type = _resource_type(resource_type) if resource_type else None
        scoped, window = _window(service, root, query, kind, file_offset, file_limit)
        anchor_relative, anchor_keys = None, None
        if anchor_path:
            anchor_relative, anchor_file, _ = _relative_file(root, anchor_path, {kind})
            anchor_keys = _archive_metadata(service, anchor_file, kind)

        found, counts, errors, failed = {}, Counter(), [], 0
        load = {}
        for relative, _, _ in scoped:
            if anchor_relative and relative.casefold() == anchor_relative.casefold():
                continue
            try:
                keys = _archive_metadata(service, root / relative, kind)
            except ValueError as exc:
                failed += 1
                if len(errors) < 20:
                    errors.append({'path': relative, 'reason': str(exc)})
                continue
            for key in keys:
                if anchor_keys is not None and key not in anchor_keys:
                    continue
                if wanted_type is not None and key[0] != wanted_type:
                    continue
                if len(found) >= 300_000 and key not in found:
                    raise ValueError('Conflict index is too large. Select an anchor, resource type or smaller file window.')
                paths = found.setdefault(key, [])
                if len(paths) < 12:
                    paths.append(relative)
                counts[key] += 1

        keys = sorted(key for key in found if anchor_relative or counts[key] > 1)
        result = _page(keys, offset, limit)
        conflicts = []
        for key in result['items']:
            paths = ([anchor_relative] if anchor_relative else []) + found[key]
            providers = []
            for path in paths:
                if path not in load:
                    load[path] = _load_state(config, path, kind)
                providers.append({'path': path, 'load': load[path]})
            identity = {'tgi': _tgi(key)} if kind == 'package' else {'module': key}
            conflicts.append({**identity, 'provider_count': counts[key] + bool(anchor_relative),
                              'providers': providers})
        result['items'] = conflicts
        return {'profile': profile, 'kind': kind, 'anchor_path': anchor_relative, **result,
                'scan': window, 'scan_errors': errors, 'scan_error_count': failed,
                'limitations': ['This reports potential conflicts. It does not compare resource payloads or verify runtime behavior.',
                                'Without an anchor, overlaps are compared within the current file window.']}

    @api.operation('mods_matrix')
    def mods_matrix(profile: str = 'disposable', per_family: int = 16) -> dict:
        """Inventory named CAS and gameplay families with installed version and provenance evidence."""
        if not 1 <= per_family <= 25:
            raise ValueError('Artifacts per family must be between 1 and 25.')
        bound, root = service.binding(profile)
        files, skipped = _scan(root)
        config = _config(bound, root)
        pins, reviewed = _pins(Path(ctx.apex))
        pin_candidates = {(Path(alias).name.casefold(), size) for alias, (_, size, _) in pins.items()}
        groups = defaultdict(list)
        for path, kind, size in files:
            for family in _families(path):
                groups[family].append((path, kind, size))

        result, hash_budget = [], 256 * 1024**2
        for family, (title, _) in _FAMILIES.items():
            matched = groups.get(family, [])
            rows, unavailable = _rows_on_disk(root, config, matched[:per_family])
            sampled = {row['path']: row for row in rows}
            evidence = []
            for path, kind, size in matched:
                is_pin = (Path(path).name.casefold(), size) in pin_candidates
                if (not is_pin and (path not in sampled or kind == 'config')) or size > hash_budget:
                    continue
                try:
                    with _binary(root / path) as (stream, identity):
                        if identity[2] > hash_budget:
                            continue
                        digest = _digest(stream, identity[2])
                        hash_budget -= identity[2]
                except ValueError:
                    continue
                if path in sampled:
                    sampled[path]['sha256'] = digest
                evidence.extend({'path': path, 'sha256': digest, **row}
                                for row in _identity_evidence(path, size, digest, pins)
                                if row['method'] == 'reviewed_sha256_match' and row['family'] == family)
                if len(evidence) >= 25:
                    break
            for row in rows:
                evidence.extend({'path': row['path'], **item} for item in _overlay_version(root, row))
            labels = sorted({label for path, _, _ in matched for label in _version_labels(path)})[:20]
            missing = 'unknown_scan_incomplete' if skipped else 'standalone_not_detected'
            row = {'family': family, 'name': title, 'status': 'standalone_path_match' if matched else missing,
                   'artifacts': rows, 'artifact_count': len(matched), 'unavailable_artifact_samples': unavailable,
                   'version_labels': labels, 'version_evidence': evidence[:25], 'runtime_verified': False}
            if family == 'maru':
                row['reviewed_resource_hints'] = ['62ECC59A:00000000:DF09D526F4C77B95',
                                                  '62ECC59A:00000000:89D13757C58C2E05',
                                                  '62ECC59A:00000000:12272E1AC0C1F8E2']
            result.append(row)
        return {'profile': profile, 'families': result, 'reviewed_manifest_available': reviewed,
                'profile_game_version': config['profile_game_version'],
                'file_counts': dict(Counter(kind for _, kind, _ in files)), 'skipped_entries': skipped,
                'limitations': ['Path labels are hints. A reviewed SHA-256 match identifies the corresponding artifact.',
                                'Standalone filenames do not identify all merged content, dependencies or runtime behavior.',
                                'Mods outside the named families are available through mods_search.']}
