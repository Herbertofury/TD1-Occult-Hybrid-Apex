"""Read-only qualification for one selected hybrid and its ordinary Human peer."""
from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

from . import cas_companion_peer, menus, occult_owners
from ..utils.sims4_backend import checksum, plain, strict_json


KINDS = {str(flag) for flag in cas_companion_peer.FLAGS}
OCCULTS = cas_companion_peer.FLAGS - {1}
TARGET = {'pid', 'slot_id', 'sim_id', 'household_id', 'save_guid', 'expected_save_sha256'}
MAX_RECEIPT = 1024 * 1024


def _hex(value, size, label):
    if type(value) is not str or re.fullmatch(r'[0-9a-f]{%s}' % size, value) is None:
        raise ValueError('Use an exact ' + label + '.')
    return value


def _id(value):
    if type(value) is not str or re.fullmatch(r'[1-9][0-9]{0,19}', value) is None or int(value) >= 2**64:
        raise ValueError('Use an exact native positive uint64 identity.')
    return value


def _target(session, target):
    if (type(target) is not dict or set(target) != TARGET or type(target.get('pid')) is not int or
            not 0 < target['pid'] < 2**32 or target['pid'] != session.identity['pid'] or
            type(target.get('slot_id')) is not int or not 0 < target['slot_id'] < 0xffffffff):
        raise ValueError('Use the reviewed normal slot and exact current process, not a scratch slot or backup.')
    _hex(target['expected_save_sha256'], 64, 'reviewed save hash')
    for field in ('sim_id', 'household_id', 'save_guid'):
        _id(target[field])
    return dict(target)


def _root(ctx, session, *, create=False):
    import reusable_profile

    _, journal, registered, original = reusable_profile.load(session.state)
    registered = plain(registered, directory=True)
    scratch = plain(ctx.scratch, directory=True)
    if (journal.get('qa_mode') != 'companions' or journal.get('phase') != 'active' or
            session.identity.get('test_token') != journal.get('token') or
            Path(session.identity.get('profile', '')) != registered or
            plain(Path(ctx.profile), directory=True) != registered or registered == original or
            registered in original.parents or original in registered.parents):
        raise ValueError('The exact marked disposable companion profile did not verify.')
    for private in (registered, original, getattr(ctx, 'game', None)):
        if private and (scratch == Path(private) or Path(private) in scratch.parents):
            raise ValueError('Selected-hybrid evidence must stay outside profiles and the game directory.')
    evidence = scratch / 'cas-selected-hybrid'
    if create:
        evidence.mkdir(exist_ok=True)
    return plain(evidence, directory=True) if evidence.exists() else evidence


def _roster(live, selected):
    pair = cas_companion_peer.roster(live, selected)
    return sorted((_id(sid) for sid in pair), key=int)


def _scope(live, target, pair, sid, slot):
    from game_save import _save_live_context

    _save_live_context(live, dict(target, sim_id=sid))
    if (_roster(live, sid) != pair or live['save_slot'] != slot or
            type(live.get('clock_speed')) is not int or live['clock_speed'] != 0 or
            type(live['sim'].get('current_form')) is not int or live['sim']['current_form'] != 1 or
            live.get('sim_time_source') != 'services.time_service().sim_now' or
            live['runtime_queries'].get('sim_now_ticks') != 'returned-value' or
            type(live.get('sim_now_ticks')) is not str or
            re.fullmatch(r'0|[1-9][0-9]{0,19}', live['sim_now_ticks']) is None or int(live['sim_now_ticks']) >= 2**64):
        raise ValueError('The exact paused Human-form household or native simulation timeline changed.')
    return {field:live[field] for field in ('save_slot', 'household_id', 'save_guid', 'zone_id',
                                            'client_id', 'sim_now_ticks')}


