"""One-shot, explicitly authorized disposable hybrid-form qualification.

This module imports no game code. Every observation/action uses the existing
registered SDK operations through Seatweave. A failed/uncertain ID is retained
and never replaced. It contains no Save, Exit, launch or profile-writing route.
"""
from __future__ import annotations

from pathlib import Path
from copy import deepcopy
import re
from time import monotonic, sleep

from cli_anything.sims4 import qualify as q
from cli_anything.sims4 import qualify_lifecycle as lifecycle
from cli_anything.sims4.sdk import Client

SCHEMA = "seatweave/forms-plan-1"
SWITCH_SCHEMA = "seatweave/forms-switches-plan-1"
REPORT_SCHEMA = "seatweave/forms-qualification-1"
KINDS = {"HUMAN": 1, "ALIEN": 2, "VAMPIRE": 4, "MERMAID": 8, "WITCH": 16, "WEREWOLF": 32, "FAIRY": 64}
SCOPES = {"read", "project", "live"}
OPERATIONS = {"game_status": "read", "world_status": "read", "sim_status": "read", "sim_native_form": "read",
              "occult_owners_native": "read",
              "owner_live_target": "read", "sim_create_test": "live", "occult_membership": "live", "occult_switch": "live"}
FIELDS = {"physique", "facial_attributes", "skin_tone", "skin_tone_val_shift", "pelt_layers", "genetic_data",
          "custom_texture", "parts_custom_tattoos", "voice_pitch", "voice_actor", "voice_effect", "__outfits__"}


def sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None and int(value) < 2**64


def validate_plan(plan):
    keys = {"schema", "lifecycle_result", "lifecycle_target", "expected_pid", "expected_script_sha256",
            "paired_generation", "peer_probe", "memberships", "switches"}
    existing = isinstance(plan, dict) and plan.get("schema") == SWITCH_SCHEMA
    if existing:
        keys |= {"existing_sim"}
        if "snapshot_mode" in plan:
            q.require(plan["snapshot_mode"] == "native-one-request", "invalid_forms_plan",
                      "Only one-action paused snapshots can replace the independent per-form checks.")
            keys.add("snapshot_mode")
    q.require(isinstance(plan, dict) and set(plan) == keys and plan.get("schema") in (SCHEMA, SWITCH_SCHEMA),
              "invalid_forms_plan", "Use the exact immutable forms-plan schema.")
    for key in ("lifecycle_result", "lifecycle_target"):
        item = plan[key]
        q.require(isinstance(item, dict) and set(item) == {"path", "sha256"} and isinstance(item["path"], str)
                  and Path(item["path"]).is_absolute() and sha256(item["sha256"]),
                  "invalid_forms_plan", f"Pin {key} by absolute path and exact SHA-256.")
    q.require(type(plan["expected_pid"]) is int and 0 < plan["expected_pid"] < 2**32
              and sha256(plan["expected_script_sha256"]) and sha256(plan["paired_generation"]),
              "invalid_forms_plan", "Bind the exact verified PID, script and paired generation.")
    probe = plan["peer_probe"]
    q.require(isinstance(probe, dict) and set(probe) == {"form", "outfit_index", "part_index"}
              and type(probe["form"]) is int and probe["form"] in KINDS.values()
              and all(type(probe[key]) is int and 0 <= probe[key] <= 4096 for key in ("outfit_index", "part_index")),
              "invalid_forms_plan", "Use one exact observed peer target row for pairing checks.")
    members, switches = plan["memberships"], plan["switches"]
    if existing:
        item = plan["existing_sim"]
        q.require(isinstance(item, dict) and set(item) == {"sim_id", "owner_receipt", "appearances"}
                  and identifier(item.get("sim_id")) and members == [],
                  "invalid_forms_plan", "Switches-only grants no creation or membership changes.")
        ref = item["owner_receipt"]
        q.require(isinstance(ref, dict) and set(ref) == {"path", "sha256"}
                  and isinstance(ref["path"], str) and Path(ref["path"]).is_absolute() and sha256(ref["sha256"]),
                  "invalid_forms_plan", "Pin one exact reviewed native seven-form receipt.")
        appearances = item["appearances"]
        q.require(isinstance(appearances, dict) and set(appearances) == {str(n) for n in KINDS.values()},
                  "invalid_forms_plan", "Pin every one of the seven form appearances.")
        for row in appearances.values():
            q.require(isinstance(row, dict) and set(row) == {"appearance_sha256", "field_sha256", "content_revision"}
                      and sha256(row["appearance_sha256"]) and sha256(row["content_revision"])
                      and isinstance(row["field_sha256"], dict) and FIELDS <= set(row["field_sha256"])
                      and all(sha256(v) for v in row["field_sha256"].values()),
                      "invalid_forms_plan", "Each form needs its complete reviewed appearance and field revisions.")
        q.require(isinstance(switches, list) and 1 <= len(switches) <= 32 and switches[-1] == "HUMAN"
                  and all(name in KINDS for name in switches), "invalid_forms_plan", "Use a bounded switch sequence ending at Human.")
        return deepcopy(plan)
    q.require(isinstance(members, list) and 1 <= len(members) <= 6 and all(isinstance(name, str) for name in members)
              and len(set(members)) == len(members)
              and all(name in KINDS and name != "HUMAN" for name in members),
              "invalid_forms_plan", "Grant one ordered list of distinct supported non-Human memberships.")
    q.require(isinstance(switches, list) and len(switches) <= 32
              and all(name == "HUMAN" or name in members for name in switches)
              and (not switches or switches[-1] == "HUMAN"),
              "invalid_forms_plan", "A strict switch list must use granted forms and finish at Human.")
    return deepcopy(plan)


