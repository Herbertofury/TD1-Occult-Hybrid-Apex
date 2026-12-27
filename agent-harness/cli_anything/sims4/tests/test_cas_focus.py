"""Offline measured paired-household tests. No service connection or game input."""
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageStat
import pytest

from cli_anything.sims4.core import cas_focus as focus, cas_room as room


def evidence(path):
    root = Path(__file__).resolve().parents[4]/'.local/evidence'
    if not (root/path).is_file():
        pytest.skip('Private native household frames unavailable')
    return root/path


def read(path):
    return json.loads(evidence(path).read_bytes())


def photo(frame):
    file = evidence('game-frames/' + frame['frame'] + '.bmp')
    assert hashlib.sha256(file.read_bytes()).hexdigest() == frame['image_sha256']
    with Image.open(file) as img:
        return img.convert('RGB')


def test_hybrid_header_mismatch_then_focused():
    entry = read('qa32-selected-cancel-01-bind.json')['result']
    origin = read('cas-room/' + entry['origin_id'] + '.json')
    peer = read('qa32-selected-cancel-01-peer.json')['result']
    initial = read('qa32-selected-cancel-01-inspect01.json')['result']
    assert not initial['cas_room_visible_verified'] and initial['actions'] == {}
    assert focus._header(initial['frame']) == focus._name(peer['sim']['name']) != focus._name(origin['sim_name'])
    assert focus._portraits(photo(initial['frame'])) == 0
    act = read('qa32-selected-cancel-01-focus01.json')['result']
    assert act['input_submitted'] and act['ok'] and act['ui_transition_verified'] and not act['save_requested']
    assert act['target'] == entry['target'] and not act['native_cas_owner_verified']
    last = read('cas-room/observe-' + act['after_revision'] + '.json')
    assert last['origin_id'] == entry['origin_id'] and last['analysis']['name_verified']
    assert focus._header(last['observation']) == focus._name(origin['sim_name'])
    assert focus._portraits(photo(last['observation'])) == 1


def test_ambiguous_header_rejected():
    row = dict(text='A Sim',rect=[38,0,165,30])
    for labels in ([], [row,row], [dict(row,text=' ')], [dict(row,rect=[1,255,160,272])]):
        with pytest.raises(ValueError):
            focus._header(dict(lines=labels,width=2560,height=1385))


@pytest.mark.parametrize('problem', ['unoccupied', 'no-add-icon', 'two-active', 'rescaled', 'occluded'])
def test_ambiguous_strip_rejected(problem):
    image = photo(read('qa32-selected-cancel-01-inspect01.json')['result']['frame'])
    if problem == 'unoccupied':
        image.paste('black', (56, 1325, 106, 1385))
    elif problem == 'no-add-icon':
        image.paste('black', (108, 1325, 170, 1385))
    elif problem == 'two-active':
        image.paste(image.crop((6, 1325, 56, 1385)), (56, 1325))
    elif problem == 'rescaled':
        image=image.resize((1920,1080))
    else:
        image.paste('black', (0,1325,2560,1385))
    with pytest.raises(ValueError):
        focus._portraits(image)


def test_adjusted_torso_inside_stable_garment():
    before = read('qa32-selected-cancel-01-tops02-before.json')['result']
    proof = read('qa32-selected-cancel-01-tops02.json')['result']
    assert proof['input_submitted'] is False
    first = photo(before['frame'])
    current = room._upper_body(before['person'], first)
    ref = read('qa32-tops-move-observation.json')
    with photo(ref) as after:
        a,b,c,d = room._person(after)['torso_bounds']
        assert not a+16 < before['actions']['open-tops']['x'] < c-16
        x,y = current['x'],current['y']
        assert a+16 < x < c-16 and b+32 < y < d-32
        area = (x-24,y-17,x+25,y+18)
        assert max(ImageStat.Stat(ImageChops.difference(first.crop(area),after.crop(area))).mean) <= 8


@pytest.fixture
def recorded_reconnection():
    from types import SimpleNamespace
    from cli_anything.sims4.core.cas_selected_hybrid import _cancel_client_continuity
    proof = 'qa32-selected-cancel-01-verified-cancel.json'
    result = read(proof)['result']
    source = read('qa32-selected-cancel-01-bind.json')['result']
    origin = read('cas-room/' + source['origin_id'] + '.json')
    entry = origin['selected_hybrid']
    uid = entry['reference']['selected_before_id']
    scope = read('cas-selected-hybrid/' + uid + '.json')['scope']
    visit = read('qa32-after-selected-guard.json')['result']['companion_visit']
    live = result['live']
    current = {k: live[k] for k in scope}
    ctx = SimpleNamespace(scratch=evidence(proof).parent)
    args = [ctx,entry,visit,scope,current,'cancel',origin,live]
    return _cancel_client_continuity, args, result


def test_reconnection_proves_both_original_discard_inputs(recorded_reconnection):
    check,args,proof = recorded_reconnection
    assert proof['input_replayed'] is False and proof['save_requested'] is False
    assert args[3]['client_id'] != args[4]['client_id']
    assert check(*args) == proof['client_continuity']
    assert proof['complete_cancel_preservation_verified'] and proof['ordinary_peer_appearance_equal']


@pytest.mark.parametrize('tamper', ['time', 'origin', 'visit', 'action', 'kind', 'source', 'native', 'discard',
                                    'owner', 'unpaused', 'slot', 'write', 'bank', 'inferred', 'generation'])
def test_refuse_unverified_client_replacement(recorded_reconnection, tamper):
    check,args,_ = recorded_reconnection
    _,entry,visit,scope,current,_,origin,live = args
    decision = visit['editor_decision']
    if tamper == 'time':
        current['sim_now_ticks'] = live['sim_now_ticks'] = str(int(scope['sim_now_ticks'])+1)
    elif tamper == 'origin':
        args[6] = None
    elif tamper == 'visit':
        decision['visit_id'] = 'f'*32
    elif tamper == 'action':
        args[5] = 'accept'
    elif tamper == 'kind':
        decision['kind'] = 'accept-peer'
    elif tamper == 'source':
        decision['source'] = 'unknown'
    elif tamper == 'native':
        decision['cancel_request_id'] = 'f'*32
    elif tamper == 'discard':
        decision['discard_request_id'] = 'f'*32
    elif tamper == 'owner':
        live['sim']['id'] = '42'
    elif tamper == 'unpaused':
        live['clock_speed'] = 1
    elif tamper == 'slot':
        current['save_slot'] = scope['save_slot']
    elif tamper == 'write':
        visit['save_file_written'] = True
    elif tamper == 'bank':
        visit['bank_written'] = True
    elif tamper == 'inferred':
        visit['acceptance_inferred'] = True
    elif tamper == 'generation':
        origin['generation'] = '0'*64
    with pytest.raises(ValueError):
        check(*args)
