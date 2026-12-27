"""Read-only observations of successfully loaded native hybrid owners.

This module is intentionally an observer. It never edits a tracker, SimInfo,
appearance, trait, flag, or native save record. The hook is installed explicitly
on the canonical game thread after the exact native tracker class is available.
"""
import hashlib
import json
import os
import threading
import weakref
from collections import namedtuple


_Receipt = namedtuple('CompanionLoadReceipt', (
    'schema', 'runtime_token', 'load_sequence', 'save_guid', 'household_id',
    'sim_id', 'tracker_object_id', 'map_object_id', 'active_object_id',
    'owner_rows', 'membership_flags', 'native_context_json', 'appearance_json',
    'appearance_sha256'))
_STATE_NAME = '_APEX_COMPANION_LOAD_OBSERVER'
_VISIT_NAME = '_APEX_COMPANION_VISIT'
_ScratchScope = namedtuple('ScratchScope', (
    'visit_id', 'pid', 'save_guid', 'household_id', 'zone_id', 'slot_id', 'sim_id'))
_ScratchArm = namedtuple('ScratchArm', ('scope', 'visit', 'members', 'member', 'stage'))
_ScratchEvent = namedtuple('ScratchEvent', (
    'scope', 'members_id', 'member_id', 'sim_ref', 'tracker', 'forms', 'owners', 'receipt'))
_LOAD_METHOD_NAMES = ('load', 'load_data', 'load_from_proto')
_SIMINFO_LOADER_130 = '7b6bd3e4c60bde2ac0341c60eb553a637bd28a62ec90077d1981fef80d838d73'


def _reason(name):
    return {'ok': False, 'reason': name}


def _thread_ok(backend):
    ident = getattr(backend, '_APEX_GAME_THREAD_IDENT', None)
    return type(ident) is int and ident == threading.current_thread().ident


def _uint(value):
    if isinstance(value, int) and not isinstance(value, bool) and 0 < int(value) < (1 << 64):
        return str(int(value))
    if isinstance(value, str) and value.isascii() and value.isdecimal() and str(int(value)) == value:
        number = int(value)
        if 0 < number < (1 << 64):
            return value
    raise ValueError('Native identity is not a canonical positive uint64.')


def _save_guid(backend):
    services = getattr(backend, 'services', None)
    getter = getattr(services, 'get_persistence_service', None)
    persistence = getter() if callable(getter) else None
    read = getattr(persistence, 'get_save_slot_proto_guid', None)
    if not callable(read):
        raise ValueError('The active save slot identity is unavailable.')
    return _uint(read())


def _eligible(backend, tracker, sim):
    forms = getattr(tracker, '_sim_info_map', None)
    if not isinstance(forms, dict) or len(forms) < 3 or len(forms) > 64:
        raise ValueError('Native tracker does not contain a bounded hybrid owner map.')
    if getattr(sim, 'occult_tracker', None) is not tracker or getattr(tracker, 'sim_info', None) is not sim:
        raise ValueError('Native tracker and active Sim identity differ.')
    try:
        household_id = _uint(sim.household_id)
    except (AttributeError, TypeError, ValueError):
        household_id = ''
    kinds = []
    for kind, owner in forms.items():
        if (not isinstance(kind, int) or isinstance(kind, bool) or int(kind) <= 0 or
                int(kind) & (int(kind) - 1) or owner is None):
            raise ValueError('Native form map contains an unsupported owner shape.')
        kinds.append(int(kind))
    # A stored multi-form map is not enough by itself: verify at least two
    # native occult memberships through the exact tracker query.
    has = getattr(tracker, 'has_occult_type', None)
    if not callable(has):
        raise ValueError('Native membership query is unavailable.')
    all_occults = getattr(backend, '_all_occults', None)
    if not callable(all_occults):
        raise ValueError('Native occult enumeration is unavailable.')
    present = []
    for occult in all_occults():
        try:
            kind = int(occult)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('Native occult enumeration has an unsupported value.')
        answer = has(occult)
        if answer is True:
            present.append(kind)
        elif answer is not False:
            raise ValueError('Native membership query returned an unsupported value.')
    if len([kind for kind in set(present) if kind != 1]) < 2:
        raise ValueError('Native tracker is not a verified multi-occult hybrid.')
    if len(set(kinds)) != len(kinds) or len(kinds) != len(forms):
        raise ValueError('Native form map owner keys are ambiguous.')
    return forms, household_id, tuple(sorted(present)), tuple(sorted(kinds))