def bind_lifecycle(root, plan):
    plan = validate_plan(plan)
    result_path = q.plain(Path(plan["lifecycle_result"]["path"]))
    q.require(result_path == root / "lifecycle/result.json", "forms_lifecycle_mismatch", "Use this run's exact passed lifecycle.")
    result = lifecycle.pinned_json(result_path, plan["lifecycle_result"]["sha256"])
    target = lifecycle.validate_target(lifecycle.pinned_json(Path(plan["lifecycle_target"]["path"]), plan["lifecycle_target"]["sha256"]))
    game, world, sim = result.get("game_status", {}), result.get("world_status", {}), result.get("sim_status", {})
    q.require(result.get("schema") == lifecycle.LIFECYCLE_SCHEMA and result.get("state") == "passed"
              and result.get("ready") is True and result.get("paused") is True and result.get("verified_by_fresh_reads") is True
              and result.get("target_sha256") == q.digest(target),
              "forms_lifecycle_unverified", "Forms require a hash-bound passed lifecycle and its exact approved target.")
    q.require(game.get("pid") == plan["expected_pid"] and game.get("script_sha256") == plan["expected_script_sha256"]
              and all(game.get(key) is True for key in ("isolated", "script_connected", "owner_ready", "event_loop_ready")),
              "forms_runtime_mismatch", "The lifecycle PID/script/owner did not verify.")
    check_context(world, target, sim_id=target["sim_id"], world=True)
    check_context(sim, target, sim_id=target["sim_id"])
    q.require(plan["peer_probe"]["form"] == sim["sim"].get("current_form"),
              "forms_peer_probe_mismatch", "The pair probe must target the passed lifecycle's active peer form.")
    roster = {target["sim_id"]}
    if plan["schema"] == SWITCH_SCHEMA:
        sid = plan["existing_sim"]["sim_id"]
        q.require(sid != target["sim_id"], "forms_peer_changed", "The saved hybrid must be distinct from its controlled peer.")
        roster.add(sid)
        reviewed_owner(plan, target)
    q.require(len(world.get("household_members", [])) == len(roster)
              and {r.get("id") for r in world["household_members"]} == roster,
              "forms_not_single_peer", "Start only with the verified single-Sim disposable household.")
    return target, result


def reviewed_owner(plan, target):
    item = plan["existing_sim"]
    ref = item["owner_receipt"]
    receipt = lifecycle.pinned_json(Path(ref["path"]), ref["sha256"])
    data = q.success(receipt)
    runtime, stability, membership = data.get("runtime", {}), data.get("stability", {}), data.get("membership", {})
    q.require(receipt.get("operation") in ("occult_owners", "occult_owners_native")
              and receipt.get("state") == "completed" and data.get("ok") is True
              and data.get("target") == dict(sim_id=item["sim_id"], household_id=target["household_id"], save_guid=target["save_guid"])
              and runtime.get("pid") == plan["expected_pid"] and runtime.get("script_sha256") == plan["expected_script_sha256"]
              and runtime.get("generation") == plan["paired_generation"]
              and data.get("game_mutations_submitted") is False and data.get("unsupported_form_flags") == []
              and not data.get("shared_wrapper_ids") and data.get("errors") == []
              and stability.get("observed_boundaries_equal") is True and stability.get("ending_runtime_identity_verified") is True
              and stability.get("require_paused") is True and membership.get("consistent_across_reads") is True
              and membership.get("direct", {}).get("complete") is True
              and set(membership["direct"].get("present_flags", [])) == set(KINDS.values()) - {1},
              "forms_owner_receipt_unverified", "The complete paused seven-form owner receipt must bind this exact PID/script/generation and household.")
    forms = data.get("forms", {})
    q.require(set(forms) == {str(n) for n in KINDS.values()}, "forms_owner_receipt_unverified", "Unknown/partial owners cannot grant switches.")
    for flag, expected in item["appearances"].items():
        row = forms[flag]
        appearance = row.get("appearance", {})
        q.require(row.get("query") == "returned-value" and identifier(row.get("native_wrapper_id"))
                  and sha256(row.get("revision")) and row.get("stored_form_present") is True
                  and row.get("content_revision") == expected["content_revision"]
                  and all(appearance.get(n) == expected[n] for n in ("appearance_sha256", "field_sha256")),
                  "forms_owner_receipt_unverified", "A reviewed independent appearance revision differs from its exact receipt.")
    return data


def check_context(data, target, *, sim_id, world=False, embedded=False, require_instance=True):
    q.require(data.get("ok") is True and data.get("save_guid") == target["save_guid"]
              and type(data.get("save_slot")) is int and data["save_slot"] == target["slot_id"]
              and data.get("household_id") == target["household_id"] and type(data.get("clock_speed")) is int
              and data["clock_speed"] == 0 and (embedded or data.get("request_state") == "completed"),
              "forms_context_changed", "The exact save/household/paused owner changed.")
    if world:
        q.require(data.get("owner_thread_verified") is True and data.get("active_sim_id") == sim_id,
                  "forms_context_changed", "The original peer is no longer the exact active household owner.")
    else:
        q.require(data.get("zone_running") is True and data.get("in_build_buy") is False
                  and data.get("sim", {}).get("id") == sim_id
                  and (not require_instance or data["sim"].get("instanced") is True),
                  "forms_context_changed", "The exact instanced Live Sim is unavailable.")


