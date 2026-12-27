"""Read-only verification of per-wrapper trait order changes across CAS loads."""
import base64
import hashlib
from pathlib import Path


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def _ids(values):
    _need(type(values) is list and 0 < len(values) <= 1024, 'Invalid native trait inventory.')
    values_out = []
    for value in values:
        _need(type(value) is str and value.isascii() and value.isdecimal() and len(value) <= 20
              and not value.startswith("0") and int(value) < 1 << 64, 'Invalid native trait ID.')
        values_out.append(int(value))
    _need(len(set(values_out)) == len(values_out), 'Duplicated native trait ID.')
    return tuple(values_out)


_FIELDS = (('SimData', 'attributes', 30), ('PersistableSimInfoAttributes', 'trait_tracker', 10),
           ('PersistableTraitTracker', 'trait_ids', 1))


def _tracker(raw, sid, household_id):
    from save_household import record_id
    from save_metadata import fields
    from apex_core.outfit_snapshot import varint
    _need(isinstance(raw, bytes) and 0 < len(raw) <= 16*1024*1024 and
          record_id(raw, 1) == sid and record_id(raw, 4) == household_id,
          'The native trait record changed owner or household.')
    for _, _, number in _FIELDS:
        rows = [(wire, value) for num, wire, value in fields(raw) if num == number]
        _need(len(rows) == 1 and rows[0][0] == 2, 'Ambiguous, absent or incompatible trait tracker.')
        raw = rows[0][1]
    _need(0 < len(raw) <= 10240, 'Packed trait IDs exceed their bound.')
    out, pos = [], 0
    while pos < len(raw):
        n, pos = varint(raw, pos)
        out.append(str(n))
    return _ids(out)


def _live(record, sid, household_id, guid):
    prefix = 'EA.Sims4.Persistence.'
    _need(record.get('ok') is True and record.get('request_state') == 'completed'
          and record.get('sim_id') == sid and str(record.get('save_guid')) == guid
          and record.get('native_message_type') == prefix+'SimData'
          and record.get('native_serializer_called') is True and record.get('save_file_written') is False,
          'The serializer did not return the exact reviewed owner.')
    encoded = record['native_base64']
    _need(type(encoded) is str and 0 < len(encoded) <= 24*1024*1024, 'Unbounded native observation.')
    raw = base64.b64decode(encoded, validate=True)
    _need(len(raw) == record['native_bytes'] and hashlib.sha256(raw).hexdigest() == record['native_sha256'],
          'SimData bytes no longer match the returned hash.')
    obj = record['data']
    for cls, name, number in _FIELDS:
        _need(obj['message_type'] == prefix+cls, 'Native trait descriptor changed.')
        rows = [r for r in obj['fields'] if r.get('name') == name or r.get('number') == number]
        _need(len(rows) == 1 and rows[0]['name'] == name and rows[0]['number'] == number
              and rows[0].get('present') is True, 'Incomplete or ambiguous native trait descriptor.')
        obj = rows[0]['value']
    actual = _tracker(raw, sid, household_id)
    _need(_ids(obj) == actual, 'The typed trait list differs from its serialized record.')
    return actual


def verify(changes, expected_lanes, saved, live, sid, household_id, guid):
    """Require identical unique trait membership across every wrapper and both native trackers."""
    _need(isinstance(changes, dict) and set(changes) == set(expected_lanes) and changes,
          'Each owner needs an independent, matched trait observation.')
    prior = _tracker(saved, sid, household_id)
    current = _live(live, sid, household_id, guid)
    _need(sorted(prior) == sorted(current), 'Live trait membership differs from the saved Sim.')
    orders = {}
    for row in changes.values():
        _need(set(row) == {'base_trait_ids'} and set(row['base_trait_ids']) == {'before','after'},
              'A change other than trait ordering requires review.')
        for phase, data in row['base_trait_ids'].items():
            _need(set(data) == {'query','values'} and data['query'] == 'returned-value',
                  'Incomplete trait ID observation.')
            ids = _ids(data['values'])
            _need(sorted(ids) == sorted(current) and orders.setdefault(phase, ids) == ids,
                  'The trait lists differ across forms or from the serialized Sim.')
    _need(orders['before'] != orders['after'], 'No trait enumeration change was observed.')
    return dict(state='membership-equal-order-changed', trait_count=len(current),
                changed_order_lanes=sorted(changes, key=int), tracker_order_equal=prior == current,
                native_trait_membership_equal=True, original_sequence_retained=True,
                original_sim_sha256=hashlib.sha256(saved).hexdigest(),
                native_sim_sha256=live['native_sha256'], native_write_authority=False)


def assess(ctx, session, target, sid, changes, expected_lanes):
    if changes == {}:
        return dict(state='unchanged')
    try:
        from save_household import read_with_sim
        from ..utils.sims4_backend import plain, checksum
        slot = plain(Path(ctx.profile)/'saves'/('Slot_%08x.save' % target['slot_id']))
        meta, raw = read_with_sim(slot, target['expected_save_sha256'], target['household_id'], sid)
        live = session.request('test_all_data', sid, test=True)
        _need(meta['save_guid'] == target['save_guid'] and meta['selected_household_is_active'] is True
              and checksum(slot) == target['expected_save_sha256'], 'Original slot changed during comparison.')
        return verify(changes, expected_lanes, raw, live, sid, target['household_id'], target['save_guid'])
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, AttributeError, OverflowError, ImportError) as exc:
        return dict(state='unresolved', reason=str(exc)[:280], native_write_authority=False)