def _file_stamp(path, limit=None):
    path = plain(path)
    first = path.stat()
    if first.st_nlink != 1 or first.st_size <= 0 or (limit is not None and first.st_size > limit):
        raise ValueError('Review requires an ordinary, bounded, independently owned file.')
    digest = checksum(path)
    last = path.stat()
    fields = ('st_dev', 'st_ino', 'st_nlink', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
    if any(getattr(first, attr) != getattr(last, attr) for attr in fields):
        raise ValueError('The reviewed save or retained evidence changed during the read.')
    return {'sha256': digest, 'identity': [getattr(last, attr) for attr in fields]}


def _slot_family(ctx, target):
    root = plain(Path(ctx.profile) / 'saves', directory=True)
    primary = f"Slot_{target['slot_id']:08x}.save"
    masks = re.compile(re.escape(primary) + r'(?:\.(?:(?:day|week|month)\.)?ver[0-9]{1,2})?', re.IGNORECASE)
    matches = [path for path in root.iterdir() if masks.fullmatch(path.name)]
    if len(matches) > 64 or len({path.name.casefold() for path in matches}) != len(matches):
        raise ValueError('The exact normal slot and its backup family are ambiguous.')
    rows = {path.name: _file_stamp(path) for path in matches}
    if rows.get(primary, {}).get('sha256') != target['expected_save_sha256']:
        raise ValueError('The reviewed primary slot changed; no backup or scratch fallback is permitted.')
    if len({tuple(row['identity'][:2]) for row in rows.values()}) != len(rows):
        raise ValueError('The normal save and its backups share an unexpected file identity.')
    return rows


def _disk(ctx, target, pair, peer):
    first = _slot_family(ctx, target)
    selected = cas_companion_peer.indexed(ctx, target, sorted(pair))
    ordinary = cas_companion_peer.indexed(ctx, dict(target, sim_id=peer), sorted(pair))
    index_fields = ('household_record_sha256', 'resource_sha256')
    if (first != _slot_family(ctx, target) or any(selected.get(key) != ordinary.get(key) for key in index_fields) or
            any(row.get('file_sha256') != target['expected_save_sha256'] or row.get('sim', {}).get('id') != sid
                or row.get('sim', {}).get('household_id') != target['household_id']
                or row.get('save_file_written') is not False for row, sid in ((selected, target['sim_id']), (ordinary, peer)))):
        raise ValueError('The independently indexed selected and peer records changed or differ from the reviewed save.')
    index = {key:_hex(selected.get(key), 64, 'indexed save hash') for key in index_fields}
    index['sim_records'] = {sid:_hex(row.get('sim_record_sha256'), 64, 'indexed Sim record hash')
        for row, sid in ((selected, target['sim_id']), (ordinary, peer))}
    return dict(index=index, slot_family=first)


def _appearance(value):
    if not isinstance(value, dict):
        raise ValueError('A native owner has no complete retained appearance.')
    fields = value.get('field_sha256')
    _hex(value.get('appearance_sha256'), 64, 'native appearance hash')
    if not isinstance(fields, dict) or not fields:
        raise ValueError('A native owner has no exact field hashes.')
    for digest in fields.values():
        _hex(digest, 64, 'native appearance field hash')
    return {key:value[key] for key in ('appearance_sha256', 'field_sha256')}


def _capture_authority(data, session, target, pair, sid, slot, hybrid):
    runtime = dict(pid=target['pid'], script_sha256=session.identity['script_sha256'], generation=session.generation)
    stable = data.get('stability', {})
    membership = data.get('membership', {})
    direct = membership.get('direct', {})
    flags = direct.get('present_flags')
    if (data.get('ok') is not True or data.get('runtime') != runtime or
            data.get('target') != dict(sim_id=sid, household_id=target['household_id'], save_guid=target['save_guid']) or
            data.get('capture_mode') != 'native-one-request' or data.get('fallback_used') is not False or
            data.get('game_mutations_submitted') is not False or data.get('errors') != [] or
            data.get('unsupported_form_flags') != [] or data.get('shared_wrapper_ids') != {} or
            any(stable.get(key) is not True for key in ('require_paused', 'observed_boundaries_equal',
                'ending_runtime_identity_verified', 'single_game_thread_action')) or
            stable.get('event_loop_yielded') is not False or stable.get('atomic') is not False or
            membership.get('consistent_across_reads') is not True or direct.get('complete') is not True or
            not isinstance(flags, list) or any(type(flag) is not int for flag in flags) or
            flags != (sorted(OCCULTS) if hybrid else []) or set(direct.get('queries', {})) != KINDS - {'1'}):
        raise ValueError('Native owner inventory is partial, unsupported, or belongs to another runtime or membership.')
    for key, row in direct['queries'].items():
        if row.get('query') != 'returned-value' or row.get('has_occult') is not (int(key) in flags):
            raise ValueError('A direct native membership query is missing or contradictory.')
    initial, final = data['raw_before'], data['raw_after']
    scope = _scope(initial, target, pair, sid, slot)
    if _scope(final, target, pair, sid, slot) != scope:
        raise ValueError('The native owner context moved within the observation.')
    forms = data.get('forms', {})
    active = data.get('active_live', {})
    if set(forms) != KINDS or type(active.get('reported_current_form')) is not int or active['reported_current_form'] != 1:
        raise ValueError('The selected Live appearance or complete native form inventory is unavailable.')
    appearance = _appearance(active.get('appearance'))
    from apex_core.form_appearance import fingerprint
    for boundary in (initial, final):
        packed = boundary['sim'].get('full_appearance', {}).get('typed_payload')
        if not isinstance(packed, dict) or _appearance(fingerprint(packed)) != appearance:
            raise ValueError('The retained active appearance disagrees with its typed native fields.')
    references = []
    normalized = {}
    for key, row in forms.items():
        stored = hybrid
        if not hybrid and key != '1':
            if (row.get('query') != 'absent' or row.get('stored_form_present') is not False or
                    row.get('native_wrapper_id') is not None or row.get('appearance') is not None):
                raise ValueError('The ordinary peer acquired an unexpected native owner.')
            continue
        wrapper = _id(row.get('native_wrapper_id'))
        native_context = row.get('native_owner_context', {})
        if (row.get('query') != 'returned-value' or row.get('stored_form_present') is not stored or
                row.get('source') != ('native-form-map' if stored else 'current-live-only') or
                (stored and wrapper in pair) or (not stored and wrapper != sid) or
                native_context.get('ending_boundary_rechecked') is not True or native_context.get('ending_context_equal') is not True):
            raise ValueError('The native observation did not verify its independent appearance owner.')
        references.append(wrapper)
        look = _appearance(row.get('appearance'))
        if hybrid:
            for boundary in (initial, final):
                owners = [form for form in boundary['sim'].get('form_appearances', []) if str(form.get('flags')) == key]
                if len(owners) != 1 or owners[0].get('sim_id') != wrapper:
                    raise ValueError('A stored native owner is absent or changed during capture.')
                packed = owners[0].get('appearance', {}).get('typed_payload')
                if not isinstance(packed, dict) or _appearance(fingerprint(packed)) != look:
                    raise ValueError('A stored appearance disagrees with its typed native fields.')
        normalized[key] = dict(appearance=look, native_context=native_context.get('fields', {}), wrapper_id=wrapper)
    if (len(set(references)) != len(references) or appearance != normalized['1']['appearance'] or
            (not hybrid and any(boundary['sim'].get('occult_flags') != 1 or boundary['sim'].get('form_appearances') != []
                                for boundary in (initial, final)))):
        raise ValueError('The active Human appearance differs from its owner or the ordinary peer is no longer sole Human.')
    return dict(scope=scope, request_id=_hex(data.get('native_request_id'), 32, 'native owner read request ID'),
        active=appearance, forms=normalized, membership=direct['queries'],
        projected_flags=initial['sim']['occult_flags'], outfit_sha256=initial['sim']['outfit_sha256'])


def _read_capture(ctx, session, target, pair, sid, slot, hybrid, ref):
    data = occult_owners._capture(ctx, ref['capture_id'], ref['capture_sha256'])
    return _capture_authority(data, session, target, pair, sid, slot, hybrid)


def _observe(ctx, session, target, pair, sid, slot, hybrid):
    reply = occult_owners._native_scan(ctx, sid, target['household_id'], target['save_guid'],
                                     require_paused=True, fallback_legacy=False)
    if reply.get('ok') is not True:
        raise cas_companion_peer.PeerObservationError(reply)
    ref = {key:reply[key] for key in ('capture_id', 'capture_sha256')}
    try:
        return ref, _read_capture(ctx, session, target, pair, sid, slot, hybrid, ref)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
        raise cas_companion_peer.PeerObservationError(ref) from error


def _pair(first, second):
    if first['scope'] != second['scope'] or first['request_id'] == second['request_id']:
        raise ValueError('The exact selected hybrid and ordinary peer were not read independently in the same paused scope.')


def _sealed(ctx, session, target, pair):
    return cas_companion_peer._seal(ctx, session, target, target['sim_id'], sorted(pair))


def _agrees_with_seal(capture, seal):
    return ({lane: row['appearance'] for lane, row in capture['forms'].items()} ==
            {lane: _appearance(row) for lane, row in seal['appearances'].items()})


def _preservation(session):
    state = session.request('cas_preservation_status')
    if (state.get('ok') is not True or state.get('writer') != 'existing-hybrid-mod' or
            state.get('automatic_return_authority') != 'companion' or state.get('competing_stabilizers') is not False or
            state.get('entry_guard_ready') is not True or state.get('save_guard_ready') is not True or
            state.get('appearance_written') is not False):
        raise ValueError('The exact single companion writer and native preservation gates were not verified.')
    return {key:state.get(key) for key in ('companion_visit', 'requires_review', 'pending_sim_ids')}


def current_target(ctx, session, live):
    """Pin a selected hybrid to its own sealed save before issuing a CAS command."""
    import reusable_profile
    from apex_core import form_bank_seal
    _, journal, _, _ = reusable_profile.load(session.state)
    if journal.get('qa_mode') != 'companions':
        return None
    _root(ctx, session)
    status = session.request('cas_preservation_status')
    if (status.get('ok') is not True or status.get('companion_entry_protocol') != 'apex/companion-entry-1'
            or status.get('writer') != 'existing-hybrid-mod'):
        raise ValueError('This script cannot bind a selected hybrid to its native companion visit.')
    sid = _id(live['sim']['id'])
    key = _id(live['save_guid']) + ':' + sid
    path = plain(Path(ctx.profile) / 'TD1_OccultHybridApexData/form_bank_seals.json')
    record = form_bank_seal._store(path)['records'].get(key)
    if not isinstance(record, dict):
        raise ValueError('A verified native hybrid save is required before the full household visit.')
    form_bank_seal._seal_owner_authority(session.identity, key, path, record)
    return _target(session, dict(pid=session.identity['pid'], slot_id=live['save_slot'],
        sim_id=sid, household_id=live['household_id'], save_guid=live['save_guid'],
        expected_save_sha256=record['file_sha256']))


def prepare(ctx, session, live, mode, target):
    """Retain the reviewed normal slot, sealed hybrid and independent Human before entry."""
    target = _target(session, target)
    sid = target['sim_id']
    if mode not in ('full', 'native-full', 'mccc-full'):
        raise ValueError('Selected-hybrid qualification requires the existing household full editor.')
    _root(ctx, session)
    state = _preservation(session)
    current = state.get('companion_visit') or {}
    if state.get('requires_review') is not False or current.get('state') in ('entering', 'entered', 'retained', 'recovery-required'):
        raise ValueError('A current native visitation or preservation hold remains unresolved.')
    pair = _roster(live, sid)
    peer = next(member for member in pair if member != sid)
    scope = _scope(live, target, pair, sid, target['slot_id'])
    disk = _disk(ctx, target, pair, peer)
    seal = _sealed(ctx, session, target, pair)
    selected_ref, selected = _observe(ctx, session, target, pair, sid, target['slot_id'], True)
    peer_ref, observed_peer = _observe(ctx, session, target, pair, peer, target['slot_id'], False)
    _pair(selected, observed_peer)
    if (selected['scope'] != scope or selected['outfit_sha256'] != live['sim'].get('outfit_sha256') or
            not _agrees_with_seal(selected, seal) or
            _sealed(ctx, session, target, pair) != seal or _disk(ctx, target, pair, peer) != disk or
            _preservation(session) != state):
        raise ValueError('The direct native before appearances or reviewed normal slot lineage changed.')
    uid = uuid4().hex
    path = _root(ctx, session, create=True) / (uid + '.json')
    menus._write(path, dict(schema=1, kind='selected-hybrid-before', id=uid, generation=session.generation,
        script_sha256=session.identity['script_sha256'], target=target, mode=mode, roster=pair, peer_id=peer,
        scope=scope, disk=disk, seal=seal, selected_before=selected_ref, peer_before=peer_ref), exclusive=True)
    return dict(selected_before_id=uid, selected_before_sha256=checksum(path))


def _load_verified(ctx, session, reference, target):
    target = _target(session, target)
    uid = _hex(reference.get('selected_before_id'),32,'selected-hybrid before ID')
    digest = _hex(reference.get('selected_before_sha256'),64,'selected-hybrid before hash')
    path = plain(_root(ctx, session) / (uid + '.json'))
    stamp = _file_stamp(path, MAX_RECEIPT)
    if stamp['sha256'] != digest:
        raise ValueError('The selected-hybrid before proof changed.')
    row = strict_json(path.read_bytes())
    if (_file_stamp(path, MAX_RECEIPT) != stamp or row.get('schema') != 1 or row.get('kind') != 'selected-hybrid-before' or
            row.get('id') != uid or row.get('target') != target or row.get('generation') != session.generation or
            row.get('script_sha256') != session.identity['script_sha256']):
        raise ValueError('Selected-hybrid before proof belongs to another target or runtime generation.')
    sid, peer, pair, slot = target['sim_id'], _id(row['peer_id']), row['roster'], target['slot_id']
    if sid == peer or pair != sorted((sid,peer),key=int):
        raise ValueError('Retained selected and ordinary owner identities are ambiguous.')
    first = _read_capture(ctx, session, target, pair, sid, slot, True, row['selected_before'])
    second = _read_capture(ctx, session, target, pair, peer, slot, False, row['peer_before'])
    _pair(first,second)
    if (first['scope'] != row['scope'] or _disk(ctx, target, pair, peer) != row['disk'] or
            _sealed(ctx, session, target, pair) != row['seal'] or not _agrees_with_seal(first, row['seal'])):
        raise ValueError('Retained native owners or their exact original disk/seal lineage changed.')
    return row, first, second


def load(ctx, session, reference, target):
    """Reopen immutable before evidence and revalidate the exact normal save lineage."""
    return _load_verified(ctx, session, reference, target)[0]


def _bound_entry(ctx, session, reference, entry_id, target):
    from .cas_room import _retained

    before, selected, ordinary = _load_verified(ctx, session, reference, target)
    entry = _retained(ctx, entry_id, 'cas_enter')
    result = entry['result']
    native = result.get('native_frontdoor') or {}
    visit_id = _hex(native.get('id'), 32, 'fresh companion visit ID')
    serial = native.get('entry_serial')
    if (result.get('companion_selected_before') != reference or result.get('ok') is not True or
            result.get('request_state') != 'completed' or result.get('transition') != 'cas-entry-submitted' or
            result.get('requested_editor') != 'existing-household-full' or result.get('retry_safe') is not False or
            result.get('cas_visible_verified') is not False or
            result.get('entry_route') != ('mccc-hybrid-through-companion-frontdoor' if before['mode'] == 'mccc-full'
                                          else 'native-hybrid-through-companion-frontdoor') or
            native.get('schema') != 1 or native.get('stage') != 'native-command-returned' or
            native.get('writer') != 'companion' or native.get('full_household') is not True or
            native.get('native_command_invoked') is not True or native.get('native_command_submitted') is not True or
            native.get('native_appearance_written') is not False or native.get('retry_safe') is not False or
            native.get('members') != [{'sim_id':target['sim_id']}] or
            sorted(native.get('roster_sim_ids', []), key=int) != before['roster'] or
            any(native.get(key) != target[key] for key in ('pid','save_guid','household_id','sim_id','slot_id')) or
            any(native.get(key) != before['scope'][key] for key in ('zone_id','client_id')) or
            type(serial) is not int or not 0 < serial < 2**64):
        raise ValueError('The retained entry has no exact submitted selected-hybrid companion visit and native epoch.')
    _hex(native.get('original_sha256'),64,'companion native original hash')
    _hex(result.get('request_id'),32,'native entry request ID')
    if _scope(result.get('before', {}), target, before['roster'], target['sim_id'], target['slot_id']) != before['scope']:
        raise ValueError('The native entry began in a different Live scope.')
    if result['before']['sim'].get('outfit_sha256') != selected['outfit_sha256']:
        raise ValueError('The selected outfit changed before the native entry command.')
    bound = dict(reference=dict(reference), target=dict(target), entry_id=entry_id,
                 entry_sha256=_hex(entry.get('response_sha256'),64,'completed entry response hash'),
                 visit_id=visit_id, entry_serial=serial)
    return bound, before, selected, ordinary


def bind_entry(ctx, session, reference, entry_id, target):
    """Bind the before proof to its actual first-party completed CAS entry."""
    return _bound_entry(ctx, session, reference, entry_id, target)[0]


def _compare(first, last):
    if first['request_id'] == last['request_id']:
        raise ValueError('Before and return must be separate native owner reads.')
    changes = {}
    for lane in sorted(first['forms'], key=int):
        a, b = first['forms'][lane], last['forms'][lane]
        if a['appearance'] != b['appearance']:
            fields_a = a['appearance']['field_sha256']
            fields_b = b['appearance']['field_sha256']
            changes[lane] = sorted(key for key in fields_a.keys() | fields_b.keys() if fields_a.get(key) != fields_b.get(key))
    return dict(changed_forms=changes, active_changed=first['active'] != last['active'],
        direct_membership_equal=first['membership'] == last['membership'],
        projected_membership_equal=first['projected_flags'] == last['projected_flags'],
        native_context_equal=all(first['forms'][lane]['native_context'] == last['forms'][lane]['native_context']
                                 for lane in first['forms']),
        changed_wrapper_ids=[lane for lane in first['forms'] if first['forms'][lane]['wrapper_id'] != last['forms'][lane]['wrapper_id']])


def _cancel_client_continuity(ctx, bound, visit, previous, current, action, origin, live):
    """Prove the new distributor client came from this exact native discard."""
    from . import cas_room, cas_cancel
    if current['client_id'] == previous['client_id']:
        return None
    if (action != 'cancel' or not isinstance(origin, dict) or origin.get('selected_hybrid') != bound
            or not isinstance(live, dict) or visit.get('state') != 'verified'
            or previous['save_slot'] != bound['target']['slot_id'] or current['save_slot'] != 0
            or any(current[k] != previous[k] for k in ('sim_now_ticks','save_guid','household_id','zone_id'))
            or any(live.get(k) != current[k] for k in current) or live.get('clock_speed') != 0
            or live.get('sim', {}).get('id') != bound['target']['sim_id']):
        raise ValueError('A replacement client requires the same paused household, timeline and confirmed Cancel.')
    before, after = _id(previous['client_id']), _id(current['client_id'])
    decision = visit.get('editor_decision') or {}
    if (decision.get('kind') != 'cancel' or decision.get('source') != 'game-owned-discard-controls'
            or decision.get('entry_serial') != bound['entry_serial'] or decision.get('visit_id') != bound['visit_id']
            or visit.get('automatic') is not True or visit.get('acceptance_inferred') is not False
            or visit.get('save_file_written') is not False or visit.get('bank_written') is not False):
        raise ValueError('The replacement client has no exact native companion Cancel decision.')
    uid = _hex(origin['origin_id'],32,'bound CAS origin')
    root = cas_room._root(ctx)
    path = plain(root / ('return-' + uid + '.json'))
    sha = checksum(path)
    cancel = cas_room._read(path)
    verified = cas_cancel.confirmed_discard(ctx, origin, sha)
    discard = plain(root / ('discard-edits-' + uid + '.json'))
    message = cas_room._read(discard).get('native_decision') or {}
    if (checksum(path) != sha or checksum(discard) != verified['proof_sha256']
            or message.get('state') != 'discard-intent-observed' or message.get('ok') is not True
            or message.get('decision') != decision
            or decision.get('cancel_request_id') != cancel.get('native_request_id')
            or decision.get('discard_request_id') != verified['native_request_id']):
        raise ValueError('The recorded Cancel or discard control belongs to a different visit.')
    return dict(previous_client=before, return_client=after, same_paused_tick=True,
                cancel_sha256=sha, confirmed_discard_sha256=verified['proof_sha256'])


def returned(ctx, session, bound, action, *, origin=None, live=None):
    """Compare fresh slot-zero state after the controller's independently verified return.

    This establishes appearance content equality, never a native editor decision.
    Accept has no supported exact intended-delta proof in the current host contract.
    """
    if action not in ('cancel','accept'):
        raise ValueError('Use the exact completed CAS return action from the controller.')
    target, reference = bound['target'], bound['reference']
    verified, row, first, second = _bound_entry(ctx, session, reference, bound['entry_id'], target)
    if verified != bound:
        raise ValueError('The exact selected-hybrid entry and visit binding changed.')
    sid, peer, pair = target['sim_id'], row['peer_id'], row['roster']
    before_visit = (_preservation(session).get('companion_visit') or {})
    if (before_visit.get('visit_id') != bound['visit_id'] or before_visit.get('save_guid') != target['save_guid'] or
            before_visit.get('entry_serial') != bound['entry_serial']):
        raise ValueError('The observed scratch return does not belong to the exact selected-hybrid visit epoch.')
    refs = {}
    try:
        refs['selected_after'], selected = _observe(ctx, session, target, pair, sid, 0, True)
        refs['peer_after'], ordinary = _observe(ctx, session, target, pair, peer, 0, False)
        _pair(selected, ordinary)
        continuity = _cancel_client_continuity(ctx, bound, before_visit, row['scope'], selected['scope'],
                                               action, origin, live)
        if (any(selected['scope'][key] != row['scope'][key] for key in ('zone_id','save_guid','household_id')) or
                len({owner['request_id'] for owner in (first, second, selected, ordinary)}) != 4 or
                (_preservation(session).get('companion_visit') or {}) != before_visit or
                _disk(ctx, target, pair, peer) != row['disk'] or _sealed(ctx, session, target, pair) != row['seal']):
            raise ValueError('The paused scratch owner or protected normal save authority changed during return observation.')
    except cas_companion_peer.PeerObservationError as error:
        return dict(ok=False, action=action, outcome='native-owner-inventory-unverified', observations=refs,
                    failed_capture=error.reference, selected_hybrid_preserved=False, expected_edit_verified=False,
                    save_requested=False, appearance_written=False, disk_save_authority=False)
    hybrid_changes, human_changes = _compare(first, selected), _compare(second, ordinary)
    from . import cas_trait_order
    for baseline, observed, owner, changes in ((first, selected, sid, hybrid_changes),
                                               (second, ordinary, peer, human_changes)):
        delta = {}
        for lane, reference in baseline['forms'].items():
            a = reference['native_context']
            b = observed['forms'][lane]['native_context']
            if a != b:
                delta[lane] = {k: dict(before=a.get(k), after=b.get(k))
                               for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
        changes['native_owner_context_changes'] = delta
        changes['context_review'] = cas_trait_order.assess(ctx, session, target, owner, delta, baseline['forms'])
    def unchanged(changes):
        return (not changes['changed_forms'] and not changes['active_changed'] and changes['direct_membership_equal']
                and changes['projected_membership_equal'] and
                changes['context_review']['state'] in ('unchanged', 'membership-equal-order-changed'))
    stable = (unchanged(hybrid_changes) and unchanged(human_changes) and before_visit.get('state') == 'verified' and
              before_visit.get('save_file_written') is False and before_visit.get('bank_written') is False)
    return dict(ok=stable if action == 'cancel' else False, action=action, runtime_slot=0,
        selected_hybrid_preserved=stable, ordinary_peer_appearance_equal=unchanged(human_changes),
        client_continuity=continuity,
        selected_hybrid_comparison=hybrid_changes, ordinary_peer_comparison=human_changes,
        observations={**refs, 'selected_before':row['selected_before'], 'peer_before':row['peer_before']},
        native_visit_state=before_visit['state'], expected_edit_verified=False, editor_decision_inferred=False,
        outcome=('observed-preserved' if stable else 'owner-preservation-unverified') if action == 'cancel'
                else 'accepted-native-delta-proof-unavailable',
        save_requested=False, appearance_written=False, disk_save_authority=False)