def look(appearance):
    q.require(isinstance(appearance, dict) and sha256(appearance.get("appearance_sha256")),
              "forms_appearance_unreadable", "No exact native appearance digest was returned.")
    fields = appearance.get("field_sha256")
    payload = appearance.get("typed_payload")
    readable = appearance.get("readable_fields")
    q.require(isinstance(fields, dict) and FIELDS <= set(fields) and all(sha256(value) for value in fields.values())
              and isinstance(payload, dict) and set(payload) == set(fields)
              and isinstance(readable, list) and set(readable) == set(fields),
              "forms_appearance_incomplete", "All readable native fields and normalized outfit bytes must remain explicit.")
    result = dict(appearance_sha256=appearance["appearance_sha256"], field_sha256=dict(fields),
                typed_payload_sha256=q.digest({key: value for key, value in payload.items() if key != "__outfits__"}),
                raw_outfit_payload_sha256=q.digest(payload["__outfits__"]))
    # The game may remove a current genetic part *only* when its complete
    # PartData is also in the preferred growth list. Compare with the same
    # bounded Apex codec that produced the field proof. A distinct swatch,
    # unknown tag, layer, or missing preferred row still changes the digest.
    genetic = payload["genetic_data"]
    if isinstance(genetic,dict) and genetic.get("kind") in ("bytes","protobuf"):
        from apex_core import form_appearance as native, genetics_snapshot
        original = native.decode(genetic)
        q.require(native.encode(original) == genetic, "forms_genetics_invalid", "The typed genetics envelope changed.")
        raw = original[1] if isinstance(original,tuple) else original
        normalized = genetics_snapshot.normalize(raw)
        normalized_row = native.encode(("protobuf",normalized) if isinstance(original,tuple) else normalized)
        field_hash = native.fingerprint({"genetic_data":genetic})["field_sha256"]["genetic_data"]
        q.require(field_hash == fields["genetic_data"], "forms_genetics_invalid", "Genetics bytes contradict the native field proof.")
        result.update(raw_genetics_sha256=q.digest(genetic), canonical_typed_sha256=q.digest(
            {k:(normalized_row if k=="genetic_data" else v) for k,v in payload.items() if k!="__outfits__"}))
    return result


def same_look(before, after):
    # The native API's declared __outfits__ field SHA covers normalized outfit
    # bytes. Raw exported protobuf ownership/ordering can differ across wrappers.
    if before["appearance_sha256"] != after["appearance_sha256"] or before["field_sha256"] != after["field_sha256"]:
        return False
    if before["typed_payload_sha256"] == after["typed_payload_sha256"]:
        return True
    return (sha256(before.get("canonical_typed_sha256")) and
            before["canonical_typed_sha256"] == after.get("canonical_typed_sha256") and
            sha256(before.get("raw_genetics_sha256")) and sha256(after.get("raw_genetics_sha256")) and
            before["raw_genetics_sha256"] != after["raw_genetics_sha256"])


def native_descriptor(response, target, sim_id, form, current_form, expected_members):
    data = response.get("result", {})
    q.require(data.get("sim_id") == sim_id and type(data.get("form_flags")) is int and data["form_flags"] == form
              and type(data.get("current_form_flags")) is int and data["current_form_flags"] == current_form
              and data.get("bank_read") is False and data.get("form_created") is False
              and data.get("appearance_mutated") is False,
              "forms_native_read_unverified", "Native form identity/read-only ownership was not exact.")
    check_context(data.get("live_context", {}), target, sim_id=sim_id, embedded=True)
    direct = data.get("native_membership")
    q.require(isinstance(direct, list) and all(isinstance(row, dict) and row.get("query") == "returned-value"
              and type(row.get("has_occult")) is bool and type(row.get("flags")) is int for row in direct),
              "forms_direct_membership_unverified", "Native membership must come from actual returned boolean getters.")
    direct_flags = [row["flags"] for row in direct]
    q.require(len(set(direct_flags)) == len(direct_flags) and set(direct_flags) <= set(KINDS.values())
              and set(KINDS.values()) - {1} <= set(direct_flags),
              "forms_direct_membership_unverified", "Native membership queries must be complete, distinct and supported.")
    positive = {row["flags"] for row in direct if row["has_occult"] and row["flags"] != 1}
    q.require(positive == set(expected_members), "forms_membership_mismatch", "Direct native membership differs from the exact expected set.")
    required = form == current_form or form in expected_members
    present = data.get("stored_form_present") is True or form == current_form
    if not present:
        q.require(not required and response.get("ok") is False and data.get("outcome") == "missing-native-form"
                  and data.get("appearance") is None and data.get("native_wrapper_id") is None,
                  "forms_native_owner_missing", "An existing/current native appearance is missing or unverified.")
        return None
    q.require(response.get("ok") is True and response.get("state") == "completed" and data.get("ok") is True
              and identifier(data.get("native_wrapper_id")), "forms_native_read_unverified", "No exact native wrapper was read.")
    q.require(data.get("source") == ("native-form-map" if data.get("stored_form_present") is True else "current-live-only"),
              "forms_native_read_unverified", "A bank/cache/alias source cannot replace the native wrapper.")
    owner = data.get("owner", {})
    q.require(owner.get("native_wrapper_id") == data["native_wrapper_id"] and owner.get("form") == form
              and sha256(owner.get("revision")), "forms_native_read_unverified", "The native form owner/revision is inconsistent.")
    appearance = look(data.get("appearance"))
    q.require(owner.get("appearance_sha256") == appearance["appearance_sha256"], "forms_native_read_unverified", "Owner look digest differs.")
    active = look(data.get("active_live_appearance")) if form == current_form else None
    if active is not None:
        q.require(owner.get("active_appearance_sha256") == active["appearance_sha256"], "forms_native_read_unverified", "Active look digest differs.")
    return dict(form=form, wrapper_id=data["native_wrapper_id"], stored=data.get("stored_form_present") is True,
                look=appearance, active=active, revision=owner["revision"])


