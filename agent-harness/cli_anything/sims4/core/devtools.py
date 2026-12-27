"""Bounded adapters for installed creative tools; no generic command runner."""
from __future__ import annotations

import hashlib
import json
import math
import os
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
import stat
import subprocess
import uuid


MAX_INPUT = 64 * 1024 * 1024
MAX_REPLY = 4 * 1024 * 1024
TOOL_NAMES = ("mw", "zword", "rea", "node", "blender", "blender_mcp",
              "sims4viewer", "llamalogic", "renderdoc")
GAPS = {
    "blender_mcp": "Stock server is staged and protected scene server is paused; this adapter uses isolated native Blender QA.",
    "sims4viewer": "Installed GUI identified; no documented supported headless API verified. GUI is never launched.",
    "renderdoc": "No installed RenderDoc CLI verified; no capture or injection operation is exposed.",
}


def _sha(path: Path) -> str:
    with _opened(path, allow_shared=True) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _plain(path: Path, *, file: bool = False, single_link: bool = True) -> Path:
    """Reject filesystem indirection before resolving, including ancestor junctions."""
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Use a direct absolute path without parent traversal")
    try:
        for part in (path, *path.parents):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("Links and reparse paths are outside tool scope")
        if path.resolve(strict=True) != path:
            raise ValueError("Use a canonical path")
        info = path.stat()
        if file and (not stat.S_ISREG(info.st_mode) or (single_link and info.st_nlink != 1)):
            raise ValueError("Use an ordinary single-link file")
    except OSError as error:
        raise ValueError("Required local path is unavailable: " + str(path)) from error
    return path