def _capture(backend, tracker, sim, state, sequence, save_guid):
    forms, household_id, memberships, kinds = _eligible(backend, tracker, sim)
    from . import native_occult_context
    native_context = native_occult_context.capture(backend, sim)
    if native_context is None:
        raise ValueError('Native stored owner bases are unavailable.')
    native_context_json = json.dumps(native_context, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True, allow_nan=False)
    from . import form_appearance
    owners = [(int(kind), owner) for kind, owner in sorted(forms.items(), key=lambda row: int(row[0]))]
    owners.append(('active', sim))
    snapshots = []
    owner_rows = []
    for kind, owner in owners:
        fields = form_appearance.packed(backend, owner)
        fingerprint = form_appearance.fingerprint(fields)
        canonical = json.dumps(fields, sort_keys=True, separators=(',', ':'),
                               ensure_ascii=True, allow_nan=False)
        snapshots.append((kind, canonical, fingerprint['appearance_sha256']))
        owner_rows.append((kind, id(owner)))
    appearance_json = json.dumps(snapshots, sort_keys=True, separators=(',', ':'),
                                 ensure_ascii=True, allow_nan=False)
    digest = hashlib.sha256(appearance_json.encode('ascii')).hexdigest()
    if _save_guid(backend) != save_guid:
        raise ValueError('Save slot changed during native owner capture.')
    receipt = _Receipt(1, state['runtime_token'], sequence, save_guid,
                       household_id, _uint(sim.id), id(tracker), id(forms), id(sim),
                       tuple(owner_rows), memberships, native_context_json,
                       appearance_json, digest)
    return receipt


def _visit_arm(backend, sim_id):
    visit = getattr(backend, _VISIT_NAME, None)
    if type(visit) is not dict or visit.get('stage') not in ('entered', 'submitting'):
        raise ValueError('No armed CAS companion visit.')
    visit_id, pid, slot = visit.get('visit_id'), visit.get('pid'), visit.get('slot_id')
    if (type(visit_id) is not str or len(visit_id) != 32 or
            any(character not in '0123456789abcdef' for character in visit_id) or
            type(pid) is not int or pid != os.getpid() or
            type(slot) is not int or not 0 <= slot < 0xffffffff):
        raise ValueError('Invalid CAS companion visit identity.')
    identities = tuple(visit.get(name) for name in ('save_guid', 'household_id', 'zone_id'))
    if any(type(value) is not str or _uint(value) != value for value in identities):
        raise ValueError('Invalid CAS companion visit native scope.')
    members = visit.get('members')
    if type(members) is not dict or not 1 <= len(members) <= 8 or sim_id not in members:
        raise ValueError('Native load Sim is outside the armed CAS companion visit.')
    scope = _ScratchScope(visit_id, pid, *identities, slot, sim_id)
    return _ScratchArm(scope, visit, members, members[sim_id], visit['stage'])


def _scratch_context(backend, scope, before=False, live=False):
    service = backend.services.get_persistence_service()
    slot = service.get_save_slot_proto_buff().slot_id
    if (type(slot) is not int or slot not in ((0, scope.slot_id) if before else (0,)) or
            _uint(service.get_save_slot_proto_guid()) != scope.save_guid or
            _uint(backend.services.current_zone().id) != scope.zone_id):
        raise ValueError('Native slot, save or zone differs from the armed CAS companion visit.')
    if live and _uint(backend.services.active_household().id) != scope.household_id:
        raise ValueError('Native active household differs from the armed CAS companion visit.')


def _same_arm(before, after):
    return (before.scope == after.scope and before.visit is after.visit and
            before.members is after.members and before.member is after.member and
            before.stage == after.stage)


def _scratch_owners(forms, sim):
    owners = sorted(forms.items(), key=lambda row: int(row[0]))
    owners.append(('active', sim))
    return tuple((kind, owner, getattr(owner, '_base', None)) for kind, owner in owners)


