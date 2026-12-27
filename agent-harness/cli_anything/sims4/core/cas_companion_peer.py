"""Read-only, sealed paired-household authority for Human CAS entry only."""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from . import occult_owners, menus
from ..utils.sims4_backend import plain, checksum, strict_json

FLAGS = {1, 2, 4, 8, 16, 32, 64}


def candidate(ctx, session, live):
    """Select this extra guard only for the registered companion hybrid layout.

    Absence of this adapter's candidate never grants companion-room authority;
    that still requires the exact retained successful preflight in _bind.
    """
    import reusable_profile
    _, journal, profile, _ = reusable_profile.load(session.state)
    if journal.get('qa_mode') != 'companions':
        return False
    human = live['sim']['id']
    pair = roster(live, human)
    other = next(s for s in pair if s != human)
    path = Path(profile) / 'TD1_OccultHybridApexData/form_bank_seals.json'
    if not path.exists():
        return False
    from apex_core import form_bank_seal
    row = form_bank_seal._store(plain(path))['records'].get(live['save_guid'] + ':' + other)
    return isinstance(row, dict) and isinstance(row.get('appearances'), dict) and len(row['appearances']) > 1


class PeerObservationError(ValueError):
    def __init__(self, result):
        super().__init__('Native companion peer observation failed; no fallback or input permitted.')
        self.reference = {k:result[k] for k in ('capture_id', 'capture_sha256') if k in result}


def roster(live, human):
    p = live.get('persistence', {})
    first, second = p.get('household_sim_ids'), p.get('persisted_household_sim_ids')
    if (not isinstance(first, list) or len(first) != 2 or len(set(first)) != 2 or
            human not in first or not isinstance(second, list) or sorted(first) != sorted(second)):
        raise ValueError('Companion entry requires one exact durable Human/hybrid pair.')
    return sorted(first)


def _root(ctx):
    root = plain(ctx.scratch, directory=True)
    for name in ('profile', 'original', 'game'):
        p = getattr(ctx, name, None)
        if p and (root == Path(p) or Path(p) in root.parents):
            raise ValueError('Companion peer evidence must stay outside profiles/game files.')
    result = root / 'cas-companion-peer'
    result.mkdir(exist_ok=True)
    return plain(result, directory=True)


def indexed(ctx, target, pair):
    from save_household import read
    path = plain(Path(ctx.profile) / 'saves' / f"Slot_{target['slot_id']:08x}.save")
    digest = target['expected_save_sha256']
    result = read(path, digest, target['household_id'], target['sim_id'])
    if (result.get('save_guid') != target['save_guid'] or result.get('slot_id') != target['slot_id'] or
            result.get('selected_membership_verified') is not True or result.get('selected_household_is_active') is not True or
            sorted(result.get('household', {}).get('member_ids', [])) != pair):
        raise ValueError('The independently indexed save does not contain the exact paired household.')
    return result


def _seal(ctx, session, target, peer, pair):
    from apex_core import form_bank_seal as seal, form_appearance
    path = plain(Path(ctx.profile) / 'TD1_OccultHybridApexData/form_bank_seals.json')
    bank = plain(path.with_name('form_bank.json'))
    key = target['save_guid'] + ':' + peer
    row = seal._store(path)['records'].get(key)
    if not isinstance(row, dict):
        raise ValueError('No exact sealed seven-form companion peer.')
    seal._seal_owner_authority(session.identity, key, path, row)
    expected = dict(target, sim_id=peer)
    if (row.get('state') not in ('sealed', 'reconciled') or row.get('sealed') is not True or
            row.get('identity', {}).get('script_sha256') != session.identity.get('script_sha256') or
            row.get('file_sha256') != target['expected_save_sha256'] or
            any(row.get('target', {}).get(k) != expected[k] for k in ('slot_id', 'save_guid', 'household_id', 'sim_id')) or
            sorted(row.get('save_group', {}).get('roster_sim_ids', [])) != pair or
            set(row.get('appearances', {})) != {str(n) for n in FLAGS} or
            seal._hash(seal._record(bank, key)) != row.get('bank_record_sha256')):
        raise ValueError('The companion seal/bank does not authorize this exact saved seven-form peer.')
    return dict(seal_file_sha256=checksum(path), seal_sha256=row['seal_sha256'], bank_record_sha256=row['bank_record_sha256'],
        appearances={n:form_appearance.fingerprint(v) for n, v in row['appearances'].items()})


