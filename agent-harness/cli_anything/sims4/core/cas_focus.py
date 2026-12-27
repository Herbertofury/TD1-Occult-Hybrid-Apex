"""Select the bound Sim when the full editor opens on the other household member."""
import time
from PIL import Image, ImageStat

from ..utils.sims4_backend import checksum
from . import cas_room as room, cas_selected_hybrid, menus, occult_owners, screen
from .live import _Session


def _need(condition, detail):
    if not condition:
        raise ValueError(detail)


def _name(value):
    return " ".join(value.split()).casefold()


def _header(observation):
    labels = [_name(r['text']) for r in observation['lines']
              if r['rect'][3] < observation['height'] * .05 and r['rect'][2] < observation['width'] * .2]
    _need(len(labels) == 1 and labels[0], 'Require one exact CAS name at the visible header.')
    return labels[0]


def _portraits(image):
    """Measure the qualified unscaled household strip, excluding delete and Add Sim."""
    _need(image.size == (2560, 1385), 'The measured portrait layout changed.')
    strip = image.crop((0, 1325, 180, 1385)).convert('RGB')
    def bright(x, y):
        return min(strip.getpixel((x, y))) > 215
    # Separate Add Sim icon with both arms of the nearby plus.
    _need(sum(bright(x, y) for x in range(140, 148) for y in range(32, 53)) >= 80
          and sum(bright(x, y) for x in range(134, 154) for y in range(39, 46)) >= 65
          and sum(bright(x, y) for x in range(121, 130) for y in range(22, 43)) >= 70,
          'The exact two-member Add Sim boundary is absent.')
    green = []
    for i, x in enumerate((31, 81)):
        portrait = strip.crop((x - 13, 22, x + 13, 56))
        _need(max(ImageStat.Stat(portrait).stddev) > 10, 'A household portrait is empty or occluded.')
        def selected(rgb):
            r, g, b = rgb
            return g - r > 54 and g - b > 55 and g >= 125
        # Long hair can cover both upper margins. The two bottom corners
        # expose the native backing, including when a tooltip is visible.
        patches = [[strip.getpixel((x + edge + dx, y))
                    for dx in range(-2, 3) for y in range(48, 60)] for edge in (-19, 19)]
        edges = [sum(selected(p) for p in patch) for patch in patches]
        white = [sum(min(p) > 220 for p in patch) for patch in patches]
        if min(edges) >= 16 and max(white) < 8:
            green.append(i)
        elif min(white) < 16 or max(edges) >= 8:
            raise ValueError('Ambiguous active household portrait.')
    _need(len(green) == 1, 'Exactly one household portrait must have an active backing.')
    return green[0]


def _other(ctx, session, origin):
    bound = origin.get('selected_hybrid')
    _need(bound and bound['target'] == origin['target'], 'Requires an existing selected-hybrid household entry.')
    verified, row, _, _ = cas_selected_hybrid._bound_entry(
        ctx, session, bound['reference'], bound['entry_id'], origin['target'])
    _need(verified == bound, 'Household visit or accepted entry changed.')
    ref = row['peer_before']
    observed = occult_owners._capture(ctx, ident=ref['capture_id'], digest=ref['capture_sha256'])
    human = observed['raw_before']['sim']
    _need(human['id'] == row['peer_id'] == observed['target']['sim_id'] and
          _name(human['name']) and _name(human['name']) != _name(origin['sim_name']),
          'The two native household owners are ambiguous.')
    return _name(human['name'])


def _measure(ctx, origin, observation, peer):
    view = room._analyze(ctx, observation, origin)
    _need(view['surface'] == 'cas-name-unverified' and _header(observation) == peer,
          'CAS did not open on the verified other household member.')
    with Image.open(screen._frame(ctx, observation)) as image:
        active = _portraits(image)
    return {'kind': 'click', 'button': 'left', 'x': (81, 31)[active], 'y': 1362}


def _focus(ctx, ident, digest):
    session = _Session(ctx)
    root = room._root(ctx)
    origin = room._origin(ctx, ident, digest, session)
    def check_pending():
        for name in ('return-', 'unresolved-control-'):
            _need(not (root / (name + ident + '.json')).exists(), 'CAS already has a pending decision or control.')
    check_pending()
    first = room._inspect(ctx, ident, digest)
    target = origin['target']
    if first.get('name_verified') and first['cas_room_visible_verified']:
        return dict(ok=True, origin_id=ident, target=target, already_selected=True, input_submitted=False,
                    ui_transition_verified=False, revision=first['revision'], save_requested=False,
                    outcome='bound-name-visible')
    peer = _other(ctx, session, origin)
    gesture = _measure(ctx, origin, first['frame'], peer)
    path = root / ('focus-' + ident + '.json')
    _need(not path.exists(), 'A selection was already attempted for this visit. Inspect the bound room.')
    proof = dict(ok=False, origin_id=ident, origin_sha256=digest, target=target,
                 revision=first['revision'], input_submitted=None, ui_transition_verified=False,
                 outcome='dispatch-intent', save_requested=False, native_cas_owner_verified=False)
    menus._write(path, proof, exclusive=True)

    def confirm(before, fresh, actual):
        check_pending()
        current = room._origin(ctx, ident, digest, session)
        room._indexed(ctx, target)
        _need(before['image_sha256'] == first['frame']['image_sha256']
              and gesture == actual == _measure(ctx, current, fresh, peer),
              'The bound CAS household or its portraits changed before selection.')

    result = screen._act(ctx, first['revision'], gesture, '', preflight=confirm)
    proof.update(native_input=result, input_submitted=result.get('input_submitted'),
                 outcome='portrait-readback-required')
    menus._write(path, proof)
    native = result.get('native', {})
    if (result.get('input_submitted') is True and
            menus._native_input(native, {'width': 2560, 'height': 1385}, target['pid']) and
            native.get('request_id') == result.get('native_request_id') and native.get('request_state') == 'completed'):
        for wait in (0, .35, .75):
            if wait:
                time.sleep(wait)
            after = room._inspect(ctx, ident, digest)
            proof['after_revision'] = after['revision']
            proof['observed_surface'] = after['surface']
            if (after.get('name_verified') and after['cas_room_visible_verified']
                    and _header(after['frame']) == _name(origin['sim_name'])):
                with Image.open(screen._frame(ctx, after['frame'])) as image:
                    if (31, 81)[_portraits(image)] == gesture['x']:
                        proof.update(ok=True, ui_transition_verified=True, outcome='bound-portrait-selected')
                        break
    menus._write(path, proof)
    return dict(proof, proof_sha256=checksum(path))


def register(api, ctx):
    @api.operation('cas_room_focus', scope='live')
    def focus(origin_id: str, origin_sha256: str) -> dict:
        """Select the exact bound hybrid portrait if the two-Sim editor opened on its peer. Never edit or exit."""
        return _focus(ctx, origin_id, origin_sha256)