def _same_owners(current, expected):
    return (len(current) == len(expected) and
            all(kind == saved_kind and owner is saved and base is saved_base
                for (kind, owner, base), (saved_kind, saved, saved_base) in zip(current, expected)))


def _capture_scratch(backend, tracker, sim, proto, state, armed):
    if armed is None:
        return
    after = _visit_arm(backend, _uint(sim.id))
    if (not _same_arm(armed, after) or _uint(proto.sim_id) != armed.scope.sim_id or
            _uint(proto.household_id) != armed.scope.household_id or
            _uint(sim.household_id) != armed.scope.household_id):
        return
    scope = armed.scope
    _scratch_context(backend, scope)
    visit_key = (scope.visit_id, id(armed.visit))
    if state.get('scratch_visit') != visit_key:
        state['scratch_visit'] = visit_key
        state['scratch_events'] = {}
    events = state['scratch_events']
    if scope.sim_id in events:
        events[scope.sim_id] = 'duplicate_scratch_native_load'
        return
    events[scope.sim_id] = 'scratch_native_load_capture_unverifiable'
    forms = tracker._sim_info_map
    owners = _scratch_owners(forms, sim)
    state['scratch_sequence'] = state.get('scratch_sequence', 0) + 1
    receipt = _capture(backend, tracker, sim, state, state['scratch_sequence'], scope.save_guid)
    _scratch_context(backend, scope)
    if (events.get(scope.sim_id) != 'scratch_native_load_capture_unverifiable' or
            state.get('scratch_visit') != visit_key or
            not _same_arm(armed, _visit_arm(backend, scope.sim_id)) or
            _uint(proto.sim_id) != scope.sim_id or _uint(proto.household_id) != scope.household_id or
            _uint(sim.id) != scope.sim_id or _uint(sim.household_id) != scope.household_id or
            getattr(sim, 'occult_tracker', None) is not tracker or
            getattr(tracker, 'sim_info', None) is not sim or tracker._sim_info_map is not forms or
            not _same_owners(_scratch_owners(forms, sim), owners)):
        return
    # Hold exact owner identities for the latest bounded visit. Native owners
    # and their map do not necessarily support weak references.
    events[scope.sim_id] = _ScratchEvent(scope, id(armed.members), id(armed.member),
        weakref.ref(sim), tracker, forms, owners, receipt)