def capture(ctx, session, target, peer):
    result = occult_owners._native_scan(ctx, peer, target['household_id'], target['save_guid'],
                                       require_paused=True, fallback_legacy=False)
    try:
        return _complete_capture(ctx, session, target, peer, result)
    except (ValueError, OSError, KeyError, TypeError):
        raise PeerObservationError(result) from None


def _complete_capture(ctx, session, target, peer, result):
    if result.get('ok') is not True:
        raise PeerObservationError(result)
    data = occult_owners._capture(ctx, result['capture_id'], result['capture_sha256'])
    if (data.get('capture_mode') != 'native-one-request' or data.get('fallback_used') is not False or
            data.get('target') != dict(sim_id=peer, household_id=target['household_id'], save_guid=target['save_guid']) or
            data.get('runtime') != dict(pid=session.identity['pid'], script_sha256=session.identity['script_sha256'], generation=session.generation) or
            data.get('game_mutations_submitted') is not False or data.get('errors') != [] or
            data.get('unsupported_form_flags') != [] or data.get('shared_wrapper_ids') or
            data.get('stability', {}).get('require_paused') is not True or
            data.get('stability', {}).get('single_game_thread_action') is not True or
            data.get('stability', {}).get('event_loop_yielded') is not False or
            data.get('membership', {}).get('consistent_across_reads') is not True or
            data.get('membership', {}).get('direct', {}).get('complete') is not True or
            set(data['membership']['direct'].get('present_flags', [])) != FLAGS - {1} or
            set(data.get('forms', {})) != {str(n) for n in FLAGS}):
        raise ValueError('Native companion peer inventory is partial, unknown, or belongs to another generation.')
    for row in data['forms'].values():
        if row.get('query') != 'returned-value' or row.get('stored_form_present') is not True:
            raise ValueError('The native companion peer dropped an independent form.')
    return dict(capture_id=result['capture_id'], capture_sha256=result['capture_sha256']), data


def readable_capture(ctx, reference):
    """Read exact retained diagnostic bytes, including unsuccessful attempts.

    This grants no restoration/admission authority. Partial results are useful
    evidence even when the normal complete-capture validator refuses them.
    """
    from .live import _pattern
    uid = _pattern(reference.get('capture_id'), r'[a-f0-9]{32}', 'peer capture ID')
    digest = _pattern(reference.get('capture_sha256'), r'[a-f0-9]{64}', 'peer capture hash')
    path = plain(occult_owners._root(ctx) / (uid + '.json'))
    if path.stat().st_size > 16*1024*1024 or checksum(path) != digest:
        raise ValueError('Readable peer capture bytes do not match their independent hash.')
    value = strict_json(path.read_bytes())
    if (value.get('capture_id') != uid or value.get('schema') not in
            ('sims4/occult-owners-1', 'sims4/native-owner-attempt-1')):
        raise ValueError('Unknown retained peer diagnostic schema.')
    return value