def _within(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


@contextmanager
def _opened(path: Path, *, allow_shared: bool = False):
    """Verify the opened identity, rather than trusting only a pre-open path check."""
    _plain(path, file=True, single_link=not allow_shared)
    before = path.stat()
    stamp = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or stamp(opened) != stamp(before) or (not allow_shared and opened.st_nlink != 1):
                raise ValueError("File identity changed before reading")
            if os.name == "nt":
                import ctypes
                import msvcrt
                query = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
                query.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
                query.restype = ctypes.c_uint32
                name = ctypes.create_unicode_buffer(32768)
                length = query(msvcrt.get_osfhandle(stream.fileno()), name, len(name), 0)
                if not 0 < length < len(name):
                    raise ValueError("Cannot verify opened file path")
                final = name.value
                if final.startswith("\\\\?\\UNC\\"):
                    final = "\\\\" + final[8:]
                elif final.startswith("\\\\?\\"):
                    final = final[4:]
                if Path(final) != path:
                    raise ValueError("Opened file resolves outside its approved path")
            yield stream
            if stamp(os.fstat(stream.fileno())) != stamp(opened) or stamp(path.stat()) != stamp(before):
                raise ValueError("File changed while reading")
            _plain(path, file=True, single_link=not allow_shared)
    except OSError as error:
        raise ValueError("Unable to read the exact approved file") from error


def _input(ctx, value: str, suffixes: set[str], limit: int = MAX_INPUT) -> Path:
    windows = PureWindowsPath(value)
    if (not value or "\x00" in value or ":" in value[len(windows.drive):]
            or (windows.drive and not windows.is_absolute())):
        raise ValueError("Name a project file without alternate streams")
    root = _plain(Path(ctx.workspace))
    path = Path(value)
    if ".." in path.parts:
        raise ValueError("Parent traversal is outside tool scope")
    if not path.is_absolute():
        path = root / path
    roots = (root, _plain(Path(ctx.scratch)))
    if not any(_within(path, item) for item in roots):
        raise ValueError("Tool inputs must be inside the configured project workspace or QA scratch")
    for name in ("game", "profile", "original"):
        protected = getattr(ctx, name, None)
        if protected and _within(path, Path(protected)):
            raise ValueError("Game and profile data are outside tool scope")
    _plain(path, file=True)
    if path.suffix.lower() not in suffixes or not 0 < path.stat().st_size <= limit:
        raise ValueError("Unsupported file type or input size")
    return path


def _tool(ctx, name: str) -> tuple[Path, dict]:
    if name not in TOOL_NAMES:
        raise ValueError("Unknown supported tool")
    record = getattr(ctx, "tools", {}).get(name)
    if not isinstance(record, dict) or not isinstance(record.get("path"), str):
        raise ValueError("Tool is not configured with a trusted path and SHA-256: " + name)
    expected = record.get("sha256", "")
    if not isinstance(expected, str) or len(expected) != 64 or any(c not in "0123456789abcdefABCDEF" for c in expected):
        raise ValueError("Tool requires a reviewed SHA-256 pin: " + name)
    path = _plain(Path(record["path"]), file=True)
    if _sha(path) != expected.lower():
        raise ValueError("Tool checksum changed: " + name)
    if name=="llamalogic":
        bundle=record.get("members")
        if (path.name!="LlamaInspect.exe" or path.parent!=ctx.apex/".local"/"toolchain"/"llamalogic"/"bin"
                or not isinstance(bundle,dict) or not {"LlamaInspect.dll","LlamaLogic.Packages.dll",
                    "LlamaInspect.deps.json","LlamaInspect.runtimeconfig.json"}.issubset(bundle)):
            raise ValueError("The inspected LlamaLogic runtime inventory is missing")
        children=list(path.parent.iterdir())
        if (len(children)!=len(bundle) or set(bundle)!={p.name for p in children}
                or any(_sha(_plain(p,file=True))!=bundle[p.name] for p in children)):
            raise ValueError("A local LlamaLogic assembly changed")
    return path, record


def _job(ctx) -> Path:
    scratch = _plain(Path(ctx.scratch))
    for name in ("game", "profile", "original"):
        protected = getattr(ctx, name, None)
        if protected and _within(scratch, Path(protected)):
            raise ValueError("Tool scratch must be separate from game and profile data")
    parent = scratch / "devtools"
    parent.mkdir(exist_ok=True)
    _plain(parent)
    job = parent / uuid.uuid4().hex
    job.mkdir()
    return _plain(job)


def _snapshot(path: Path, job: Path, name: str | None = None, *,
              limit: int = MAX_INPUT, allow_shared: bool = False) -> tuple[Path, dict]:
    before = _sha(path)
    output = job / (name or ("input" + path.suffix.lower()))
    with _opened(path, allow_shared=allow_shared) as source, output.open("xb") as target:
        total = 0
        while data := source.read(1024 * 1024):
            total += len(data)
            if total > limit:
                raise ValueError("QA snapshot input grew beyond its bounded size")
            target.write(data)
    if _sha(output) != before or _sha(path) != before:
        raise ValueError("Input changed during QA snapshot")
    return output, {"path": str(path), "sha256": before, "bytes": output.stat().st_size,
                    "source_links": path.stat().st_nlink}


def _environment(job: Path) -> dict[str, str]:
    safe = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
            "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"}
    environment = {key: value for key, value in os.environ.items() if key.upper() in safe}
    system = Path(os.environ.get("SYSTEMROOT", "C:/Windows"))
    environment["PATH"] = os.pathsep.join((str(system / "System32"), str(system)))
    for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP",
                "ZWORD_STATE_DIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME",
                "BLENDER_USER_RESOURCES", "BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS",
                "BLENDER_USER_EXTENSIONS"):
        target = job / key.lower()
        target.mkdir(exist_ok=True)
        environment[key] = str(target)
    environment.update(NO_COLOR="1", DO_NOT_TRACK="1", ZWORD_STRICT_PATH_TRUST="1",
                       RAYON_NUM_THREADS="1", PYTHONNOUSERSITE="1")
    return environment