def install_complete_load(backend, sim_type=None):
    """Witness the successful SimInfo load, after the native trait pass.

    On PC 1.130.87 OccultTracker.load runs before TraitTracker.load.
    The latter initializes membership and the companion can wrap the former.
    Use the outer native call once and leave both trackers untouched.
    """
    if not _thread_ok(backend):
        return _reason('not_canonical_game_thread')
    if sim_type is None:
        from sims.sim_info import SimInfo
        sim_type=SimInfo
    if not isinstance(sim_type,type):
        return _reason('native_sim_info_unavailable')
    name='_load_sim_info'
    original=sim_type.__dict__.get(name)
    prior=getattr(backend,_STATE_NAME,None)
    if prior is not None:
        if (prior.get('installed') and prior.get('tracker_type') is sim_type and
                prior.get('method_name')==name and prior.get('wrapper') is original):
            return dict(ok=True,already_installed=True,installed=True,method=name)
        return _reason('native_load_registration_changed')
    code=getattr(original,'__code__',None)
    if (code is None or code.co_argcount!=4 or code.co_kwonlyargcount!=0 or
            code.co_varnames[:4]!=('self','sim_proto','skip_load','is_clone') or
            hashlib.sha256(code.co_code).hexdigest()!=_SIMINFO_LOADER_130):
        return _reason('unqualified_sim_info_loader')
    state=dict(tracker_type=sim_type,method_name=name,original=original,
               installed=False,runtime_token='%x-%x'%(id(backend),threading.current_thread().ident),
               sequence=0,seen=set(),receipts={},rejected={},held_slots={})

    def completed(self,*args,**kwargs):
        proto=args[0] if args else kwargs.get('sim_proto')
        clone=args[2] if len(args)>2 else kwargs.get('is_clone',False)
        armed=None
        if clone is False and proto is not None and _thread_ok(backend) and getattr(backend,_VISIT_NAME,None) is not None:
            try:
                before = _visit_arm(backend, _uint(proto.sim_id))
                if _uint(proto.household_id) == before.scope.household_id:
                    _scratch_context(backend, before.scope, before=True)
                    armed = before
            except Exception:
                pass
        result=original(self,*args,**kwargs)
        try:
            if armed is not None and _thread_ok(backend):
                try:
                    if backend.services.get_persistence_service().get_save_slot_proto_buff().slot_id == 0:
                        _capture_scratch(backend,getattr(self,'occult_tracker',None),self,proto,state,armed)
                        return result
                except Exception:
                    pass
            # No disk I/O, serialization or profile walks for ordinary Sims.
            tracker=getattr(self,'occult_tracker',None)
            forms=getattr(tracker,'_sim_info_map',None)
            if not isinstance(forms,dict) or len(forms)<3:return result
            if not _thread_ok(backend):return result
            if clone is not False or proto is None or _uint(proto.sim_id)!=_uint(self.id):
                state['last_skip']='not_a_loaded_identity'
                return result
            service=backend.services.get_persistence_service()
            slot=int(service.get_save_slot_proto_buff().slot_id)
            if not 0<slot<0xffffffff:
                state['last_skip']='scratch_or_unbound_load'
                return result
            guid=_save_guid(backend)
            key=(guid,str(self.id))
            if key in state['seen']:
                state['last_skip']='same_runtime_load_already_observed'
                return result
            if len(state['seen'])>=256:
                state['last_skip']='native_witness_limit'
                return result
            state['sequence']+=1
            state['seen'].add(key)
            receipt=_capture(backend,tracker,self,state,state['sequence'],guid)
            if (int(service.get_save_slot_proto_buff().slot_id)!=slot or
                    receipt.household_id and _uint(proto.household_id)!=receipt.household_id):
                raise ValueError('The sealed household or slot changed while loading.')
            # A native tracker need not support weak references. Keep only
            # the Sim weakly and dereference its current tracker by identity.
            sim_ref=weakref.ref(self)
            def tracker_ref():
                actual=getattr(sim_ref(),'occult_tracker',None)
                return actual if id(actual)==receipt.tracker_object_id else None
            state['receipts'][id(self)]=(sim_ref,tracker_ref,receipt)
            state['held_slots'][id(self)]=slot
        except Exception as exc:
            reason=type(exc).__name__+': '+str(exc)[:180]
            state['last_error']=reason
            if len(state['rejected'])<64:state['rejected'][id(self)]=reason
        return result

    completed._apex_companion_load_observer=True
    completed._apex_original=original
    state.update(installed=True,wrapper=completed)
    setattr(sim_type,name,completed)
    setattr(backend,_STATE_NAME,state)
    return dict(ok=True,installed=True,already_installed=False,method=name)