def preserve(before, after, *, membership_growth=False, active_target=None):
    diagnostics = []
    def compare(first, second, flag, lane):
        equal = first is not None and second is not None and same_look(first, second)
        if equal and first["raw_outfit_payload_sha256"] != second["raw_outfit_payload_sha256"]:
            diagnostics.append(dict(form=flag, lane=lane, raw_outfit_before=first["raw_outfit_payload_sha256"],
                raw_outfit_after=second["raw_outfit_payload_sha256"], normalized_outfit_sha256=first["field_sha256"]["__outfits__"]))
        if equal and first["typed_payload_sha256"] != second["typed_payload_sha256"]:
            diagnostics.append(dict(form=flag,lane=lane,raw_genetic_before=first["raw_genetics_sha256"],
                raw_genetic_after=second["raw_genetics_sha256"],normalized_genetics_sha256=first["field_sha256"]["genetic_data"]))
        return equal
    for flag, previous in before.items():
        if previous is None:
            continue
        current = after.get(flag)
        q.require(current is not None and compare(previous["look"], current["look"], flag, "stored"),
                  "forms_prior_look_changed", f"Existing native form {flag} changed any prior appearance/field/outfit digest.")
        materialized_human = membership_growth and flag == 1 and previous["stored"] is False and current["stored"] is True
        q.require(current["wrapper_id"] == previous["wrapper_id"] or materialized_human,
                  "forms_prior_wrapper_changed", f"Existing stored wrapper {flag} was replaced.")
    if active_target is not None:
        q.require(compare(before[active_target]["look"], after[active_target]["active"], active_target, "active"),
                  "forms_active_look_mismatch", "The requested visible native look did not match its exact stored baseline.")
    else:
        for flag, previous in before.items():
            if previous is not None and previous["active"] is not None:
                q.require(compare(previous["active"], after[flag]["active"], flag, "active"),
                          "forms_active_look_changed", "Membership growth changed the existing active appearance.")
    return diagnostics


def created_identifier(receipt, peer):
    created = q.success(receipt)
    ids = created.get("created_sim_ids")
    q.require(created.get("ok") is True and created.get("request_state") == "completed"
              and created.get("creation_submitted") is True and isinstance(ids, list) and len(ids) == 1
              and identifier(ids[0]) and ids[0] != peer and created.get("created_sim_id") == ids[0],
              "forms_creation_unverified", "Creation did not prove exactly one new disposable Sim; no replacement is allowed.")
    return ids[0]