def _run(ctx, name: str, arguments: list[str], job: Path, timeout: int = 30) -> dict:
    executable, pin = _tool(ctx, name)
    command = [str(executable), *arguments]
    pins = {name: {"path": str(executable), "sha256": pin["sha256"]}}
    if name == "rea":
        node, node_pin = _tool(ctx, "node")
        command.insert(0, str(node))
        pins["node"] = {"path": str(node), "sha256": node_pin["sha256"]}
    stdout, stderr = job / "stdout.bin", job / "stderr.bin"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        with stdout.open("xb") as out, stderr.open("xb") as err:
            result = subprocess.run(command, cwd=job, env=_environment(job), stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=err, timeout=timeout, creationflags=flags,
                                    shell=False, check=False)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Tool deadline exceeded; raw diagnostics retained at " + str(job)) from error
    except OSError as error:
        raise ValueError("Tool could not start: " + str(error)) from error
    evidence = {"directory": str(job), "pins": pins,
                "stdout": {"path": str(stdout), "sha256": _sha(stdout), "bytes": stdout.stat().st_size},
                "stderr": {"path": str(stderr), "sha256": _sha(stderr), "bytes": stderr.stat().st_size}}
    (job / "receipt.json").write_text(json.dumps({"command": command, "returncode": result.returncode,
                                                 **evidence}, indent=2), encoding="utf-8")
    with stdout.open("rb") as stream:
        raw = stream.read(MAX_REPLY + 1)
    if result.returncode:
        with stderr.open("rb") as stream:
            message = stream.read(2048).decode("utf-8", "replace")
        raise ValueError(f"{name} exited {result.returncode}: {message}; evidence: {job}")
    reply = {"ok": True, "tool": name, "returncode": result.returncode, "evidence": evidence}
    if len(raw) <= MAX_REPLY:
        try:
            reply["result"] = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            reply["text"] = raw.decode("utf-8", "replace")
    else:
        reply["reply_retained_in_evidence"] = True
    return reply


def _owned_editor(ctx) -> Path:
    configured = getattr(ctx, "editor", None)
    if not configured:
        raise ValueError("No first-party cas-project.exe build is configured")
    # Cargo keeps this exact configured first-party output hardlinked to its deps
    # output. We only read and snapshot it, never modify or execute either link.
    path = _plain(Path(configured), file=True, single_link=False)
    if path.name.lower() != "cas-project.exe" or not 0 < path.stat().st_size <= 128 * 1024 * 1024:
        raise ValueError("Owned binary diagnostics are limited to the configured cas-project.exe")
    with _opened(path, allow_shared=True) as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("Configured editor is not a PE build")
    return path


def _mesh(data: dict) -> dict:
    if not isinstance(data, dict) or set(data) != {"vertices", "faces"}:
        raise ValueError("Mesh JSON must contain only vertices and faces")
    vertices, faces = data["vertices"], data["faces"]
    if not isinstance(vertices, list) or not 3 <= len(vertices) <= 100000:
        raise ValueError("Mesh needs 3 to 100000 vertices")
    for vertex in vertices:
        if not isinstance(vertex, list) or len(vertex) != 3 or any(type(v) not in (int, float) or abs(v) > 1e6 or not math.isfinite(v) for v in vertex):
            raise ValueError("Vertices must be finite bounded XYZ triples")
    if not isinstance(faces, list) or not 1 <= len(faces) <= 100000:
        raise ValueError("Mesh needs 1 to 100000 faces")
    for face in faces:
        if not isinstance(face, list) or not 3 <= len(face) <= 64 or any(type(v) is not int or v < 0 or v >= len(vertices) for v in face) or len(set(face)) != len(face):
            raise ValueError("Faces need 3 to 64 distinct valid vertex indices")
    return data


def _local_refs(data):
    pending = [data]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            if "$ref" in node and (not isinstance(node["$ref"], str) or not node["$ref"].startswith("#")):
                raise ValueError("Only internal OpenAPI references are allowed")
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)


