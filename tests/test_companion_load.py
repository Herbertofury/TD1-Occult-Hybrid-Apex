"""Contract tests for the read-only companion native-load observer."""
import hashlib
import json
import os
from enum import IntFlag
from pathlib import Path
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Source'))
from apex_core import companion_load


class Occult(IntFlag):
    ALIEN = 2
    VAMPIRE = 4
    MERMAID = 8
    WITCH = 16
    WEREWOLF = 32
    FAIRY = 64


class Owner:
    def __init__(self, kind):
        self.kind = kind
        self.value = 'owner-%s' % kind
        self._base = SimpleNamespace(occult_types=127, current_occult_types=kind)


class Sim(Owner):
    def __init__(self):
        super().__init__(1)
        self.id = 23
        self.household_id = 31
        self.occult_tracker = None
        self._base = SimpleNamespace(occult_types=127, current_occult_types=1)


class Tracker:
    def __init__(self, sim):
        self.sim_info = sim
        self._sim_info_map = {1: Owner(1), Occult.ALIEN: Owner(2),
                              Occult.VAMPIRE: Owner(4), Occult.MERMAID: Owner(8)}
        self.members = {2, 4, 8}
        self.calls = []

    def load(self, data):
        self.calls.append(data)
        return ('native', data)

    def has_occult_type(self, kind):
        return int(kind) in self.members


class Backend:
    def __init__(self):
        self._APEX_GAME_THREAD_IDENT = threading.current_thread().ident
        self._all_occults = lambda: tuple(Occult)
        self._form_map = lambda tracker: tracker._sim_info_map
        self.services = SimpleNamespace(get_persistence_service=lambda:
            SimpleNamespace(get_save_slot_proto_guid=lambda: 99))
        self.sim = Sim()
        self.tracker = Tracker(self.sim)
        self.sim.occult_tracker = self.tracker
        self._get_sim_info_by_id = lambda _key: self.sim


def packed(_backend, owner):
    return {'physique': {'kind': 'value', 'value': owner.value}}


def fingerprint(fields):
    raw = json.dumps(fields, sort_keys=True, separators=(',', ':')).encode('ascii')
    return {'appearance_sha256': hashlib.sha256(raw).hexdigest()}