def differences(before, after):
    """Report only observed normalized differences; unknown never means equal."""
    rows = after.get('forms', {})
    if not isinstance(rows, dict): rows = {}
    native = after.get('raw_native_inventory', {})
    if not isinstance(native, dict): native = {}
    if not rows and isinstance(native.get('forms'), dict):
        rows = {}
        raw_before = native.get('before') if isinstance(native.get('before'), dict) else {}
        raw_sim = raw_before.get('sim') if isinstance(raw_before.get('sim'), dict) else {}
        raw_forms = raw_sim.get('form_appearances') if isinstance(raw_sim.get('form_appearances'), list) else []
        raw_map = {str(r.get('flags')): r.get('appearance') for r in
                   raw_forms if isinstance(r, dict)}
        for flag, row in native['forms'].items():
            if not isinstance(row, dict): continue
            projected = dict(row)
            if row.get('stored_form_present') is True and str(flag) in raw_map:
                try:
                    projected.update(query='returned-value', appearance=occult_owners._appearance(raw_map[str(flag)]))
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError): pass
            elif row.get('stored_form_present') is False:
                projected['query'] = 'absent'
            rows[str(flag)] = projected
    result = dict(complete_observation=after.get('ok') is True,
        runtime_changed=before.get('runtime') != after.get('runtime'), target_changed=before.get('target') != after.get('target'),
        missing_forms=[], changed_forms=[], unknown_forms=[], forms={}, observation_errors=after.get('errors', []))
    result['membership'] = dict(before=before.get('membership'), after=after.get('membership'))
    result['active_live'] = dict(before=before.get('active_live'), after=after.get('active_live'))
    for flag in sorted(FLAGS):
        key = str(flag); first = before.get('forms', {}).get(key, {}); last = rows.get(key, {})
        if not isinstance(first, dict): first = {}
        if not isinstance(last, dict): last = {}
        a, b = first.get('appearance') or {}, last.get('appearance') or {}
        if not isinstance(a, dict): a = {}
        if not isinstance(b, dict): b = {}
        missing = last.get('query') == 'absent' or last.get('stored_form_present') is False
        readable = last.get('query') == 'returned-value' and isinstance(b.get('field_sha256'), dict) and isinstance(b.get('appearance_sha256'), str)
        fields_a = a.get('field_sha256') if isinstance(a.get('field_sha256'), dict) else {}
        fields_b = b.get('field_sha256') if isinstance(b.get('field_sha256'), dict) else {}
        changed = [k for k in sorted(set(fields_a) | set(fields_b)) if fields_a.get(k) != fields_b.get(k)] if readable else []
        if missing: result['missing_forms'].append(flag)
        elif not readable: result['unknown_forms'].append(flag)
        elif a.get('appearance_sha256') != b.get('appearance_sha256') or changed: result['changed_forms'].append(flag)
        result['forms'][key] = dict(query=last.get('query', 'unknown'), observed_missing=missing,
            before_sha256=a.get('appearance_sha256'), after_sha256=b.get('appearance_sha256'),
            equal_captured_content=(not changed and a.get('appearance_sha256') == b.get('appearance_sha256')) if readable else None,
            changed_fields=changed, field_changes={k:dict(before=fields_a.get(k), after=fields_b.get(k)) for k in changed})
    result['unsupported_form_flags'] = sorted(set(rows) - {str(n) for n in FLAGS})
    result['complete_observation'] = (result['complete_observation'] and not result['missing_forms']
                                      and not result['unknown_forms'] and not result['unsupported_form_flags'])
    return result


def retain_diagnostic(ctx, record, reference, error):
    result = dict(companion_peer_preserved=False, companion_peer_drop_or_drift=True, companion_peer_before=record['before'],
                  companion_peer_after=reference, companion_peer_error=error)
    try:
        before = readable_capture(ctx, record['before'])
        after = readable_capture(ctx, reference) if reference else {}
        result['companion_peer_differences'] = differences(before, after)
    except (ValueError, OSError, TypeError, KeyError):
        result['companion_peer_diagnostic_unreadable'] = True
    uid = uuid4().hex; path = _root(ctx) / ('return-diagnostic-' + uid + '.json')
    menus._write(path, dict(schema=1, kind='companion-peer-return-diagnostic', peer_id=record['peer_id'],
                            generation=record['generation'], target=record['target'], result=result), exclusive=True)
    result['companion_peer_diagnostic'] = dict(id=uid, sha256=checksum(path))
    return result