def register(api, ctx):
    """Register concrete fixed tool workflows with the shared typed API."""

    @api.operation("tools_status")
    def tools_status() -> dict:
        """Verify configured installed tool pins and report supported workflows and gaps."""
        rows = {}
        for name in TOOL_NAMES:
            try:
                path, pin = _tool(ctx, name)
                rows[name] = {"verified": True, "path": str(path), "sha256": pin["sha256"]}
            except ValueError as error:
                rows[name] = {"verified": False, "reason": str(error)}
            if name in GAPS:
                rows[name]["scope"] = GAPS[name]
                rows[name]["callable_workflow"] = False
            else:
                rows[name]["callable_workflow"] = rows[name]["verified"]
        return {"tools": rows, "input_roots": [str(ctx.workspace), str(ctx.scratch)],
                "owned_binary": str(getattr(ctx, "editor", None)), "transport": "fixed local CLI and file APIs"}

    @api.operation("tools_llamalogic_index",scope="preview")
    def llama_index(path:str,offset:int=0,limit:int=50,tgi:str="",digest:bool=False)->dict:
        """Inspect an approved native DBPF copy with LlamaLogic. Return resource keys and optional decoded digests."""
        import re
        if (not 0<=offset<=2_000_000 or not 1<=limit<=200 or
                tgi and not re.fullmatch("[0-9A-Fa-f]{8}:[0-9A-Fa-f]{8}:[0-9A-Fa-f]{16}",tgi)):
            raise ValueError("Choose a bounded page and one exact TGI or leave it empty.")
        given=Path(path)
        installed=ctx.apex/".local"/"compat"/"installed-current"
        if given.is_absolute() and installed in given.parents and given.suffix.lower()==".package":
            selected=_plain(given,file=True)
            if not _within(selected,installed):
                raise ValueError("Choose an installed private snapshot.")
        else:
            selected=_input(ctx,path,{".save",".package"})
        if not _within(selected,ctx.apex/".local"/"evidence") and not _within(selected,installed):
            raise ValueError("Use a verified local evidence or installed-snapshot copy.")
        expected=_sha(selected)
        args=["inspect",str(selected),"--offset",str(offset),"--limit",str(limit)]
        if tgi:args+=["--tgi",tgi]
        if digest:args.append("--digest")
        response=_run(ctx,"llamalogic",args,_job(ctx),timeout=60)
        data=response.get("result")
        if (not isinstance(data,dict) or data.get("schema")!=1 or data.get("sdk")!="LlamaLogic.Packages"
                or data.get("file_sha256")!=expected or _sha(selected)!=expected
                or not isinstance(data.get("items"),list) or len(data["items"])>limit
                or any(tgi and item.get('tgi')!=tgi.upper() or
                       digest and not re.fullmatch("[a-f0-9]{64}",item.get("sha256","")) for item in data["items"])):
            raise ValueError("LlamaLogic index or input changed during readback.")
        return response

    @api.operation("tools_workshop_profiles", scope="preview")
    def tools_workshop_profiles() -> dict:
        """Read native Mod Workshop's supported game profiles in isolated QA state."""
        job = _job(ctx)
        return _run(ctx, "mw", ["--vault", str(job / "vault"), "profiles"], job)

    @api.operation("tools_workshop_asset", scope="preview")
    def tools_workshop_asset(path: str, fingerprint_only: bool = True) -> dict:
        """Fingerprint one project asset; optional archive inspection supports ZIP/TS4Script/JAR inputs."""
        archives = {".ts4script", ".zip", ".jar", ".mcpack"}
        source = _input(ctx, path, archives | {".package", ".glb", ".gltf", ".obj", ".png", ".jpg", ".jpeg", ".dds", ".json"})
        if not fingerprint_only and source.suffix.lower() not in archives:
            raise ValueError("This installed Workshop asset inspector supports archives; use fingerprint_only for this asset type")
        job = _job(ctx)
        snapshot, identity = _snapshot(source, job)
        reply = _run(ctx, "mw", ["--vault", str(job / "vault"), "asset", "fingerprint" if fingerprint_only else "inspect", str(snapshot)], job)
        reply["input"] = identity
        return reply

    @api.operation("tools_zword_owned_inspect", scope="preview")
    def tools_zword_owned_inspect() -> dict:
        """Read static PE metadata of the exact configured first-party cas-project.exe without running it."""
        source, job = _owned_editor(ctx), _job(ctx)
        snapshot, identity = _snapshot(source, job, limit=128 * 1024 * 1024, allow_shared=True)
        reply = _run(ctx, "zword", ["inspect", str(snapshot), "--limit", "64"], job)
        reply["input"] = identity
        return reply

    @api.operation("tools_rea_owned_imports", scope="preview")
    def tools_rea_owned_imports() -> dict:
        """Inspect imports of the exact configured first-party cas-project.exe through REA's offline parser."""
        source, job = _owned_editor(ctx), _job(ctx)
        snapshot, identity = _snapshot(source, job, limit=128 * 1024 * 1024, allow_shared=True)
        reply = _run(ctx, "rea", ["inspect-pe-imports", str(snapshot), "--max-dlls", "128", "--max-functions", "4096", "--json", "--no-retain"], job)
        reply["input"] = identity
        return reply

    @api.operation("tools_rea_contract", scope="preview")
    def tools_rea_contract(path: str) -> dict:
        """Inspect one first-party OpenAPI JSON contract offline with internal references only."""
        source = _input(ctx, path, {".json"}, 8 * 1024 * 1024)
        job = _job(ctx)
        snapshot, identity = _snapshot(source, job, limit=8 * 1024 * 1024)
        try:
            data = json.loads(snapshot.read_text(encoding="utf-8-sig"))
        except (ValueError, UnicodeError, RecursionError) as error:
            raise ValueError("Provide a valid bounded OpenAPI JSON document") from error
        if not isinstance(data, dict) or not ("openapi" in data or "swagger" in data):
            raise ValueError("Input must declare an OpenAPI or Swagger version")
        _local_refs(data)
        reply = _run(ctx, "rea", ["inspect-api-contract", str(snapshot), "--max-file-bytes", "8388608", "--json", "--no-retain"], job)
        reply["input"] = identity
        return reply

    @api.operation("tools_rea_sqlite_schema", scope="preview")
    def tools_rea_sqlite_schema(path: str) -> dict:
        """Read the schema inventory of a project SQLite snapshot through REA without querying row data."""
        source = _input(ctx, path, {".sqlite", ".sqlite3", ".db"}, 32 * 1024 * 1024)
        with _opened(source) as stream:
            if stream.read(16) != b"SQLite format 3\x00":
                raise ValueError("Provide a SQLite database snapshot")
        if any(Path(str(source) + suffix).exists() for suffix in ("-wal", "-journal")):
            raise ValueError("Use a closed consistent SQLite snapshot without WAL or journal companions")
        job = _job(ctx)
        snapshot, identity = _snapshot(source, job, limit=32 * 1024 * 1024)
        reply = _run(ctx, "rea", ["inspect-sqlite-database", str(snapshot), "--schema-scope", "inventory", "--worker-timeout-ms", "10000", "--json", "--no-retain"], job)
        reply["input"] = identity
        return reply

    @api.operation("tools_blender_mesh_qa", scope="preview")
    def tools_blender_mesh_qa(path: str, export_glb: bool = False) -> dict:
        """Validate authored mesh JSON with isolated native Blender and optionally export its geometry to GLB."""
        source = _input(ctx, path, {".json"}, 16 * 1024 * 1024)
        job = _job(ctx)
        input_copy, identity = _snapshot(source, job, limit=16 * 1024 * 1024)
        try:
            data = _mesh(json.loads(input_copy.read_text(encoding="utf-8-sig")))
        except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
            raise ValueError("Provide valid mesh JSON with vertices and faces") from error
        snapshot = job / "mesh.json"
        snapshot.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        helper = Path(__file__).resolve().parents[1] / "utils" / "blender_qa.py"
        _plain(helper, file=True)
        report, output = job / "mesh-report.json", job / "mesh.glb"
        arguments = ["--background", "--factory-startup", "--disable-autoexec", "--offline-mode", "--threads", "1",
                     "--python-exit-code", "1", "--python", str(helper), "--", str(snapshot), str(report), str(output) if export_glb else "none"]
        reply = _run(ctx, "blender", arguments, job, timeout=60)
        if not report.is_file() or report.stat().st_size > 1024 * 1024:
            raise ValueError("Blender did not publish its bounded mesh QA report")
        reply["mesh"] = json.loads(report.read_text(encoding="utf-8"))
        reply["input"] = identity
        reply["helper_sha256"] = _sha(helper)
        if export_glb:
            if not output.is_file() or output.stat().st_size > MAX_INPUT:
                raise ValueError("Blender did not publish a bounded GLB")
            with output.open("rb") as stream:
                if stream.read(4) != b"glTF":
                    raise ValueError("Blender GLB header validation failed")
            reply["export"] = {"path": str(output), "sha256": _sha(output), "bytes": output.stat().st_size}
        return reply