class FormsTest:
    def __init__(self, root, client, plan, target, lifecycle_result, *, startup_timeout=180, poll_interval=2,
                 clock=monotonic, sleeper=sleep):
        self.root, self.client, self.plan = root, client, validate_plan(plan)
        self.target, self.lifecycle = deepcopy(target), deepcopy(lifecycle_result)
        self.startup_timeout, self.poll_interval, self.clock, self.sleeper = startup_timeout, poll_interval, clock, sleeper
        root.mkdir(exist_ok=True)
        self.file = root / "state.json"
        self.state = q.read_json(self.file) if self.file.exists() else dict(schema=REPORT_SCHEMA,
            plan_sha256=q.digest(plan), observations=0, actions={}, stages=[])
        q.require(self.state["plan_sha256"] == q.digest(plan), "forms_plan_changed", "Never retarget a created Sim or replace failed request IDs.")
        self.steps = q.Receipts(root / "steps", "forms-" + q.digest(plan))

    def persist(self): q.write_json(self.file, self.state)

    def record_projection(self,stage,changes,resumed):
        for row in changes:
            key="raw_genetic_serialization_changes" if "raw_genetic_before" in row else "raw_outfit_serialization_changes"
            self.state.setdefault(key,[]).append(dict(stage=stage,**row))
        if resumed:
            self.state.setdefault("reverified_without_replay",[]).append(stage)

    def call(self, key, operation, args, *, write=False):
        q.require(self.plan["schema"] != SWITCH_SCHEMA or not write or operation == "occult_switch",
                  "forms_operation_not_granted", "Switches-only cannot create a Sim or change memberships.")
        q.require(operation in OPERATIONS and self.client.describe(operation)["operations"][0]["scope"] == OPERATIONS[operation]
                  and write == (OPERATIONS[operation] == "live"), "forms_operation_not_granted", "Operation/scope is outside this forms command.")
        if not write:
            self.state["observations"] += 1
            key = f"read-{self.state['observations']:05d}-{key}"
            self.persist()
        else:
            old = self.state["actions"].get(key)
            if old:
                q.require(old["operation"] == operation and q.digest(old["arguments"]) == q.digest(args),
                          "forms_step_changed", "A one-shot action cannot acquire new arguments or an ID.")
                if "response" in old:
                    q.require(q.digest(old["response"]) == old["response_sha256"], "receipt_changed", "A forms action receipt changed.")
                    return old["response"]
                q.require((self.steps.root / (key + ".json")).exists(), "forms_write_unresolved", "An uncertain forms action will not be dispatched again.")
            else:
                self.state["actions"][key] = dict(operation=operation, arguments=args, phase="prepared")
                self.persist()
        item = q.job(q.digest(self.plan), key, operation, args, write=write, seat="forms-owner")
        outer = self.steps.call(self.client, key, "seatweave_run", dict(jobs=[item], parallelism=1), write=True, session="forms")
        data = outer.get("result", {})
        rows = data.get("results", [])
        q.require(data.get("done") is True and data.get("protocol") == "seatweave/operations-1"
                  and len(rows) == 1 and isinstance(rows[0].get("receipt"), dict)
                  and q.digest(rows[0]["receipt"]) == rows[0].get("result_sha256"),
                  "forms_write_unresolved", "Seatweave did not retain the exact forms operation receipt.")
        response = rows[0]["receipt"]
        q.require(rows[0].get("id") == item["id"] and response.get("protocol") == "sims4/1"
                  and response.get("operation") == operation and response.get("dispatch_id") == item["id"],
                  "forms_receipt_mismatch", "The operation returned another job/operation identity.")
        if write:
            self.state["actions"][key].update(phase="recorded", response=response, response_sha256=q.digest(response))
            self.persist()
        return response

    def read(self, name, operation, args): return q.success(self.call(name, operation, args))

    def context(self, expected_roster):
        game = self.read("game", "game_status", {})
        q.require(game.get("pid") == self.plan["expected_pid"] and game.get("script_sha256") == self.plan["expected_script_sha256"]
                  and all(game.get(key) is True for key in ("isolated", "script_connected", "owner_ready", "event_loop_ready")),
                  "forms_runtime_changed", "The marked script/PID/paused runtime changed.")
        world = self.read("world", "world_status", {})
        check_context(world, self.target, sim_id=self.target["sim_id"], world=True)
        q.require({row.get("id") for row in world.get("household_members", [])} == set(expected_roster)
                  and len(world.get("household_members", [])) == len(expected_roster),
                  "forms_roster_changed", "The exact peer/new-Sim household roster changed.")
        paired = self.read("pair", "owner_live_target", dict(sim_id=self.target["sim_id"], **self.plan["peer_probe"]))
        target = paired.get("target", {})
        q.require(target.get("generation") == self.plan["paired_generation"]
                  and target.get("world", {}).get("save_guid") == self.target["save_guid"]
                  and target["world"].get("save_slot") == self.target["slot_id"]
                  and target["world"].get("household_id") == self.target["household_id"]
                  and target["world"].get("active_sim_id") == self.target["sim_id"],
                  "forms_pair_changed", "The exact first-party paired bridge generation/owner changed.")
        return world

    def retained(self, label, operation, args, *, write=False):
        """Reopen a specific finished Seatweave step without a dispatch path."""
        matches=list(self.steps.root.glob((label if write else "read-?????-"+label)+".json"))
        q.require(len(matches)==1,"forms_ambiguous_step","No unique original Seatweave step was retained.")
        record=q.read_json(matches[0])
        key=matches[0].stem
        item=q.job(q.digest(self.plan),key,operation,args,write=write,seat="forms-owner")
        request=dict(operation="seatweave_run",arguments=dict(jobs=[item],parallelism=1),write=True,session="forms")
        ident="qa_"+q.digest([self.steps.run_id,"forms",key])[:40]
        outer=record.get("response") or {}
        data=outer.get("result") or {}
        rows=data.get("results") or []
        q.require(record.get("name")==key and record.get("dispatch_id")==ident and
                  record.get("phase") in ("recorded","recovered") and record.get("request")==request
                  and record.get("request_sha256")==q.digest(request) and record.get("response_sha256")==q.digest(outer)
                  and outer.get("dispatch_id")==ident and outer.get("operation")=="seatweave_run"
                  and outer.get("protocol")=="sims4/1" and data.get("protocol")=="seatweave/operations-1"
                  and data.get("done") is True and len(rows)==1 and rows[0].get("id")==item["id"],
                  "forms_receipt_mismatch","Seatweave evidence does not belong to this exact run and action.")
        receipt=rows[0].get("receipt") or {}
        q.require(rows[0].get("result_sha256")==q.digest(receipt) and receipt.get("dispatch_id")==item["id"]
                  and receipt.get("protocol")=="sims4/1" and receipt.get("operation")==operation,
                  "forms_receipt_mismatch","A retained native read was replaced or miscorrelated.")
        if write:
            action=self.state["actions"][key]
            q.require(action.get("phase")=="recorded" and action.get("operation")==operation
                      and action.get("arguments")==args and action.get("response")==receipt
                      and action.get("response_sha256")==q.digest(receipt),
                      "forms_write_unresolved","The original request has no verified terminal receipt.")
            q.success(receipt)
        return receipt

    def snapshots(self, sim_id, label, *, retained=False):
        read=self.retained if retained else self.call
        if self.plan.get("snapshot_mode") == "native-one-request":
            from .qualify_native_snapshot import decode_snapshots
            q.require(self.plan["schema"] == SWITCH_SCHEMA, "invalid_forms_plan",
                      "A one-action census needs a reviewed existing household.")
            receipt = read(label + "-native", "occult_owners_native", dict(
                sim_id=sim_id, household_id=self.target["household_id"], save_guid=self.target["save_guid"],
                require_paused=True, fallback_legacy=False))
            runtime = dict(pid=self.plan["expected_pid"], script_sha256=self.plan["expected_script_sha256"],
                           generation=self.plan["paired_generation"])
            # Decode the private, hash-bound packet, including the actual
            # unknown bytes. A damaged receipt cannot trigger another read.
            return decode_snapshots(receipt, self.root / "journal" / "occult-owners",
                                    self.target, sim_id, expected_runtime=runtime)
        status = q.success(read(label + "-status", "sim_status", {"sim_id": sim_id}))
        check_context(status, self.target, sim_id=sim_id)
        current = status["sim"]["current_form"]
        members = {row["flags"] for row in status["sim"].get("membership", [])}
        q.require(type(current) is int and current in KINDS.values() and members <= set(KINDS.values()) - {1},
                  "forms_unsupported_owner", "An unknown membership/native form is outside this test.")
        forms = {}
        for flag in KINDS.values():
            response = read(f"{label}-{flag}", "sim_native_form", dict(sim_id=sim_id, form=flag))
            forms[flag] = native_descriptor(response, self.target, sim_id, flag, current, members)
        q.require(sha256(status.get("revision")), "forms_status_unverified", "Fresh Sim revision is missing.")
        return status, forms, members

    def verify_peer(self, baseline):
        status, forms, members = self.snapshots(self.target["sim_id"], "peer")
        q.require(members == set(baseline["members"]), "forms_peer_changed", "The original peer membership changed.")
        q.require(status["sim"] == baseline["sim"], "forms_peer_changed", "The original peer's exact Sim status changed.")
        preserve({int(key): value for key, value in baseline["forms"].items()}, forms)
        return status

    def run(self):
        if self.plan["schema"] == SWITCH_SCHEMA:
            return self.run_existing()
        peer = self.target["sim_id"]
        old = self.state["actions"].get("create-one")
        if old:
            retained = self.call("create-one", "sim_create_test", old["arguments"], write=True)
            recovered = created_identifier(retained, peer)
            q.require(self.state.get("created_sim_id", recovered) == recovered,
                      "forms_creation_unverified", "The original created identity was replaced.")
            self.state["created_sim_id"] = recovered
            self.persist()
        if "created_sim_id" not in self.state:
            self.context([peer])
            before, forms, members = self.snapshots(peer, "peer-baseline")
            self.state.setdefault("peer_baseline", dict(forms=forms, members=sorted(members), sim=before["sim"]))
            self.persist()
            receipt = self.call("create-one", "sim_create_test", dict(sim_id=peer, expected_revision=before["revision"]), write=True)
            created = receipt.get("result", {})
            self.state["creation_candidates"] = created.get("created_sim_ids")
            self.persist()
            self.state["created_sim_id"] = created_identifier(receipt, peer)
            self.persist()
        sim_id = self.state["created_sim_id"]
        deadline = self.clock() + self.startup_timeout
        limit = max(1, int(self.startup_timeout / max(.25, self.poll_interval)) + 1)
        for _ in range(limit):
            observed = self.read("created-instance", "sim_status", {"sim_id": sim_id})
            check_context(observed, self.target, sim_id=sim_id, require_instance=False)
            if observed["sim"].get("instanced") is True:
                break
            q.require(self.clock() < deadline, "forms_creation_not_instanced", "The exact created Sim did not become instanced; creation will not be repeated.")
            self.sleeper(min(self.poll_interval, max(0, deadline - self.clock())))
        else:
            raise q.Blocked("forms_creation_not_instanced", "The bounded created-Sim observation budget expired.")
        self.context([peer, sim_id])
        self.verify_peer(self.state["peer_baseline"])
        if "new_baseline" not in self.state:
            status, forms, members = self.snapshots(sim_id, "new-baseline")
            q.require(not members and status["sim"]["current_form"] == 1, "forms_new_sim_not_human", "The single new Sim was not an untouched Human baseline.")
            self.state["new_baseline"] = forms
            self.state["latest_forms"] = forms
            self.state["current_form"] = 1
            self.persist()
        expected = set()
        for name in self.plan["memberships"]:
            stage = "add-" + name
            if stage in self.state["stages"]:
                expected.add(KINDS[name])
                continue
            self.context([peer, sim_id])
            resumed=stage in self.state["actions"]
            status, before, actual = (self.snapshots(sim_id,stage+"-before",retained=True)
                                      if resumed else self.snapshots(sim_id,stage+"-before"))
            preserve({int(key): value for key, value in self.state["latest_forms"].items()}, before, active_target=1)
            q.require(actual == expected and status["sim"]["current_form"] == 1, "forms_unplanned_membership", "An unplanned membership/form appeared before the exact add.")
            active = before[1]
            response = (self.retained if resumed else self.call)(stage, "occult_membership", dict(sim_id=sim_id, expected_revision=status["revision"],
                occult=name, present=True, expected_form_revision=active["revision"]), write=True)
            q.success(response)
            after_status, after, actual = self.snapshots(sim_id, stage + "-after")
            expected.add(KINDS[name])
            q.require(actual == expected and after_status["sim"]["current_form"] == 1, "forms_add_unverified", "Direct membership/active form did not verify the requested add.")
            changes = preserve(before, after, membership_growth=True)
            self.verify_peer(self.state["peer_baseline"])
            self.record_projection(stage,changes,resumed)
            self.state["stages"].append(stage)
            self.state["latest_forms"] = after
            self.persist()
        for index, name in enumerate(self.plan["switches"]):
            stage = f"switch-{index:02d}-{name}"
            if stage in self.state["stages"]:
                continue
            self.context([peer, sim_id])
            resumed=stage in self.state["actions"]
            status, before, actual = (self.snapshots(sim_id,stage+"-before",retained=True)
                                      if resumed else self.snapshots(sim_id,stage+"-before"))
            q.require(status["sim"]["current_form"] == self.state["current_form"], "forms_external_switch", "An unplanned form switch occurred.")
            preserve({int(key): value for key, value in self.state["latest_forms"].items()}, before,
                     active_target=self.state["current_form"])
            q.require(actual == expected and before[KINDS[name]] is not None, "forms_switch_unavailable", "The exact requested native wrapper is absent.")
            response = (self.retained if resumed else self.call)(stage, "occult_switch", dict(sim_id=sim_id, expected_revision=status["revision"],
                target_form=KINDS[name], expected_form_revision=before[KINDS[name]]["revision"]), write=True)
            q.success(response)
            after_status, after, actual = self.snapshots(sim_id, stage + "-after")
            q.require(actual == expected and after_status["sim"]["current_form"] == KINDS[name], "forms_switch_unverified", "The strict native switch did not independently verify its requested form.")
            changes = preserve(before, after, active_target=KINDS[name])
            self.verify_peer(self.state["peer_baseline"])
            self.record_projection(stage,changes,resumed)
            self.state["stages"].append(stage)
            self.state["latest_forms"] = after
            self.state["current_form"] = KINDS[name]
            self.persist()
        self.context([peer, sim_id])
        final, forms, actual = self.snapshots(sim_id, "final")
        q.require(final["sim"]["current_form"] == 1 and actual == expected, "forms_final_not_human", "The exact hybrid did not finish on Human.")
        preserve({int(key): value for key, value in self.state["latest_forms"].items()}, forms, active_target=1)
        self.verify_peer(self.state["peer_baseline"])
        result = dict(schema=REPORT_SCHEMA, state="passed", plan_sha256=q.digest(self.plan), created_sim_id=sim_id,
            original_peer=peer, memberships=self.plan["memberships"], switches=self.plan["switches"],
            peer_preserved=True, returned_to_human=True, final_forms=forms, actions_dispatched=len(self.state["actions"]),
            human_wrapper_materialized=not self.state["new_baseline"][1 if 1 in self.state["new_baseline"] else "1"]["stored"] and forms[1]["stored"],
            raw_outfit_serialization_changes=self.state.get("raw_outfit_serialization_changes", []),
            raw_genetic_serialization_changes=self.state.get("raw_genetic_serialization_changes",[]),
            reverified_without_replay=self.state.get("reverified_without_replay",[]),
            saving_attempted=False, exits_attempted=False, player_release_qualified=False)
        q.write_json(self.root / "result.json", result)
        return result

    def run_existing(self):
        peer, sid = self.target["sim_id"], self.plan["existing_sim"]["sim_id"]
        reviewed = reviewed_owner(self.plan, self.target)
        expected = set(KINDS.values()) - {1}
        self.context([peer, sid])
        if "peer_baseline" not in self.state:
            status, forms, members = self.snapshots(peer, "peer-baseline")
            self.state["peer_baseline"] = dict(forms=forms, members=sorted(members), sim=status["sim"])
            self.persist()
        self.verify_peer(self.state["peer_baseline"])
        if "existing_baseline" not in self.state:
            status, forms, members = self.snapshots(sid, "saved-baseline")
            q.require(members == expected and all(forms[n] is not None and forms[n]["stored"] for n in KINDS.values()),
                      "forms_owner_missing", "All seven saved independent native wrappers and six direct memberships are required.")
            for flag, pin in self.plan["existing_sim"]["appearances"].items():
                q.require(all(forms[int(flag)]["look"][key] == pin[key] for key in ("appearance_sha256", "field_sha256")),
                          "forms_reviewed_look_changed", "A saved native appearance drifted from the reviewed receipt.")
            # Independently recapture the baseline. The public summary can
            # cross-check stable ownership but cannot replace raw payloads.
            inventory = self.read("saved-native-census", "occult_owners_native", dict(sim_id=sid,
                household_id=self.target["household_id"], save_guid=self.target["save_guid"],
                require_paused=True, fallback_legacy=False))
            q.require(inventory.get("capture_mode") == "native-one-request" and inventory.get("fallback_used") is False,
                      "forms_native_census_unverified", "One real native inventory is required; no fallback after a partial/unknown response.")
            # Check the fresh census against exactly the reviewed normalized
            # receipt, without making a new authorization or substituting IDs.
            q.require(inventory.get("target") == reviewed["target"] and inventory.get("runtime") == reviewed["runtime"]
                      and inventory.get("errors") == [] and inventory.get("unsupported_form_flags") == []
                      and inventory.get("game_mutations_submitted") is False and not inventory.get("shared_wrapper_ids")
                      and inventory.get("membership") == reviewed["membership"]
                      and inventory.get("stability", {}).get("observed_boundaries_equal") is True
                      and inventory.get("stability", {}).get("ending_runtime_identity_verified") is True
                      and inventory.get("stability", {}).get("require_paused") is True
                      and inventory.get("stability", {}).get("single_game_thread_action") is True
                      and inventory.get("stability", {}).get("event_loop_yielded") is False
                      and set(inventory.get("forms", {})) == set(reviewed["forms"]),
                      "forms_native_census_unverified", "Fresh native owners/runtime/memberships differ from the reviewed receipt.")
            for flag in reviewed["forms"]:
                q.require(all(inventory["forms"][flag].get(k) == reviewed["forms"][flag].get(k)
                              for k in ("query", "native_wrapper_id", "stored_form_present", "appearance", "content_revision")),
                          "forms_reviewed_look_changed", "The real native census changed a reviewed owner/appearance.")
            self.state.update(existing_baseline=forms, latest_forms=forms, current_form=status["sim"]["current_form"])
            self.persist()
        for index, name in enumerate(self.plan["switches"]):
            stage = f"switch-{index:02d}-{name}"
            if stage in self.state["stages"]:
                continue
            self.context([peer, sid])
            self.verify_peer(self.state["peer_baseline"])
            resumed = stage in self.state["actions"]
            status, before, members = self.snapshots(sid, stage + "-before", retained=resumed)
            q.require(members == expected and status["sim"]["current_form"] == self.state["current_form"]
                      and all(before[n] is not None for n in KINDS.values()),
                      "forms_external_switch", "An owner/membership/form changed before the next exact switch.")
            preserve({int(k): v for k, v in self.state["latest_forms"].items()}, before, active_target=self.state["current_form"])
            response = (self.retained if resumed else self.call)(stage, "occult_switch", dict(sim_id=sid,
                expected_revision=status["revision"], target_form=KINDS[name], expected_form_revision=before[KINDS[name]]["revision"]), write=True)
            q.success(response)
            after_status, after, members = self.snapshots(sid, stage + "-after")
            q.require(members == expected and after_status["sim"]["current_form"] == KINDS[name],
                      "forms_switch_unverified", "The exact saved hybrid switch did not verify independently.")
            changes = preserve(before, after, active_target=KINDS[name])
            self.verify_peer(self.state["peer_baseline"])
            self.record_projection(stage, changes, resumed)
            self.state["stages"].append(stage)
            self.state.update(latest_forms=after, current_form=KINDS[name])
            self.persist()
        self.context([peer, sid])
        status, forms, members = self.snapshots(sid, "final")
        q.require(status["sim"]["current_form"] == 1 and members == expected, "forms_final_not_human", "The saved hybrid did not finish at Human.")
        preserve({int(k): v for k, v in self.state["existing_baseline"].items()}, forms, active_target=1)
        self.verify_peer(self.state["peer_baseline"])
        result = dict(schema=REPORT_SCHEMA, state="passed", plan_sha256=q.digest(self.plan), existing_sim_id=sid,
            original_peer=peer, switches=self.plan["switches"], peer_preserved=True, returned_to_human=True,
            final_forms=forms, actions_dispatched=len(self.state["actions"]), creation_attempted=False,
            membership_changes_attempted=False, saving_attempted=False, exits_attempted=False, player_release_qualified=False)
        q.write_json(self.root / "result.json", result)
        return result