def prepare(ctx, session, live, mode):
    human = live.get('sim', {}).get('id')
    rows = live.get('persistence', {}).get('household_sim_ids')
    if rows == [human]:
        return None
    pair = roster(live, human)
    if (mode != 'full' or live.get('sim', {}).get('occult_flags') != 1 or live['sim'].get('current_form') != 1 or
            type(live.get('clock_speed')) is not int or live['clock_speed'] != 0 or
            type(live.get('save_slot')) is not int or not 0 < live['save_slot'] < 0xffffffff):
        raise ValueError('Paired companion CAS entry is only supported through the paused existing Human full editor.')
    from game_save import _save_live_context
    _save_live_context(live, dict(sim_id=human, household_id=live['household_id'], save_guid=live['save_guid']))
    peer = next(s for s in pair if s != human)
    save = plain(Path(ctx.profile) / 'saves' / f"Slot_{live['save_slot']:08x}.save")
    target = dict(sim_id=human, household_id=live['household_id'], save_guid=live['save_guid'],
                  slot_id=live['save_slot'], expected_save_sha256=checksum(save))
    disk = indexed(ctx, target, pair)
    sealed = _seal(ctx, session, target, peer, pair)
    reference, observed = capture(ctx, session, target, peer)
    for flag, appearance in sealed['appearances'].items():
        if any(observed['forms'][flag]['appearance'].get(k) != appearance[k] for k in ('appearance_sha256', 'field_sha256')):
            raise ValueError('The native peer differs from its exact sealed appearance; no CAS entry permitted.')
    uid = uuid4().hex
    record = dict(schema=1, kind='sealed-companion-peer-before', generation=session.generation, pid=session.identity['pid'],
        target=target, peer_id=peer, roster=pair, indexed_household_sha256=disk['household_record_sha256'], seal=sealed, before=reference)
    path = _root(ctx) / (uid + '.json')
    menus._write(path, record, exclusive=True)
    return dict(peer_before_id=uid, peer_before_sha256=checksum(path))


def load(ctx, session, reference):
    from .live import _pattern
    uid = _pattern(reference.get('peer_before_id'), r'[a-f0-9]{32}', 'companion peer evidence ID')
    digest = _pattern(reference.get('peer_before_sha256'), r'[a-f0-9]{64}', 'companion peer evidence hash')
    path = plain(_root(ctx) / (uid + '.json'))
    if path.stat().st_size > 16*1024*1024 or checksum(path) != digest:
        raise ValueError('The exact companion peer before evidence changed.')
    record = strict_json(path.read_bytes())
    if (record.get('schema') != 1 or record.get('kind') != 'sealed-companion-peer-before' or
            record.get('generation') != session.generation or record.get('pid') != session.identity['pid']):
        raise ValueError('Companion peer evidence belongs to another process generation.')
    occult_owners._capture(ctx, **dict(ident=record['before']['capture_id'], digest=record['before']['capture_sha256']))
    indexed(ctx, record['target'], record['roster'])
    return record