def install(backend, tracker_type=None):
    """Install one exact `OccultTracker.load(self, data)` observer.

    Pass the native class explicitly when it is not exposed as
    ``backend.OccultTracker``. Installation must happen on the game thread.
    Unsupported class/method shapes fail closed; no aliases are searched.
    """
    if not _thread_ok(backend):
        return _reason('not_canonical_game_thread')
    cls = tracker_type if tracker_type is not None else getattr(backend, 'OccultTracker', None)
    if not isinstance(cls, type):
        return _reason('native_tracker_type_unavailable')
    method = cls.__dict__.get('load')
    if not callable(method):
        return _reason('exact_native_load_method_unavailable')
    aliases = tuple(name for name in _LOAD_METHOD_NAMES if callable(cls.__dict__.get(name)))
    if aliases != ('load',):
        return _reason('native_load_method_aliases_ambiguous')
    previous = getattr(backend, _STATE_NAME, None)
    if previous is not None:
        if previous.get('tracker_type') is cls and previous.get('installed') is True:
            return {'ok': True, 'installed': True, 'already_installed': True,
                    'method': 'load', 'runtime_token': previous['runtime_token']}
        return _reason('observer_already_bound_to_another_tracker_type')
    if getattr(method, '_apex_companion_load_observer', False):
        return _reason('native_load_has_an_unowned_wrapper')
    # The unique class attribute is authoritative even when an installed
    # companion wrapper replaced the Python function name. No aliases are
    # searched or inferred.
    state = {'tracker_type': cls, 'original': method, 'installed': False,
             'runtime_token': '%x-%x' % (id(backend), threading.current_thread().ident),
             'sequence': 0, 'receipts': {}, 'seen': set()}

    def observed_load(tracker, *args, **kwargs):
        result = method(tracker, *args, **kwargs)
        # The original native call has completed successfully. Observation
        # errors are recorded and never replace native return values/errors.
        try:
            sim = getattr(tracker, 'sim_info', None)
            forms=getattr(tracker,'_sim_info_map',None)
            if sim is None or not isinstance(forms,dict) or len(forms)<3:
                return result
            if not _thread_ok(backend):
                state['last_error'] = 'not_canonical_game_thread'
                return result
            save_guid = _save_guid(backend)
            key = (save_guid, str(getattr(sim, 'id', '')))
            if key in state['seen']:
                state['last_skip'] = 'same_runtime_load_already_observed'
                return result
            state['sequence'] += 1
            receipt = _capture(backend, tracker, sim, state, state['sequence'], save_guid)
            state['seen'].add(key)
            state['receipts'][id(sim)] = (weakref.ref(sim), weakref.ref(tracker), receipt)
            state['last_error'] = None
        except Exception as error:
            state['last_error'] = type(error).__name__+': '+str(error)[:192]
        return result

    observed_load._apex_companion_load_observer = True
    observed_load._apex_original = method
    cls.load = observed_load
    state['wrapper'] = observed_load
    state['installed'] = True
    setattr(backend, _STATE_NAME, state)
    return {'ok': True, 'installed': True, 'already_installed': False,
            'method': 'load', 'runtime_token': state['runtime_token']}


def observation(backend, sim):
    """Return an immutable successful-load receipt or a precise refusal."""
    if not _thread_ok(backend):
        return _reason('not_canonical_game_thread')
    state = getattr(backend, _STATE_NAME, None)
    if not isinstance(state, dict) or state.get('installed') is not True:
        return _reason('observer_not_installed')
    if state['tracker_type'].__dict__.get(state.get('method_name','load')) is not state.get('wrapper'):
        return _reason('native_load_registration_changed')
    row = state['receipts'].get(id(sim))
    if row is None or row[0]() is not sim:
        return _reason(state.get('rejected',{}).get(id(sim),'no_successful_hybrid_load_observation'))
    tracker = row[1]()
    receipt = row[2]
    if tracker is None:
        return _reason('native_tracker_observation_expired')
    try:
        slot=state.get('held_slots',{}).get(id(sim))
        if slot is not None and int(backend.services.get_persistence_service().get_save_slot_proto_buff().slot_id)!=slot:
            return _reason('save_slot_changed_since_native_load')
        manager_read = getattr(backend, '_get_sim_info_by_id', None)
        manager_sim = manager_read(str(sim.id)) if callable(manager_read) else None
        if (manager_sim is not None and manager_sim is not sim) or (
                _save_guid(backend) != receipt.save_guid or
                _uint(sim.id) != receipt.sim_id or
                getattr(sim, 'occult_tracker', None) is not tracker or
                getattr(tracker, 'sim_info', None) is not sim or
                id(getattr(tracker, '_sim_info_map', None)) != receipt.map_object_id or
                id(sim) != receipt.active_object_id or
                _eligible(backend, tracker, sim)[2:] !=
                    (receipt.membership_flags,
                     tuple(kind for kind, _owner in receipt.owner_rows if kind != 'active')) or
                (receipt.household_id and _eligible(backend, tracker, sim)[1] != receipt.household_id)):
            return _reason('load_observation_stale_after_native_context_change')
        if not _appearance_matches(backend, tracker, sim, receipt):
            return _reason('load_observation_stale_after_appearance_change')
        from . import native_occult_context
        native_context = native_occult_context.capture(backend, sim)
        current_context = json.dumps(native_context, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True, allow_nan=False)
        if current_context != receipt.native_context_json:
            return _reason('load_observation_stale_after_native_owner_context_change')
    except Exception:
        return _reason('load_observation_context_unverifiable')
    return {'ok': True, 'reason': 'verified_native_load_observation', 'receipt': receipt}