def run_forms(root, source, plan, *, execute=False, client_factory=Client, startup_timeout=180, poll_interval=2):
    plan = validate_plan(plan)
    target, passed = bind_lifecycle(root, plan)
    q.require(execute, "operator_initiation_required", "Forms require the explicit --operator-initiate intent; no game action was sent.")
    q.require(SCOPES <= set(source.get("scopes", [])), "forms_scope_missing", "Read/project/live grants are required; Save/Exit are never granted.")
    binding = lifecycle.verify_bound_inventory(source, target)
    directory = root / "forms"
    directory.mkdir(exist_ok=True)
    (directory / "journal").mkdir(exist_ok=True)
    q.write_json(directory / "plan.json", plan) if not (directory / "plan.json").exists() else q.require(
        q.read_json(directory / "plan.json") == plan, "forms_plan_changed", "A forms plan and its single-use IDs are immutable.")
    config = dict(source, scratch=str(directory / "journal"), scopes=sorted(SCOPES))
    q.write_json(directory / "runtime.local.json", config)
    client = client_factory(directory / "runtime.local.json", grants=SCOPES)
    q.require(set(client.describe("bridge_status").get("scopes", [])) == SCOPES,
              "forms_scope_missing", "The SDK client has unexpected grants.")
    test = FormsTest(directory, client, plan, target, passed, startup_timeout=startup_timeout, poll_interval=poll_interval)
    try:
        result = test.run()
        result.update(input_authorization=binding, lifecycle_result_sha256=plan["lifecycle_result"]["sha256"],
                      expected_pid=plan["expected_pid"], expected_script_sha256=plan["expected_script_sha256"], paired_generation=plan["paired_generation"])
        q.write_json(directory / "result.json", result)
        return result
    except Exception as exc:
        old=directory/"terminal.json"
        if old.exists():
            previous=q.read_json(old)
            historical=directory/("terminal-"+q.digest(previous)+".json")
            if historical.exists():
                q.require(q.read_json(historical)==previous,"forms_evidence_changed","Prior forms report changed.")
            else:
                q.write_json(historical,previous)
        q.write_json(directory / "terminal.json", dict(schema=REPORT_SCHEMA, state="blocked", reason=getattr(exc, "reason", "forms_unverified"),
            detail=str(exc)[:1000], plan_sha256=q.digest(plan), state_snapshot=test.state,
            input_replayed=False, replacement_sim_created=False, saving_attempted=False, exits_attempted=False))
        raise