def returned(ctx, session, record):
    failure = dict(companion_peer_preserved=False, companion_peer_drop_or_drift=True,
                   companion_peer_before=record['before'], companion_peer_after=None)
    try:
        indexed(ctx, record['target'], record['roster'])
        reference, after = capture(ctx, session, record['target'], record['peer_id'])
    except (ValueError, OSError, KeyError, TypeError) as error:
        return retain_diagnostic(ctx, record, getattr(error, 'reference', None),
                                 'Exact saved peer or fresh native owner inventory did not verify; inspect retained evidence.')
    try:
        compared = occult_owners._compare(ctx, record['before']['capture_id'], record['before']['capture_sha256'],
                                         reference['capture_id'], reference['capture_sha256'])
    except (ValueError, OSError, KeyError, TypeError):
        return retain_diagnostic(ctx, record, reference, 'The independent before/after native peer comparison did not verify.')
    try:
        seal_now = _seal(ctx, session, record['target'], record['peer_id'], record['roster'])
    except (ValueError, OSError, KeyError, TypeError):
        result = retain_diagnostic(ctx, record, reference, 'The exact original peer seal/bank changed; no repair or restore was submitted.')
        return dict(result, companion_peer_comparison=compared)
    active = compared.get('active_live', {})
    from . import cas_trait_order
    context = cas_trait_order.assess(ctx, session, record['target'], record['peer_id'],
        compared.get('native_owner_context_changes'), {str(k) for k in FLAGS})
    stable = (seal_now == record['seal'] and compared.get('runtime_changed') is False and
              compared.get('all_captured_form_appearances_equal') is True and
              compared.get('direct_membership_equal') is True and
              context['state'] in ('unchanged', 'membership-equal-order-changed') and
              not compared.get('owner_source_changes') and active.get('appearance_equal') is True and
              active.get('before_reported_form') == active.get('after_reported_form'))
    if not stable:
        return dict(retain_diagnostic(ctx, record, reference, 'The sealed companion peer changed on native return.'),
                    companion_peer_comparison=compared, companion_context_review=context)
    return dict(companion_peer_preserved=stable, companion_peer_before=record['before'], companion_peer_after=reference,
                companion_peer_comparison=compared, companion_peer_drop_or_drift=not stable, companion_context_review=context)


def scratch_admission(ctx, session, live):
    """One read-only peer check for this exact retained scratch-return session.

    No saved-slot or unrelated-household policy is changed. No read is retried,
    and an installed native clear cannot override an unverified known peer.
    """
    if type(live.get('save_slot')) is not int or live['save_slot'] != 0:
        return None
    scratch = getattr(ctx, 'scratch', None)
    if not isinstance(scratch, Path) or not (scratch / 'cas-companion-peer').exists():
        return None
    directory = plain(scratch / 'cas-companion-peer', directory=True)
    paths = list(directory.glob('*.json'))
    originals = [p for p in paths if len(p.stem) == 32 and all(c in '0123456789abcdef' for c in p.stem)]
    matches = []
    for path in originals:
        path = plain(path)
        if path.stat().st_size > 16*1024*1024: continue
        try:
            record = strict_json(path.read_bytes())
        except (ValueError, UnicodeError):
            continue  # Unbound bytes cannot select/lock an unrelated household.
        if not isinstance(record, dict): continue
        target = record.get('target', {})
        if not isinstance(target, dict): continue
        if (record.get('schema') == 1 and record.get('kind') == 'sealed-companion-peer-before' and
                record.get('generation') == session.generation and record.get('pid') == session.identity['pid'] and
                target.get('save_guid') == live.get('save_guid') and target.get('household_id') == live.get('household_id') and
                live.get('sim', {}).get('id') in record.get('roster', [])):
            matches.append(record)
            if len(matches) > 64:
                raise ValueError('This exact session has too many peer authorities; inspect its retained evidence.')
    if not matches: return None
    # Ambiguous before authorities are a local refusal, never a new baseline.
    record = matches[0]
    expected = record.get('roster')
    p = live.get('persistence', {})
    valid_roster = (isinstance(expected, list) and len(expected) == 2 and
        sorted(p.get('household_sim_ids', [])) == sorted(expected) and
        sorted(p.get('persisted_household_sim_ids', [])) == sorted(expected))
    # Independent visits may retain different capture IDs for the same exact
    # saved seal. They are one authority only when target and seal stay exact.
    unique = len({(r.get('peer_id'), str(r.get('target')), str(r.get('seal'))) for r in matches}) == 1
    if not valid_roster or not unique:
        proof = retain_diagnostic(ctx, record, None, 'The exact scratch-return roster or prior peer authority is ambiguous.')
    else:
        proof = returned(ctx, session, record)
    return dict(preflight_clear=proof.get('companion_peer_preserved') is True, peer_id=record.get('peer_id'),
                reason='sealed-companion-peer-verified' if proof.get('companion_peer_preserved') is True else 'scratch-companion-peer-preservation-unverified',
                evidence=proof, save_requested=False, appearance_written=False)