def _scratch_owner_matches(backend, sim, event, arm):
    return (event.scope == arm.scope and event.members_id == id(arm.members) and
            event.member_id == id(arm.member) and event.sim_ref() is sim and
            _uint(sim.id) == event.scope.sim_id and _uint(sim.household_id) == event.scope.household_id and
            backend._get_sim_info_by_id(event.scope.sim_id) is sim and
            getattr(sim, 'occult_tracker', None) is event.tracker and
            getattr(event.tracker, 'sim_info', None) is sim and
            getattr(event.tracker, '_sim_info_map', None) is event.forms and
            _same_owners(_scratch_owners(event.forms, sim), event.owners))


def scratch(backend, sim, visit_id):
    """Read a slot-zero receipt tied to one already-armed native CAS visit."""
    if not _thread_ok(backend):
        return _reason('not_canonical_game_thread')
    state = getattr(backend, _STATE_NAME, None)
    if not isinstance(state, dict) or state.get('installed') is not True:
        return _reason('observer_not_installed')
    method = state.get('method_name')
    if method != '_load_sim_info':
        return _reason('scratch_requires_complete_native_load_observer')
    if state['tracker_type'].__dict__.get(method) is not state.get('wrapper'):
        return _reason('native_load_registration_changed')
    try:
        sid = _uint(sim.id)
        armed = _visit_arm(backend, sid)
    except Exception:
        return _reason('scratch_visit_unbound')
    if (type(visit_id) is not str or visit_id != armed.scope.visit_id or
            state.get('scratch_visit') != (visit_id, id(armed.visit))):
        return _reason('scratch_visit_unbound')
    event = state['scratch_events'].get(sid)
    if not isinstance(event, _ScratchEvent):
        return _reason(event or 'no_successful_scratch_native_load')
    receipt = event.receipt
    try:
        _scratch_context(backend, event.scope, live=True)
        if not _scratch_owner_matches(backend, sim, event, armed):
            return _reason('scratch_observation_stale_after_native_context_change')
        if _eligible(backend, event.tracker, sim)[2] != receipt.membership_flags:
            return _reason('scratch_observation_stale_after_native_context_change')
        if not _appearance_matches(backend, event.tracker, sim, receipt):
            return _reason('scratch_observation_stale_after_appearance_change')
        from . import native_occult_context
        current = json.dumps(native_occult_context.capture(backend, sim), sort_keys=True,
                             separators=(',', ':'), ensure_ascii=True, allow_nan=False)
        if current != receipt.native_context_json:
            return _reason('scratch_observation_stale_after_native_owner_context_change')
        _scratch_context(backend, event.scope, live=True)
        if (not _same_arm(armed, _visit_arm(backend, sid)) or
                not _scratch_owner_matches(backend, sim, event, armed)):
            return _reason('scratch_observation_stale_after_native_context_change')
    except Exception:
        return _reason('scratch_observation_context_unverifiable')
    return {'ok': True, 'reason': 'verified_scratch_native_load_observation', 'receipt': receipt}


def _appearance_matches(backend, tracker, sim, receipt):
    from . import form_appearance
    forms = tracker._sim_info_map
    current = [(int(kind), owner) for kind, owner in
               sorted(forms.items(), key=lambda row: int(row[0]))]
    current.append(('active', sim))
    expected = json.loads(receipt.appearance_json)
    if len(current) != len(expected):
        return False
    for (kind, owner), (saved_kind, saved_payload, _digest) in zip(current, expected):
        if kind != saved_kind or id(owner) != dict(receipt.owner_rows).get(kind):
            return False
        fields = json.dumps(form_appearance.packed(backend, owner), sort_keys=True,
                            separators=(',', ':'), ensure_ascii=True, allow_nan=False)
        if fields != saved_payload:
            # A new serialization of identical within-category outfit bytes
            # may differ. Distinct genetic swatches, unknown fields and
            # active/stored differences remain visible to the common codec.
            if form_appearance.fingerprint(json.loads(fields))!=form_appearance.fingerprint(json.loads(saved_payload)):
                return False
    return True