def switches_plan(root, lifecycle_target, owner_receipt, peer_probe, switches, *, native_snapshots=False):
    """Build a reviewable plan from exact current-boot private read receipts only."""
    root = q.plain(Path(root), directory=True)
    result = q.plain(root / "lifecycle/result.json")
    target_path, receipt_path = q.plain(Path(lifecycle_target)), q.plain(Path(owner_receipt))
    data = q.success(q.read_json(receipt_path))
    rows = data.get("forms", {})
    plan = dict(schema=SWITCH_SCHEMA,
        lifecycle_result=dict(path=str(result), sha256=q.sha(result)),
        lifecycle_target=dict(path=str(target_path), sha256=q.sha(target_path)),
        expected_pid=data.get("runtime", {}).get("pid"),
        expected_script_sha256=data.get("runtime", {}).get("script_sha256"),
        paired_generation=data.get("runtime", {}).get("generation"), peer_probe=deepcopy(peer_probe),
        memberships=[], switches=list(switches), existing_sim=dict(sim_id=data.get("target", {}).get("sim_id"),
            owner_receipt=dict(path=str(receipt_path), sha256=q.sha(receipt_path)), appearances={
                flag:dict(appearance_sha256=row.get("appearance", {}).get("appearance_sha256"),
                    field_sha256=row.get("appearance", {}).get("field_sha256"), content_revision=row.get("content_revision"))
                for flag, row in rows.items()}))
    q.require(type(native_snapshots) is bool, "invalid_forms_plan", "Specify native snapshots explicitly.")
    if native_snapshots:
        plan["snapshot_mode"] = "native-one-request"
    bind_lifecycle(root, plan)
    return plan