class CompanionLoadTests(unittest.TestCase):
    def fixture(self):
        backend = Backend()
        tracker_type = type('InstalledTracker', (Tracker,), {'load': Tracker.load})
        backend.tracker = tracker_type(backend.sim)
        backend.sim.occult_tracker = backend.tracker
        self.tracker_type = tracker_type
        packed_patch = patch('apex_core.form_appearance.packed', side_effect=packed)
        digest_patch = patch('apex_core.form_appearance.fingerprint', side_effect=fingerprint)
        packed_patch.start(); digest_patch.start()
        self.addCleanup(packed_patch.stop); self.addCleanup(digest_patch.stop)
        return backend

    def complete_loader(self):
        backend=self.fixture()
        class Loaded(Sim):
            def _load_sim_info(self,sim_proto,skip_load,is_clone=False):
                self.occult_tracker.load(sim_proto)
                if skip_load=='throw':raise RuntimeError('native error')
                # The initial tracker call has no complete trait membership.
                self.occult_tracker.members={2,4,8}
                if callable(skip_load):skip_load(self)
                return 'completed-once'
        backend.sim=Loaded()
        backend.tracker=self.tracker_type(backend.sim)
        backend.tracker.members={2}
        backend.sim.occult_tracker=backend.tracker
        backend._get_sim_info_by_id=lambda key:backend.sim
        self.slot=SimpleNamespace(slot_id=3)
        self.zone=SimpleNamespace(id=41)
        self.household=SimpleNamespace(id=31)
        self.guid=99
        backend.services.get_persistence_service=lambda:SimpleNamespace(
            get_save_slot_proto_guid=lambda:self.guid,get_save_slot_proto_buff=lambda:self.slot)
        backend.services.current_zone=lambda:self.zone
        backend.services.active_household=lambda:self.household
        self.proto=SimpleNamespace(sim_id=23,household_id=31)
        self.assertFalse(companion_load.install_complete_load(backend,Loaded)['ok'])
        pin=hashlib.sha256(Loaded._load_sim_info.__code__.co_code).hexdigest()
        with patch.object(companion_load,'_SIMINFO_LOADER_130',pin):
            self.assertTrue(companion_load.install_complete_load(backend,Loaded)['ok'])
            self.assertTrue(companion_load.install_complete_load(backend,Loaded)['already_installed'])
        return backend

    def arm_scratch(self, backend, visit_id='a'*32, slot=3, stage='entered', members=None):
        backend._APEX_COMPANION_VISIT=dict(visit_id=visit_id,pid=os.getpid(),save_guid='99',
            zone_id='41',household_id='31',slot_id=slot,stage=stage,
            members={'23':{}} if members is None else members)
        return visit_id

    def test_scratch_witness_is_after_exact_native_return_and_separate_from_durable(self):
        b=self.complete_loader()
        visit_id=self.arm_scratch(b)
        def transition(sim):
            self.assertFalse(companion_load.scratch(b,sim,visit_id)['ok'])
            self.slot.slot_id=0
            sim.value='post-native-active'
            sim.occult_tracker._sim_info_map[4].value='post-native-stored'
        self.assertEqual(b.sim._load_sim_info(self.proto,transition),'completed-once')
        row=companion_load.scratch(b,b.sim,visit_id)
        self.assertTrue(row['ok'],row)
        receipt=row['receipt']
        self.assertEqual(receipt.membership_flags,(2,4,8))
        self.assertEqual((receipt.save_guid,receipt.household_id,receipt.sim_id),('99','31','23'))
        fields={kind:json.loads(value)['physique']['value'] for kind,value,_ in json.loads(receipt.appearance_json)}
        self.assertEqual(fields[4],'post-native-stored')
        self.assertEqual(fields['active'],'post-native-active')
        self.assertFalse(companion_load.observation(b,b.sim)['ok'])
        self.slot.slot_id=3
        self.assertFalse(companion_load.scratch(b,b.sim,visit_id)['ok'])
        b.sim._load_sim_info(self.proto,False)
        self.assertEqual(companion_load.observation(b,b.sim)['receipt'].load_sequence,1)

    def test_scratch_load_rejects_unarmed_cloned_failed_and_late_armed_events(self):
        b=self.complete_loader()
        self.slot.slot_id=0
        b.sim._load_sim_info(self.proto,False)
        def late_arm(_sim):self.arm_scratch(b,slot=0)
        b.sim._load_sim_info(self.proto,late_arm)
        visit_id=b._APEX_COMPANION_VISIT['visit_id']
        self.assertFalse(companion_load.scratch(b,b.sim,visit_id)['ok'])
        b.sim._load_sim_info(self.proto,False,True)
        with self.assertRaisesRegex(RuntimeError,'native error'):
            b.sim._load_sim_info(self.proto,'throw')
        self.assertFalse(companion_load.scratch(b,b.sim,visit_id)['ok'])
        b.sim._load_sim_info(sim_proto=self.proto,skip_load=False,is_clone=False)
        self.assertTrue(companion_load.scratch(b,b.sim,visit_id)['ok'])

    def test_scratch_load_rejects_changed_visit_or_ineligible_envelope(self):
        b=self.complete_loader()
        self.slot.slot_id=0
        for field,value in [('pid',os.getpid()+1),('visit_id','A'*32),('stage','closed'),
                            ('save_guid','100'),('zone_id','42'),('household_id','32'),('members',{'24':{}})]:
            with self.subTest(field=field):
                visit_id=self.arm_scratch(b,slot=0)
                b._APEX_COMPANION_VISIT[field]=value
                b.sim._load_sim_info(self.proto,False)
                self.assertFalse(companion_load.scratch(b,b.sim,visit_id)['ok'])
        visit_id=self.arm_scratch(b,slot=0)
        def replace_arm(_sim):
            b._APEX_COMPANION_VISIT=b._APEX_COMPANION_VISIT.copy()
        b.sim._load_sim_info(self.proto,replace_arm)
        self.assertFalse(companion_load.scratch(b,b.sim,visit_id)['ok'])
        b.sim._load_sim_info(self.proto,False)
        self.assertTrue(companion_load.scratch(b,b.sim,visit_id)['ok'])

    def test_scratch_witness_rejects_duplicate_and_admits_a_distinct_chained_visit(self):
        b=self.complete_loader()
        self.slot.slot_id=0
        first=self.arm_scratch(b,slot=0)
        b.sim._load_sim_info(self.proto,False)
        self.assertEqual(companion_load.scratch(b,b.sim,first)['receipt'].load_sequence,1)
        b.sim._load_sim_info(self.proto,False)
        self.assertEqual(companion_load.scratch(b,b.sim,first)['reason'],'duplicate_scratch_native_load')
        second=self.arm_scratch(b,visit_id='b'*32,slot=0,stage='submitting')
        b.sim._load_sim_info(self.proto,False)
        self.assertEqual(companion_load.scratch(b,b.sim,second)['receipt'].load_sequence,2)
        self.assertFalse(companion_load.scratch(b,b.sim,first)['ok'])

    def test_scratch_witness_rejects_exact_owner_appearance_and_scope_drift(self):
        for change,reason in [
            ('map','scratch_observation_stale_after_native_context_change'),
            ('stored_owner','scratch_observation_stale_after_native_context_change'),
            ('stored_base','scratch_observation_stale_after_native_context_change'),
            ('active_owner','scratch_observation_stale_after_native_context_change'),
            ('tracker','scratch_observation_stale_after_native_context_change'),
            ('member','scratch_observation_stale_after_native_context_change'),
            ('membership','scratch_observation_stale_after_native_context_change'),
            ('active_appearance','scratch_observation_stale_after_appearance_change'),
            ('stored_appearance','scratch_observation_stale_after_appearance_change'),
            ('native_context','scratch_observation_stale_after_native_owner_context_change'),
            ('save','scratch_observation_context_unverifiable'),
            ('zone','scratch_observation_context_unverifiable'),
            ('household','scratch_observation_context_unverifiable'),
        ]:
            with self.subTest(change=change):
                b=self.complete_loader()
                self.slot.slot_id=0
                visit_id=self.arm_scratch(b,slot=0)
                b.sim._load_sim_info(self.proto,False)
                self.assertTrue(companion_load.scratch(b,b.sim,visit_id)['ok'])
                if change=='map':b.tracker._sim_info_map=b.tracker._sim_info_map.copy()
                if change=='stored_owner':b.tracker._sim_info_map[4]=Owner(4)
                if change=='stored_base':b.tracker._sim_info_map[4]._base=Owner(4)._base
                if change=='active_owner':b._get_sim_info_by_id=lambda _sid:Sim()
                if change=='tracker':b.sim.occult_tracker=self.tracker_type(b.sim)
                if change=='member':b._APEX_COMPANION_VISIT['members']['23']={}
                if change=='membership':b.tracker.members.add(16)
                if change=='active_appearance':b.sim.value='drift'
                if change=='stored_appearance':b.tracker._sim_info_map[4].value='drift'
                if change=='native_context':b.sim._base.current_occult_types=4
                if change=='save':self.guid=100
                if change=='zone':self.zone.id=42
                if change=='household':self.household.id=32
                answer=companion_load.scratch(b,b.sim,visit_id)
                self.assertFalse(answer['ok'])
                self.assertEqual(answer['reason'],reason)

    def test_scratch_witness_tracks_each_household_member_until_registered(self):
        b=self.complete_loader()
        self.slot.slot_id=0
        first,second=b.sim,type(b.sim)()
        second.id=24
        second.occult_tracker=self.tracker_type(second)
        members={'23':{},'24':{}}
        visit_id=self.arm_scratch(b,slot=0,members=members)
        loaded={}
        b._get_sim_info_by_id=loaded.get
        first._load_sim_info(self.proto,False)
        second._load_sim_info(SimpleNamespace(sim_id=24,household_id=31),False)
        self.assertFalse(companion_load.scratch(b,first,visit_id)['ok'])
        loaded.update({'23':first,'24':second})
        for sim in (first,second):
            result=companion_load.scratch(b,sim,visit_id)
            self.assertTrue(result['ok'],result)
            self.assertEqual(result['receipt'].sim_id,str(sim.id))
        b._APEX_GAME_THREAD_IDENT=-1
        self.assertEqual(companion_load.scratch(b,first,visit_id)['reason'],'not_canonical_game_thread')

    def test_original_companion_runs_before_observation_of_loaded_traits(self):
        b=self.complete_loader()
        previous=self.tracker_type.load
        def companion(tracker, data):
            self.assertEqual(tracker.members,{2})
            return previous(tracker,data)
        self.tracker_type.load=companion
        self.assertEqual(b.sim._load_sim_info(self.proto,False,is_clone=False),'completed-once')
        self.assertEqual(len(b.tracker.calls),1)
        answer=companion_load.observation(b,b.sim)
        self.assertTrue(answer['ok'],answer)
        self.assertEqual(answer['receipt'].membership_flags,(2,4,8))
        self.slot.slot_id=4
        self.assertFalse(companion_load.observation(b,b.sim)['ok'])
        self.slot.slot_id=3
        b.tracker._sim_info_map[4].value='new edit'
        self.assertFalse(companion_load.observation(b,b.sim)['ok'])

    def test_complete_load_ignores_scratch_clone_and_wrong_subject(self):
        b=self.complete_loader()
        b.sim._load_sim_info(self.proto,False,True)
        self.slot.slot_id=0
        b.sim._load_sim_info(self.proto,False,False)
        self.slot.slot_id=3
        self.proto.sim_id=24
        b.sim._load_sim_info(self.proto,False)
        self.assertFalse(companion_load.observation(b,b.sim)['ok'])
        self.assertEqual(len(b.tracker.calls),3)

    def test_complete_load_does_not_swallow_native_failure_or_allow_replacement(self):
        b=self.complete_loader()
        with self.assertRaisesRegex(RuntimeError,'native error'):
            b.sim._load_sim_info(self.proto,'throw')
        self.assertFalse(companion_load.observation(b,b.sim)['ok'])
        b.sim._load_sim_info(self.proto,False)
        self.assertTrue(companion_load.observation(b,b.sim)['ok'])
        type(b.sim)._load_sim_info=lambda *a:None
        self.assertEqual(companion_load.observation(b,b.sim)['reason'],'native_load_registration_changed')

    def test_install_wraps_one_native_load_and_returns_exact_native_result(self):
        backend = self.fixture()
        installed = companion_load.install(backend, self.tracker_type)
        self.assertTrue(installed['ok'])
        self.assertEqual(installed['method'], 'load')
        self.assertEqual(backend.tracker.load('data'), ('native', 'data'))
        self.assertEqual(backend.tracker.calls, ['data'])
        observed = companion_load.observation(backend, backend.sim)
        self.assertTrue(observed['ok'])
        self.assertEqual(observed['receipt'].save_guid, '99')
        self.assertEqual(observed['receipt'].household_id, '31')
        self.assertEqual(observed['receipt'].sim_id, '23')
        self.assertEqual(observed['receipt'].membership_flags, (2, 4, 8))
        self.assertTrue(companion_load.install(backend, self.tracker_type)['already_installed'])

    def test_native_exception_and_return_are_preserved(self):
        backend = self.fixture()
        class Raising(self.tracker_type):
            def load(self, data):
                self.calls.append(data)
                raise RuntimeError('native failure')
        backend.tracker = Raising(backend.sim)
        backend.sim.occult_tracker = backend.tracker
        self.assertTrue(companion_load.install(backend, Raising)['ok'])
        with self.assertRaisesRegex(RuntimeError, 'native failure'):
            backend.tracker.load('data')
        self.assertEqual(backend.tracker.calls, ['data'])
        self.assertEqual(companion_load.observation(backend, backend.sim)['reason'],
                         'no_successful_hybrid_load_observation')

    def test_same_runtime_load_does_not_reseed_original_observation(self):
        backend = self.fixture()
        companion_load.install(backend, self.tracker_type)
        backend.tracker.load('first')
        receipt = companion_load.observation(backend, backend.sim)['receipt']
        backend.tracker._sim_info_map[2].value = 'changed-after-first-load'
        backend.tracker.load('second')
        stale = companion_load.observation(backend, backend.sim)
        self.assertFalse(stale['ok'])
        self.assertEqual(stale['reason'], 'load_observation_stale_after_appearance_change')
        self.assertEqual(receipt.load_sequence, 1)
        self.assertEqual(backend.tracker.calls, ['first', 'second'])

    def test_save_slot_or_tracker_identity_change_makes_receipt_stale(self):
        backend = self.fixture()
        companion_load.install(backend, self.tracker_type)
        backend.tracker.load('data')
        old_getter = backend.services.get_persistence_service
        backend.services.get_persistence_service = lambda: SimpleNamespace(
            get_save_slot_proto_guid=lambda: 100)
        self.assertEqual(companion_load.observation(backend, backend.sim)['reason'],
                         'load_observation_stale_after_native_context_change')
        backend.services.get_persistence_service = old_getter
        replacement = self.tracker_type(backend.sim)
        backend.sim.occult_tracker = replacement
        self.assertEqual(companion_load.observation(backend, backend.sim)['reason'],
                         'load_observation_stale_after_native_context_change')

    def test_load_receipt_can_precede_manager_registration_for_zone_ready_check(self):
        backend = self.fixture()
        backend._get_sim_info_by_id = lambda _key: None
        companion_load.install(backend, self.tracker_type)
        backend.tracker.load('data')
        observed = companion_load.observation(backend, backend.sim)
        self.assertTrue(observed['ok'])
        self.assertEqual(observed['receipt'].household_id, '31')

    def test_replacement_load_wrapper_invalidates_observation(self):
        backend = self.fixture()
        companion_load.install(backend, self.tracker_type)
        backend.tracker.load('data')
        self.tracker_type.load = lambda *_args, **_kwargs: None
        self.assertEqual(companion_load.observation(backend, backend.sim)['reason'],
                         'native_load_registration_changed')

    def test_nonhybrid_or_unverifiable_shapes_are_not_observed(self):
        backend = self.fixture()
        companion_load.install(backend, self.tracker_type)
        backend.tracker.members = {2}
        backend.tracker.load('single-occult')
        self.assertEqual(companion_load.observation(backend, backend.sim)['reason'],
                         'no_successful_hybrid_load_observation')

    def test_membership_without_stored_owner_is_recorded_without_inventing_owner(self):
        backend = self.fixture()
        backend.tracker.members.add(int(Occult.WITCH))
        companion_load.install(backend, self.tracker_type)
        backend.tracker.load('data')
        receipt = companion_load.observation(backend, backend.sim)['receipt']
        self.assertIn(int(Occult.WITCH), receipt.membership_flags)
        self.assertNotIn(int(Occult.WITCH), dict(receipt.owner_rows))

    def test_registration_requires_canonical_game_thread_and_exact_method(self):
        backend = self.fixture()
        backend._APEX_GAME_THREAD_IDENT += 1
        self.assertEqual(companion_load.install(backend, self.tracker_type)['reason'],
                         'not_canonical_game_thread')
        backend._APEX_GAME_THREAD_IDENT = threading.current_thread().ident
        class AliasOnly:
            def load_data(self, data):
                return data
        self.assertEqual(companion_load.install(backend, AliasOnly)['reason'],
                         'exact_native_load_method_unavailable')
        class Ambiguous:
            def load(self, data):
                return data
            def load_data(self, data):
                return data
        self.assertEqual(companion_load.install(backend, Ambiguous)['reason'],
                         'native_load_method_aliases_ambiguous')

    def test_wrapped_load_name_is_accepted_only_at_the_exact_load_attribute(self):
        backend = self.fixture()
        tracker_type = self.tracker_type
        original = tracker_type.load
        def companion_wrapped(self, data):
            return original(self, data)
        tracker_type.load = companion_wrapped
        self.addCleanup(setattr, tracker_type, 'load', original)
        self.assertTrue(companion_load.install(backend, tracker_type)['ok'])
        self.assertEqual(backend.tracker.load('data'), ('native', 'data'))
        self.assertTrue(companion_load.observation(backend, backend.sim)['ok'])

    def test_wrong_thread_observation_is_refused(self):
        backend = self.fixture()
        companion_load.install(backend, self.tracker_type)
        backend.tracker.load('data')
        backend._APEX_GAME_THREAD_IDENT = -1
        self.assertEqual(companion_load.observation(backend, backend.sim)['reason'],
                         'not_canonical_game_thread')


if __name__ == '__main__':
    unittest.main()