def main(argv=None):
    """Generate a switches-only review plan; never construct a runtime client."""
    import argparse
    import json
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--lifecycle-target", type=Path, required=True)
    parser.add_argument("--owner-receipt", type=Path, required=True)
    parser.add_argument("--peer-form", type=int, required=True)
    parser.add_argument("--outfit-index", type=int, required=True)
    parser.add_argument("--part-index", type=int, required=True)
    parser.add_argument("--switch", action="append", choices=tuple(KINDS), required=True)
    parser.add_argument("--native-snapshots", action="store_true",
                        help="Capture all native wrappers on one paused game-thread call per boundary.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    plan = switches_plan(args.root, args.lifecycle_target, args.owner_receipt,
        dict(form=args.peer_form, outfit_index=args.outfit_index, part_index=args.part_index), args.switch,
        native_snapshots=args.native_snapshots)
    output = args.output.absolute()
    q.require(output.parent == args.root.absolute() and not output.exists(), "forms_plan_output_invalid",
              "Use one new plan file directly under the verified run root; no overwrite.")
    with output.open("x", encoding="utf-8") as stream:
        json.dump(plan, stream, sort_keys=True, separators=(",", ":"), allow_nan=False)
    print(json.dumps(dict(ok=True, schema=SWITCH_SCHEMA, plan_sha256=q.sha(output), game_contacted=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
