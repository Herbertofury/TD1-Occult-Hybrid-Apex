"""Optional operator-initiated lifecycle coordinator. Importing this module performs no I/O.

Only reviewed app-owned SDK operations are used. Unknown choice screens stop
with their original observations. No pointer/key, credential, desktop or UAC
operation is exposed here. Unit tests inject a client; they are not live proof.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from time import monotonic, sleep
from typing import Callable

from cli_anything.sims4 import qualify as q
from cli_anything.sims4.sdk import Client

TARGET_SCHEMA = "seatweave/lifecycle-target-1"
LIFECYCLE_SCHEMA = "seatweave/lifecycle-1"
SCOPES = {"read", "project", "preview", "live", "launch"}
SCOPED_OPERATIONS = {
    "game_status": "read", "apex_status": "read", "world_status": "read", "save_inspect": "read",
    "bridge_receipt": "read", "game_observe_launch": "preview",
    "sim_status": "read", "sim_clock": "live",
    "game_launch_plan": "read", "game_pending_launch": "read",
    "game_launch": "launch", "game_confirm_launch": "launch", "game_load": "live",
    "menu_inspect": "preview", "screen_observe": "preview", "menu_action": "live",
    "arrival_inspect": "preview", "arrival_action": "live",
}
# Deliberate extension boundary. Add a reviewed *verified-transition* game API
# here when implementing new season/map navigation; raw delivery APIs do not fit.
REVIEWED_NAVIGATION_OPERATIONS = frozenset({"game_map", "arrival_action"})
MAX_SAVE_LINKS = 32


def saved_specifications(value):
    q.require(not ("saved_slot_proof" in value and "saved_slot_chain" in value),
              "invalid_saved_slot_proof", "Use a single proof or an ordered predecessor chain, not both.")
    values = value.get("saved_slot_chain")
    if values is None:
        values = [value["saved_slot_proof"]] if "saved_slot_proof" in value else []
    q.require(isinstance(values, list) and len(values) <= MAX_SAVE_LINKS
              and ("saved_slot_chain" not in value or bool(values)),
              "invalid_saved_slot_proof", "Use one to 32 ordered, single-use save receipts.")
    for proof in values:
        q.require(isinstance(proof, dict) and set(proof) == {"receipt", "receipt_sha256"}
                  and isinstance(proof["receipt"], str) and Path(proof["receipt"]).is_absolute()
                  and isinstance(proof["receipt_sha256"], str) and re.fullmatch(r"[a-f0-9]{64}", proof["receipt_sha256"]),
                  "invalid_saved_slot_proof", "Every save link needs its exact archived receipt path and SHA-256.")
    q.require(len({proof["receipt_sha256"] for proof in values}) == len(values),
              "replayed_saved_proof", "A saved receipt cannot appear twice in one predecessor chain.")
    return [dict(proof) for proof in values]


def validate_target(value):
    required = {"schema", "profile_state_sha256", "prelaunch_inventory_sha256", "expected_game_sha256", "expected_save_sha256",
                "slot_id", "slot_name", "sim_id", "household_id", "save_guid"}
    q.require(isinstance(value, dict) and required <= set(value) <= required | {"arrival", "saved_slot_proof", "saved_slot_chain"} and value.get("schema") == TARGET_SCHEMA,
              "invalid_lifecycle_target", "Use the exact lifecycle target schema and explicit marked test-save identities.")
    for name in ("profile_state_sha256", "prelaunch_inventory_sha256", "expected_game_sha256", "expected_save_sha256"):
        q.require(isinstance(value[name], str) and re.fullmatch(r"[a-f0-9]{64}", value[name]),
                  "invalid_lifecycle_target", f"{name} must be an exact SHA-256.")
    for name in ("sim_id", "household_id", "save_guid"):
        q.require(isinstance(value[name], str) and re.fullmatch(r"[1-9][0-9]{0,19}", value[name])
                  and int(value[name]) < 2**64, "invalid_lifecycle_target", f"Preserve the exact decimal {name}.")
    q.require(type(value["slot_id"]) is int and 0 < value["slot_id"] < 0xffffffff,
              "invalid_lifecycle_target", "Select one existing normal test slot.")
    q.require(isinstance(value["slot_name"], str) and bool(value["slot_name"].strip())
              and 0 < len(value["slot_name"]) <= 160 and "\0" not in value["slot_name"],
              "invalid_lifecycle_target", "Supply the exact native title of the inventory-bound disposable save.")
    if "arrival" in value:
        arrival = value["arrival"]
        q.require(isinstance(arrival, dict) and set(arrival) == {"expected_household_name", "season", "world"}
                  and isinstance(arrival["expected_household_name"], str)
                  and 0 < len(arrival["expected_household_name"]) <= 128
                  and arrival["season"] == "spring" and arrival["world"] == "Oasis Springs",
                  "invalid_arrival_policy", "The reviewed arrival route needs an exact household name, explicit spring and Oasis Springs.")
    saved_specifications(value)
    return dict(value)


def inventory_entry(inventory, target):
    name = f"saves/Slot_{target['slot_id']:08x}.save"
    row = inventory.get(name) if isinstance(inventory, dict) else None
    q.require(isinstance(row, dict) and isinstance(row.get("sha256"), str) and re.fullmatch(r"[a-f0-9]{64}", row["sha256"])
              and (row["sha256"] == target["expected_save_sha256"] or bool(saved_specifications(target)))
              and type(row.get("bytes")) is int and row["bytes"] > 0,
              "save_not_in_prelaunch_inventory", "The selected save digest/size is not in the bound prelaunch inventory.")
    return row


def normal_binding(source, journal):
    """Same path-only binding as Context.bind, without opening a live service."""
    paths = {key: Path(source[key]) if source.get(key) else None for key in ("workspace", "scratch", "state", "game")}
    paths.update(profile=Path(journal["profile"]), original=Path(journal["protected_original"]),
                 tray=Path(journal["profile"]) / "Tray")
    return hashlib.sha256(json.dumps({key: str(paths[key]) for key in
        ("workspace", "scratch", "state", "profile", "original", "game", "tray")}, sort_keys=True).encode()).hexdigest()


def pinned_json(path, expected_sha, *, maximum=16 * 1024 * 1024):
    path = q.plain(path)
    before = path.stat()
    q.require(before.st_nlink == 1 and 0 < before.st_size <= maximum,
              "saved_proof_changed", "A retained receipt/proof is empty, shared or oversized.")
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    after = path.stat()
    identity = lambda item: (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns, item.st_nlink)
    q.require(identity(before) == identity(after) and hashlib.sha256(raw).hexdigest() == expected_sha,
              "saved_proof_changed", "Retained save evidence changed during its bounded hash read.")
    return q.strict_json(raw)


def receipt_time(value):
    q.require(isinstance(value, str), "saved_journal_mismatch", "Save receipts require durable backend timestamps.")
    parsed = datetime.fromisoformat(value)
    q.require(parsed.tzinfo is not None, "saved_journal_mismatch", "Save receipt timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def verified_save_step(source, journal, target, baseline, specification, *, expected_after=None):
    """Read only: hash-pinned envelope, independent normal journal, native proof."""
    scratch = q.plain(Path(source["scratch"]), directory=True)
    receipt_file = q.plain(Path(specification["receipt"]))
    q.require(scratch in receipt_file.parents and receipt_file.stat().st_size <= 16 * 1024 * 1024
              and q.sha(receipt_file) == specification["receipt_sha256"],
              "saved_receipt_changed", "Save receipt must be exact and below the normal configured scratch.")
    envelope = pinned_json(receipt_file, specification["receipt_sha256"])
    data = envelope.get("result", {})
    operation = envelope.get("operation")
    q.require(envelope.get("protocol") == "sims4/1" and operation in {"game_save", "game_save_exit"}
              and envelope.get("ok") is True and envelope.get("state") == "completed" and data.get("ok") is True
              and data.get("save_completed_file_verified") is True and data.get("native_target_slot_verified") is True,
              "saved_operation_unverified", "Only an independently completed exact native save can authorize a changed file.")
    q.require(re.fullmatch(r"[a-f0-9]{32}", str(data.get("proof_id", "")))
              and re.fullmatch(r"[a-f0-9]{64}", str(data.get("proof_sha256", ""))),
              "saved_proof_missing", "The successful save must retain its exact native proof ID/hash.")
    database = q.plain(scratch / "bridge-v1.sqlite")
    q.require(database.stat().st_nlink == 1, "saved_journal_invalid", "The normal receipt journal is shared.")
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        q.require(db.execute("pragma application_id").fetchone()[0] == 0x534D3401,
                  "saved_journal_invalid", "This is not the normal Sims receipt journal.")
        row = db.execute("select operation,phase,response,started,finished from requests where binding=? and uid=?",
                         (normal_binding(source, journal), envelope.get("dispatch_id"))).fetchone()
    original_envelope = {key: value for key, value in envelope.items() if key != "replayed"}
    q.require(row is not None and row[0] == operation and row[1] == "completed" and row[2]
              and q.digest(q.strict_json(row[2])) == q.digest(original_envelope),
              "saved_journal_mismatch", "The normal bound journal does not independently confirm this exact successful receipt.")
    q.require(receipt_time(row[3]) <= receipt_time(row[4]), "saved_journal_mismatch", "Backend save timestamps are reversed.")
    proof_file = q.plain(scratch / (data["proof_id"] + ".json"))
    q.require(proof_file.stat().st_size <= 16 * 1024 * 1024 and q.sha(proof_file) == data["proof_sha256"],
              "saved_proof_changed", "The native save proof changed.")
    proof = pinned_json(proof_file, data["proof_sha256"])
    identity = proof.get("identity", {})
    q.require(proof.get("schema") == 1 and proof.get("ok") is True and proof.get("save_completed_file_verified") is True
              and identity.get("test_token") == journal["token"]
              and (identity.get("profile") is None or Path(identity["profile"]) == Path(journal["profile"]))
              and data.get("recovery_sha256") == baseline["sha256"],
              "saved_proof_binding_mismatch", "Save proof does not continue the original inventoried disposable file.")
    name = f"Slot_{target['slot_id']:08x}.save"
    ids = {key: target[key] for key in ("sim_id", "household_id", "save_guid")}
    if operation == "game_save":
        requested = proof.get("target", {})
        q.require(proof.get("operation") == "explicit-existing-disposable-save" and proof.get("finalized") is True
                  and proof.get("save_submitted") is True and proof.get("native_target_slot_verified") is True
                  and proof.get("crash_clear_verified") is True
                  and all(requested.get(key) == value for key, value in ids.items())
                  and requested.get("slot_id") == target["slot_id"] and requested.get("slot_name") == target["slot_name"]
                  and requested.get("expected_save_sha256") == baseline["sha256"],
                  "saved_proof_binding_mismatch", "Native save target/identity or completion is not exact.")
        before, after = proof.get("target_before", {}), proof.get("target_after", {})
        native = proof.get("native_after", {})
        q.require(native.get("ok") is True and native.get("zone_running") is True
                  and native.get("request_state") == "completed"
                  and native.get("save_slot") == target["slot_id"] and native.get("save_guid") == target["save_guid"]
                  and native.get("household_id") == target["household_id"] and native.get("sim", {}).get("id") == target["sim_id"]
                  and native.get("sim", {}).get("instanced") is True,
                  "saved_proof_binding_mismatch", "Post-save native identities differ.")
    else:
        changed = proof.get("rewritten_normal_slots", {})
        q.require(proof.get("operation") == "normal-save-and-exit" and proof.get("normal_exit_verified") is True
                  and proof.get("game_exit_verified") is True and proof.get("save_and_exit_input_accepted") is True
                  and data.get("game_exit_verified") is True
                  and all(proof.get("requested_" + key) == value for key, value in ids.items())
                  and set(changed) == {name}
                  and all(key == name or value == proof.get("after_saves", {}).get(key)
                          for key, value in proof.get("before_saves", {}).items()),
                  "saved_proof_binding_mismatch", "Save-and-exit must identify the same target and only one changed normal slot.")
        before, after = proof.get("before_saves", {}).get(name, {}), changed[name]
        q.require(data.get("updated_save_sha256") == after.get("sha256"),
                  "saved_proof_binding_mismatch", "Save-and-exit updated digest differs.")
    q.require(before.get("sha256") == baseline["sha256"] and before.get("bytes") == baseline["bytes"]
              and isinstance(after.get("sha256"), str) and re.fullmatch(r"[a-f0-9]{64}", after["sha256"])
              and (expected_after is None or after["sha256"] == expected_after)
              and after["sha256"] != baseline["sha256"] and type(after.get("bytes")) is int and after["bytes"] > 0,
              "saved_proof_binding_mismatch", "The proof does not link the immutable baseline to this exact new file.")
    return dict(sha256=after["sha256"], bytes=after["bytes"], operation=operation,
        receipt=specification["receipt"], receipt_sha256=specification["receipt_sha256"],
        proof_id=data["proof_id"], proof_sha256=data["proof_sha256"],
        baseline_sha256=baseline["sha256"], baseline_bytes=baseline["bytes"], dispatch_id=envelope["dispatch_id"],
        request_started=row[3], request_finished=row[4])


def verified_saved_slot(source, journal, target, baseline):
    """Bounded baseline-to-current chain; this function never executes saves."""
    specifications = saved_specifications(target)
    q.require(specifications, "saved_proof_missing", "A changed save needs its predecessor receipts.")
    previous, links, proof_ids, dispatch_ids, digests = baseline, [], set(), set(), {baseline["sha256"]}
    for specification in specifications:
        link = verified_save_step(source, journal, target, previous, specification)
        q.require(link["proof_id"] not in proof_ids and link["dispatch_id"] not in dispatch_ids
                  and link["sha256"] not in digests,
                  "replayed_saved_proof", "A save proof, dispatch or predecessor digest was replayed or cycled.")
        if links:
            q.require(receipt_time(links[-1]["request_finished"]) <= receipt_time(link["request_started"]),
                      "saved_chain_time_mismatch", "A successor save precedes or overlaps its recorded predecessor.")
        links.append(link)
        proof_ids.add(link["proof_id"])
        dispatch_ids.add(link["dispatch_id"])
        digests.add(link["sha256"])
        previous = link
    q.require(previous["sha256"] == target["expected_save_sha256"],
              "saved_chain_head_mismatch", "The chain does not end at the exact planned save digest.")
    return dict(previous, baseline_sha256=baseline["sha256"], chain_length=len(links),
                links=links, chain_sha256=q.digest(links))


def archive_backend_receipt(directory, envelope):
    """Content-addressed archive of an already completed backend response."""
    directory.mkdir(exist_ok=True)
    q.plain(directory, directory=True)
    raw = json.dumps(envelope, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode()
    sha = hashlib.sha256(raw).hexdigest()
    path = directory / ("save-" + sha + ".json")
    if not path.exists():
        with path.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            import os
            os.fsync(stream.fileno())
    pinned_json(path, sha)
    return dict(receipt=str(path), receipt_sha256=sha)


def next_saved_plan(root, source, seed):
    """No client, game or active-profile reads: extend only verified metadata."""
    seed = validate_target(seed)
    state = q.plain(Path(source["state"]))
    journal = q.read_json(state)
    q.require(journal.get("schema") == 2 and journal.get("mode") == "reusable-test-only"
              and journal.get("phase") == "active" and isinstance(journal.get("token"), str)
              and re.fullmatch(r"[a-f0-9]{32}", journal["token"]),
              "marked_profile_not_ready", "Plan extension requires the active reusable authorization metadata.")
    inventory_path = q.plain(state.parent / "prelaunch-inventory.json")
    q.require(q.sha(inventory_path) == seed["prelaunch_inventory_sha256"],
              "prelaunch_inventory_changed", "The original inventory is immutable; it cannot be rebased to a later save.")
    baseline = inventory_entry(q.read_json(inventory_path), seed)
    prefix = saved_specifications(seed)
    verified = verified_saved_slot(source, journal, seed, baseline) if prefix else None
    links = list(verified["links"]) if verified else []
    head = verified or baseline
    q.require(head["sha256"] == seed["expected_save_sha256"], "saved_chain_head_mismatch", "The seed is not at its verified head.")
    scratch = q.plain(Path(source["scratch"]), directory=True)
    archive = scratch / "qualified-save-receipts"
    for protected in (Path(journal["profile"]), Path(journal["protected_original"]),
                      Path(source["game"]) if source.get("game") else None):
        q.require(protected is None or (protected.is_absolute() and scratch != protected
                  and protected not in scratch.parents and scratch not in protected.parents),
                  "saved_archive_scope_invalid", "Receipt archives must be separate from game and profile roots.")
    database = q.plain(scratch / "bridge-v1.sqlite")
    q.require(database.stat().st_nlink == 1, "saved_journal_invalid", "The backend journal is shared.")
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        q.require(db.execute("pragma application_id").fetchone()[0] == 0x534D3401,
                  "saved_journal_invalid", "This is not the normal Sims receipt journal.")
        rows = db.execute("select uid,operation,phase,response from requests where binding=? and operation in ('game_save','game_save_exit') order by uid limit 513",
                          (normal_binding(source, journal),)).fetchall()
    q.require(len(rows) <= 512, "saved_receipt_inventory_bound", "More than 512 candidate backend receipts require a narrower reviewed history.")
    candidates = []
    unvalidated = []
    for uid, operation, phase, raw in rows:
        if not raw:
            unvalidated.append(dict(dispatch_id=uid, before=None, phase=phase))
            continue
        envelope = q.strict_json(raw)
        before = envelope.get("result", {}).get("recovery_sha256")
        if phase != "completed" or envelope.get("ok") is not True or envelope.get("state") != "completed":
            unvalidated.append(dict(dispatch_id=uid, before=before, phase=phase))
            continue
        q.require(envelope.get("dispatch_id") == uid and envelope.get("operation") == operation,
                  "saved_journal_mismatch", "A completed backend response differs from its row identity.")
        candidates.append((before, envelope))
    proof_ids = {link["proof_id"] for link in links}
    dispatch_ids = {link["dispatch_id"] for link in links}
    digests = {baseline["sha256"], *(link["sha256"] for link in links)}
    added = 0
    while True:
        options = [(before, envelope) for before, envelope in candidates if before == head["sha256"]]
        if not options:
            break
        q.require(len(links) < MAX_SAVE_LINKS, "saved_chain_too_long", "The next saved predecessor would exceed 32 links.")
        successors = []
        for _, envelope in options:
            specification = archive_backend_receipt(archive, envelope)
            link = verified_save_step(source, journal, seed, head, specification)
            q.require(link["proof_id"] not in proof_ids and link["dispatch_id"] not in dispatch_ids
                      and link["sha256"] not in digests, "replayed_saved_proof", "A discovered save repeats an existing proof, dispatch or digest.")
            if links:
                q.require(receipt_time(links[-1]["request_finished"]) <= receipt_time(link["request_started"]),
                          "saved_chain_time_mismatch", "A discovered successor is older than its predecessor.")
            successors.append((specification, link))
        q.require(len(successors) == 1, "ambiguous_saved_successors", "More than one verified save branches from the same head; no newest-timestamp guess is permitted.")
        specification, head = successors[0]
        prefix.append(specification)
        links.append(head)
        proof_ids.add(head["proof_id"])
        dispatch_ids.add(head["dispatch_id"])
        digests.add(head["sha256"])
        added += 1
    q.require(not any(row["before"] in (None, head["sha256"]) for row in unvalidated),
              "unvalidated_saved_head", "An unresolved/unvalidated backend save may affect the selected head; no plan is inferred.")
    q.require(added > 0, "no_new_verified_save", "No new, uniquely linked completed save is available after the seed.")
    plan = dict(seed, expected_save_sha256=head["sha256"], profile_state_sha256=q.sha(state))
    plan.pop("saved_slot_proof", None)
    plan["saved_slot_chain"] = prefix
    validate_target(plan)
    final = verified_saved_slot(source, journal, plan, baseline)
    target_file = root / "next-lifecycle-target.json"
    q.require(not (root / "lifecycle/state.json").exists(), "fresh_lifecycle_run_required", "Do not retarget an existing lifecycle's single-use intents.")
    if target_file.exists():
        q.require(q.read_json(target_file) == plan, "next_plan_already_exists", "A different proposal already exists; use the new qualification run.")
    q.write_json(target_file, plan)
    report = dict(schema=LIFECYCLE_SCHEMA, state="planned", backend_contacted=False, backend_api_contacted=False,
        backend_metadata_read=True, game_contacted=False,
        active_profile_read=False, actions_dispatched=0, save_grants_added=False,
        target_file=str(target_file), target_sha256=q.digest(plan), chain_length=final["chain_length"],
        links_added=added, chain_sha256=final["chain_sha256"], current_file_validation_pending=True,
        profile_marker_validation_pending=True, player_release_qualified=False)
    q.write_json(root / "next-lifecycle-plan.json", report)
    return report


def verify_bound_inventory(source, target):
    """Read-only binding checks; never rename/copy/modify a profile or original."""
    state = q.plain(Path(source["state"]))
    q.require(q.sha(state) == target["profile_state_sha256"], "marked_profile_changed", "The disposable-profile journal changed.")
    journal = q.read_json(state)
    q.require(journal.get("schema") == 2 and journal.get("mode") == "reusable-test-only"
              and journal.get("phase") == "active", "marked_profile_not_ready", "Use the active reusable disposable-profile journal.")
    profile = q.plain(Path(journal["profile"]), directory=True)
    original = q.plain(Path(journal["protected_original"]), directory=True)
    q.require(profile != original and original not in profile.parents and profile not in original.parents,
              "profile_roots_not_separate", "Disposable and protected original roots must be independent.")
    marker = q.read_json(profile / ".apex-disposable-profile.json")
    q.require(isinstance(journal.get("token"), str) and re.fullmatch(r"[a-f0-9]{32}", journal["token"])
              and marker.get("token") == journal["token"] and marker.get("disposable") is True
              and marker.get("validation_safety") is True, "profile_marker_mismatch", "The disposable marker does not match its journal.")
    inventory_path = q.plain(state.parent / "prelaunch-inventory.json")
    q.require(q.sha(inventory_path) == target["prelaunch_inventory_sha256"], "prelaunch_inventory_changed", "The reviewed prelaunch inventory changed.")
    row = inventory_entry(q.read_json(inventory_path), target)
    saved_chain = verified_saved_slot(source, journal, target, row) if saved_specifications(target) else None
    expected = saved_chain or row
    save_root = q.plain(profile / "saves", directory=True)
    original_save_root = original / "saves"
    q.require(original not in save_root.parents and save_root != original_save_root
              and original_save_root not in save_root.parents and save_root not in original_save_root.parents,
              "profile_roots_not_separate", "The selected save root overlaps the protected original.")
    selected = q.plain(save_root / f"Slot_{target['slot_id']:08x}.save")
    info = selected.stat()
    q.require(info.st_nlink == 1 and info.st_size == expected["bytes"] and q.sha(selected) == expected["sha256"],
              "inventoried_save_changed", "The private disposable save no longer matches its prelaunch inventory.")
    original_file = original_save_root / selected.name
    if original_file.exists():
        other = q.plain(original_file).stat()
        q.require((info.st_dev, info.st_ino) != (other.st_dev, other.st_ino),
                  "shared_original_save_identity", "The disposable save shares its original file identity.")
    return dict(profile_marker_verified=True, original_save_roots_separate=True,
        prelaunch_inventory_sha256=target["prelaunch_inventory_sha256"], selected_save_sha256=expected["sha256"],
        immutable_baseline_save_sha256=row["sha256"], saved_slot_proof_chain=saved_chain, private_save_identity=True)


def status_data(response):
    """Parse the actual SDK envelope; never promote a refusal or nested live reply."""
    data = response.get("result")
    return data if (response.get("ok") is True and response.get("state") == "completed"
        and isinstance(data, dict) and type(data.get("isolated")) is bool
        and type(data.get("script_connected")) is bool) else None


def registered_pid(response):
    data = response.get("result", {})
    if data.get("launched") is not True:
        return None
    observation = data.get("observation", {})
    pid = data.get("pid") or (observation.get("pid") if observation.get("process_started") is True else None)
    return pid if type(pid) is int and 0 < pid < 2**32 else None


def arrival_resolution(actions, target, game, world, snapshot):
    """Link a pending load to authoritative arrival; never edit either receipt."""
    load = actions.get("load-target", {})
    arrival = actions.get("arrival-play-household", {})
    first, last = load.get("response", {}), arrival.get("response", {})
    pending, reached = first.get("result", {}), last.get("result", {})
    bound = reached.get("target", {})
    if (load.get("response_sha256") != q.digest(first) or arrival.get("response_sha256") != q.digest(last)
            or pending.get("outcome") != "pending-arrival-navigation" or pending.get("navigation_pending") is not True
            or last.get("ok") is not True or last.get("state") != "completed" or reached.get("ok") is not True
            or reached.get("native_live_verified") is not True or reached.get("native_slot_verified") is not True
            or reached.get("ui_transition_verified") is not True or reached.get("input_replay_attempted") is True):
        return None
    args = load.get("arguments", {})
    fields = ("slot_id", "household_id", "save_guid", "expected_save_sha256")
    if (any(args.get(key) != target[key] or bound.get(key) != target[key] for key in fields)
            or args.get("sim_id") != target["sim_id"] or args.get("slot_name") != target["slot_name"]
            or bound.get("expected_pid") != game.get("pid") or args.get("pid") != game.get("pid")
            or bound.get("load_proof_id") != pending.get("proof_id")
            or bound.get("load_proof_sha256") != pending.get("proof_sha256")
            or not re.fullmatch(r"[a-f0-9]{32}", str(pending.get("proof_id", "")))
            or not re.fullmatch(r"[a-f0-9]{64}", str(pending.get("proof_sha256", "")))):
        return None
    live = reached.get("live", {})
    if (live.get("save_slot") != target["slot_id"] or live.get("save_guid") != target["save_guid"]
            or live.get("household_id") != target["household_id"] or live.get("zone_running") is not True
            or world.get("save_slot") != target["slot_id"] or world.get("save_guid") != target["save_guid"]
            or world.get("household_id") != target["household_id"] or world.get("active_sim_id") != target["sim_id"]
            or world.get("owner_thread_verified") is not True or world.get("request_state") != "completed"
            or snapshot.get("sim", {}).get("id") != target["sim_id"] or snapshot.get("sim", {}).get("instanced") is not True
            or snapshot.get("save_slot") != target["slot_id"] or snapshot.get("save_guid") != target["save_guid"]
            or snapshot.get("household_id") != target["household_id"] or snapshot.get("request_state") != "completed"):
        return None
    return dict(action="load-target", original_receipt_state=first.get("state"),
        original_outcome=pending["outcome"], original_operation_still_pending=True,
        resolution="exact-native-arrival-and-fresh-owner-readback", load_proof_id=pending["proof_id"],
        load_proof_sha256=pending["proof_sha256"], original_response_sha256=q.digest(first),
        arrival_response_sha256=q.digest(last), world_status_sha256=q.digest(world), sim_status_sha256=q.digest(snapshot),
        slot_id=target["slot_id"], sim_id=target["sim_id"], household_id=target["household_id"], save_guid=target["save_guid"],
        pid=game["pid"], original_receipts_modified=False)


def launch_attribution(response, state, game, source):
    """Check the observer's explicit EA attribution, including process identity."""
    data = response.get("result", {})
    evidence = data.get("ea_attribution", {})
    client = evidence.get("ea_client", {}) if isinstance(evidence, dict) else {}
    created = data.get("creation_filetime")
    stamp = evidence.get("timestamp_ns") if isinstance(evidence, dict) else None
    outcome = "matched-late-retail-start" if source == "RTP" else "independent-retail-client-start"
    return (response.get("ok") is True and response.get("state") == "completed" and data.get("ok") is True
            and data.get("process_observed") is True and data.get("launched") is (source == "RTP")
            and (source != "Client" or data.get("prior_handoff_succeeded") is False)
            and type(data.get("pid")) is int and data["pid"] == game.get("pid")
            and data.get("previous_sha256") == state.get("late_launch_expected_prior_sha256")
            and bool(re.fullmatch(r"[a-f0-9]{64}", str(data.get("previous_sha256", ""))))
            and data.get("launch_resubmitted") is False and data.get("windows_uac_automated") is False
            and data.get("outcome") == outcome and isinstance(evidence, dict) and evidence.get("source") == source
            and bool(re.fullmatch(r"[a-f0-9]{64}", str(evidence.get("record_sha256", ""))))
            and isinstance(client, dict) and type(client.get("pid")) is int and 0 < client["pid"] <= 0xffffffff
            and type(client.get("session_id")) is int and client["session_id"] >= 0
            and type(client.get("creation_time")) is int and type(created) is int and type(stamp) is int
            and 0 < (client["creation_time"] - 116444736000000000) * 100 <= stamp
            <= (created - 116444736000000000) * 100)


def launch_resolution(actions, state, game):
    chain = state.get("launch_resolution", {})
    original = actions.get("launch", {}).get("response", {})
    observed = actions.get("observe-late-launch", {}).get("response", {})
    data = observed.get("result", {})
    if (original.get("ok") is not False or not launch_attribution(observed, state, game, "RTP")
            or chain.get("pid") != game.get("pid")
            or chain.get("action") != "launch" or chain.get("resolution") != "verified-late-registered-process"
            or chain.get("prior_handoff_sha256") != data.get("previous_sha256")
            or chain.get("original_response_sha256") != q.digest(original)
            or actions.get("launch", {}).get("response_sha256") != q.digest(original)
            or chain.get("observer_response_sha256") != q.digest(observed)
            or actions.get("observe-late-launch", {}).get("response_sha256") != q.digest(observed)):
        return None
    return dict(chain)


def independent_attachment(actions, state, game):
    chain = state.get("independent_attachment", {})
    action = chain.get("observation_action")
    if action not in {"observe-late-launch", "observe-independent-runtime"}:
        return None
    observed = actions.get(action, {})
    original = actions.get("launch", {})
    response, failed = observed.get("response", {}), original.get("response", {})
    data = response.get("result", {})
    if (failed.get("ok") is not False or not launch_attribution(response, state, game, "Client") or
            chain.get("pid") != game.get("pid") or chain.get("prior_handoff_succeeded") is not False or
            chain.get("prior_handoff_sha256") != data.get("previous_sha256") or
            chain.get("original_response_sha256") != q.digest(failed) or original.get("response_sha256") != q.digest(failed)
            or chain.get("observer_response_sha256") != q.digest(response) or observed.get("response_sha256") != q.digest(response)):
        return None
    return dict(chain)


def normalized_arguments(description, arguments):
    values = dict(arguments)
    for key, field in description.get("inputSchema", {}).get("properties", {}).items():
        if key not in values and "default" in field:
            values[key] = field["default"]
    return values


def request_fingerprint(arguments):
    # Service.call's durable fingerprint, including defaulted named arguments.
    return hashlib.sha256(json.dumps(arguments, sort_keys=True, allow_nan=False,
        separators=(",", ":")).encode()).hexdigest()


def verified_operator_permissions(client):
    description = client.describe("bridge_status")
    granted = description.get("scopes")
    q.require(isinstance(granted, list) and set(granted) == SCOPES,
              "operator_scope_mismatch", "The lifecycle client must retain exactly the approved narrowed scopes, without Save/Exit grants.")
    return dict(verified=True, granted_scopes=sorted(granted), scope_source="bound-sdk-contract",
                save_granted=False, exit_granted=False, additional_human_confirmation_required=False)


def verified_transition(response):
    """Delivery alone, including a completed native input UUID, is not a transition."""
    data = response.get("result", {})
    return (response.get("ok") is True and response.get("state") == "completed"
            and data.get("ok") is True
            and (data.get("ui_transition_verified") is True or data.get("native_live_verified") is True
                 or (data.get("map_verified") is True and data.get("selected_household_verified") is True)))


def choice_kind(menu, screen):
    """Labels only annotate a terminal report; they never select an action."""
    if menu.get("blocked_labels") or screen.get("blocked"):
        return "blocked-choice"
    labels = {" ".join(row.get("text", "").casefold().split()) for row in screen.get("lines", [])}
    if "select a season to play in!" in labels:
        return "season-choice"
    return "unfamiliar-choice"


@dataclass(frozen=True)
class NavigationDecision:
    """An integration hook chooses an already reviewed high-level game operation."""
    key: str
    operation: str
    arguments: dict


# Integrators register a pure resolver receiving the exact terminal context.
# Nothing is imported from a caller-supplied module or evaluated from JSON.
NAVIGATION_EXTENSIONS: dict[str, Callable[[dict, dict], NavigationDecision | None]] = {}


def register_navigation_extension(kind, resolver):
    q.require(kind in {"season-choice", "unfamiliar-choice"} and callable(resolver),
              "invalid_navigation_extension", "Register a reviewed, typed choice resolver in code.")
    NAVIGATION_EXTENSIONS[kind] = resolver


def lifecycle_plan(target):
    target = validate_target(target)
    return dict(schema=LIFECYCLE_SCHEMA, state="planned", target_sha256=q.digest(target),
        operator_initiation_required=True, backend_contacted=False, actions_dispatched=0,
        launch=dict(operation="game_launch", confirm_ea=True, repeats=0),
        pending_confirmation="game_pending_launch then game_confirm_launch with its exact revision only",
        navigation="fresh menu_inspect; verified dismiss-promotion only; exact marked game_load once",
        final_readback=["game_status", "world_status", "sim_status", "sim_clock(speed=0) only if needed", "world_status", "sim_status"],
        startup_polling="bounded observation-only polling; no launch, confirmation or input retries",
        unknown_choices="terminal evidence; reviewed extension required",
        desktop_input=False, credential_input=False, windows_uac_input=False,
        sim_data_edits=False, pause_proven_target_once=True, save_commands=False, exit_commands=False, player_release_qualified=False)


class Lifecycle:
    def __init__(self, root, client, target, run_id, *, extensions=None, startup_timeout=180, poll_interval=2,
                 clock=monotonic, sleeper=sleep, handoff_reader=None, input_authorization=None,
                 backend_receipt_reader=None, operator_permissions=None):
        self.root, self.client, self.target = root, client, validate_target(target)
        self.extensions = NAVIGATION_EXTENSIONS if extensions is None else extensions
        q.require(0 <= startup_timeout <= 600 and 0 <= poll_interval <= 10
                  and (startup_timeout == 0 or poll_interval >= .25),
                  "invalid_poll_budget", "Use bounded startup 0–600 seconds and polling 0–10 seconds.")
        self.startup_timeout, self.poll_interval = startup_timeout, poll_interval
        self.clock, self.sleeper = clock, sleeper
        self.handoff_reader = handoff_reader
        self.input_authorization = input_authorization
        self.backend_receipt_reader = backend_receipt_reader
        self.operator_permissions = operator_permissions
        self.steps = q.Receipts(root / "steps", run_id)
        self.file = root / "state.json"
        self.state = q.read_json(self.file) if self.file.exists() else dict(
            schema=LIFECYCLE_SCHEMA, target_sha256=q.digest(target), observations=0, actions={}, campaigns=[])
        q.require(self.state["target_sha256"] == q.digest(target), "lifecycle_target_changed", "Resume the same exact target; no retargeting of old action IDs.")
        self.latest = {}

    def persist(self):
        q.write_json(self.file, self.state)

    def terminal(self, reason, detail, **extra):
        report = dict(schema=LIFECYCLE_SCHEMA, state="blocked", reason=reason, detail=detail,
            target_sha256=self.state["target_sha256"], observations=self.latest,
            actions=self.state["actions"], player_release_qualified=False, **extra)
        self.archive_terminal()
        q.write_json(self.root / "terminal.json", report)
        self.archive_terminal()
        raise q.Blocked(reason, detail + " Inspect lifecycle/terminal.json; no action was retried.")

    def archive_terminal(self):
        latest = self.root / "terminal.json"
        if not latest.exists():
            return None
        report = q.read_json(latest)
        q.require(report.get("schema") == LIFECYCLE_SCHEMA and report.get("target_sha256") == self.state["target_sha256"],
                  "receipt_changed", "A terminal report has the wrong target or schema.")
        directory = self.root / "terminals"
        directory.mkdir(exist_ok=True)
        q.plain(directory, directory=True)
        key = q.digest(report)
        retained = directory / (key + ".json")
        if retained.exists():
            q.require(q.digest(q.read_json(retained)) == key, "receipt_changed", "An archived terminal report changed.")
        else:
            q.write_json(retained, report)
        return dict(path=str(retained), report_sha256=key, reason=report.get("reason"))

    def operation_job(self, name, operation, args):
        try:
            description = self.client.describe(operation)["operations"][0]
        except (ValueError, KeyError, IndexError) as exc:
            raise q.Blocked("lifecycle_contract_changed", f"The configured bridge must register {operation} before this lifecycle stage.") from exc
        wanted = SCOPED_OPERATIONS.get(operation, "live" if operation in REVIEWED_NAVIGATION_OPERATIONS else None)
        q.require(wanted is not None and description["scope"] == wanted,
                  "lifecycle_contract_changed", "The requested lifecycle operation is outside its reviewed scope.")
        item = q.job(self.state["target_sha256"], name, operation, args,
                     write=wanted != "read", seat="lifecycle-game-owner")
        return item

    def backend_receipt(self, item):
        """Read only the exact intended leaf from this client's bound journal."""
        if self.backend_receipt_reader is not None:
            return self.backend_receipt_reader(item)
        api = getattr(self.client, "_api", None)
        if api is None:
            return None
        path = Path(api.journal.path)
        if not path.exists():
            return None
        path = q.plain(path)
        q.require(path.parent == q.plain(Path(api.ctx.scratch), directory=True) and path.stat().st_nlink == 1,
                  "recovery_journal_untrusted", "Recovery must use this exact private SDK journal.")
        try:
            with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
                q.require(db.execute("pragma application_id").fetchone()[0] == 0x534D3401,
                          "recovery_journal_untrusted", "The recovery journal application identity changed.")
                row = db.execute("select operation,fingerprint,phase,response,started,finished from requests where binding=? and uid=?",
                                 (api.ctx.binding, item["id"])).fetchone()
        except sqlite3.OperationalError:
            return None  # A bounded read-only poll may observe a journal being committed.
        if row is None:
            return None
        return dict(operation=row[0], fingerprint=row[1], phase=row[2],
                    response=q.strict_json(row[3]) if row[3] is not None else None, started=row[4], finished=row[5])

    def recover_leaf(self, name, item):
        description = self.client.describe(item["operation"])["operations"][0]
        expected_fingerprint = request_fingerprint(normalized_arguments(description, item["arguments"]))
        def observe():
            row = self.backend_receipt(item)
            if row is None:
                return None
            q.require(row.get("operation") == item["operation"]
                      and row.get("fingerprint") == expected_fingerprint,
                      "recovery_request_changed", "The backend leaf does not match the frozen operation/arguments.")
            response = row.get("response")
            if not isinstance(response, dict) or row.get("phase") == "submitted" or not row.get("finished"):
                return None
            q.require(response.get("protocol") == "sims4/1" and response.get("operation") == item["operation"]
                      and response.get("dispatch_id") == item["id"] and response.get("state") == row.get("phase")
                      and type(response.get("ok")) is bool,
                      "recovery_receipt_mismatch", "The completed leaf receipt has the wrong protocol, operation or ID.")
            try:
                ordered = receipt_time(row.get("started")) <= receipt_time(row["finished"])
            except (q.Blocked, ValueError, TypeError) as exc:
                raise q.Blocked("recovery_receipt_mismatch", "Recovered backend timestamps are not valid durable receipt times.") from exc
            q.require(ordered, "recovery_receipt_mismatch", "Recovered backend timestamps are reversed.")
            return row
        row = self.poll(observe, lambda value: value is not None, "prior_navigation_unresolved",
            "The bounded read-only recovery found no completed exact backend receipt; the input will not be sent again.")
        response = row["response"]
        outer = self.steps.root / (name + ".json")
        chain = dict(logical_step=name, resolution="exact-durable-backend-leaf", operation=item["operation"],
            dispatch_id=item["id"], request_sha256=expected_fingerprint,
            backend_phase=row["phase"], response_sha256=q.digest(response),
            started=row.get("started"), finished=row["finished"],
            original_outer_receipt_sha256=q.sha(outer) if outer.exists() else None,
            outer_receipt_preserved=True, scheduler_batch_completion_not_inferred=True, inputs_replayed=0)
        self.state.setdefault("recovery_chains", {})[name] = chain
        self.persist()
        q.write_json(self.root / "recovery-chains.json", self.state["recovery_chains"])
        return response

    def batch(self, name, operation, args):
        item = self.operation_job(name, operation, args)
        try:
            response = self.steps.call(self.client, name, "seatweave_run", dict(jobs=[item], parallelism=1),
                                       write=True, session="lifecycle")
        except q.Blocked as exc:
            if exc.reason != "prior_write_unresolved":
                raise
            return self.recover_leaf(name, item)
        data = response.get("result", {})
        rows = data.get("results", [])
        q.require(data.get("protocol") == "seatweave/operations-1" and data.get("done") is True
                  and len(rows) == 1 and rows[0].get("receipt") is not None,
                  "lifecycle_receipt_unresolved", "No complete one-action scheduler receipt was returned.")
        receipt = rows[0]["receipt"]
        q.require(q.digest(receipt) == rows[0]["result_sha256"], "scheduler_digest_mismatch", name)
        return receipt

    def observe(self, operation, args=None):
        self.state["observations"] += 1
        name = f"observe-{self.state['observations']:05d}-{operation}"
        self.persist()
        response = self.batch(name, operation, args or {})
        self.latest[operation] = response
        return response

    def action(self, name, operation, args):
        # Freeze even a refused or ambiguous action. Fresh revisions never create
        # an accidental second dispatch of the same logical action on resume.
        previous = self.state["actions"].get(name)
        if previous:
            q.require(previous["operation"] == operation, "lifecycle_step_changed", name)
            if "response" in previous:
                q.require(previous.get("response_sha256") == q.digest(previous["response"]),
                          "receipt_changed", "A lifecycle action response changed.")
                return previous["response"]
            if not (self.steps.root / ("action-" + name + ".json")).is_file():
                response = self.recover_leaf("action-" + name, self.operation_job("action-" + name, operation, previous["arguments"]))
                previous.update(phase="recovered-backend", response=response, response_sha256=q.digest(response))
                self.persist()
                return response
            args = previous["arguments"]
        else:
            self.state["actions"][name] = dict(operation=operation, arguments=args, phase="prepared")
            self.persist()
        response = self.batch("action-" + name, operation, args)
        self.state["actions"][name].update(phase="recorded", response=response, response_sha256=q.digest(response))
        self.persist()
        data = response.get("result", {})
        if data.get("windows_uac_automated") is True or data.get("launch_resubmitted") is True:
            self.state["halted_action"] = response
            self.persist()
            self.terminal("forbidden_automation_reported", "The backend reported an unauthorized approval or repeated handoff.")
        return response

    def recover_actions(self):
        for name, entry in list(self.state["actions"].items()):
            response = self.action(name, entry["operation"], entry["arguments"])
            data = response.get("result", {})
            if (data.get("windows_uac_automated") is True or data.get("launch_resubmitted") is True
                    or data.get("confirmation_uncertain") is True):
                self.state["halted_action"] = response
                self.persist()
                self.terminal("prior_approval_unresolved", "A prior approval or handoff receipt forbids further automated lifecycle actions.")
            if name in {"launch", "confirm-launch"}:
                continue
            if entry["operation"] == "game_observe_launch":
                continue
            if entry["operation"] == "arrival_action" and entry["arguments"].get("action") == "play-household":
                self.state["waiting_for_live"] = True
                self.persist()
                continue
            if entry["operation"] == "sim_clock":
                continue  # Independent reads resolve a pause/Play; neither is repeated.
            if entry["operation"] != "game_load" and not verified_transition(response):
                self.state["halted_action"] = response
                self.persist()
                self.terminal("prior_navigation_unresolved", "An earlier navigation action lacks a verified destination.")

    def current(self):
        status = status_data(self.observe("game_status"))
        if status is None:
            status = status_data(self.observe("apex_status"))
        if status is None:
            return {"script_connected": False, "owner_ready": False, "event_loop_ready": False,
                    "status_unavailable": True}  # No verified identity is invented.
        q.require(status.get("isolated") is True, "marked_profile_not_ready", "The marked disposable profile did not verify.")
        if status.get("script_connected") is True:
            q.require(type(status.get("pid")) is int and status["pid"] > 0,
                      "runtime_pid_missing", "The connected runtime did not return an exact process ID.")
            prior = self.state.get("runtime_pid")
            registered = self.state.get("registered_launch_pid")
            if (prior is not None and prior != status["pid"]) or (registered is not None and registered != status["pid"]):
                self.terminal("game_session_changed", "A different process owns the runtime. Old lifecycle intents cannot be reused.")
            self.state["runtime_pid"] = status["pid"]
            self.persist()
            self.reconcile_late_launch(status)
        return status

    def reconcile_late_launch(self, status):
        original = self.state["actions"].get("launch", {}).get("response", {})
        old = self.state["actions"].get("observe-late-launch", {}).get("response", {})
        legacy = (old.get("result", {}).get("outcome") == "matched-late-retail-start" and
                  not launch_attribution(old, self.state, status, "RTP"))
        action = "observe-independent-runtime" if legacy else "observe-late-launch"
        if (original.get("ok") is not False or registered_pid(original) is not None
                or (self.state.get("registered_launch_pid") is not None and not legacy) or self.handoff_reader is None):
            return
        if independent_attachment(self.state["actions"], self.state, status):
            return
        if action not in self.state["actions"]:
            retained = self.handoff_reader()
            handoff, expected_sha = retained["proof"], retained["sha256"]
            if not (handoff.get("mode") == "registered-retail-launcher" and handoff.get("handed_off") is True
                    and handoff.get("launched") is False and handoff.get("game_sha256") == self.target["expected_game_sha256"]
                    and handoff.get("observation", {}).get("outcome") == "start-unresolved"):
                self.state["launch_reconciliation_skipped"] = dict(reason="no-exact-incomplete-handoff", proof_sha256=expected_sha)
                self.persist()
                return  # Existing verified runtime can still be reported; its launch remains unresolved.
            lookup = q.success(self.observe("bridge_receipt", {"id": original.get("dispatch_id")}))
            date = datetime.fromisoformat(lookup.get("started", ""))
            q.require(date.tzinfo is not None, "late_handoff_not_exact", "Launch intent time must include its timezone.")
            started = date.astimezone(timezone.utc).timestamp() * 10**9
            q.require(lookup.get("operation") == "game_launch" and lookup.get("phase") in {"refused", "unresolved"}
                      and q.digest(lookup.get("response")) == q.digest(original)
                      and type(handoff.get("started_at_ns")) is int
                      and started <= handoff["started_at_ns"] <= started + 180 * 10**9,
                      "late_handoff_not_exact", "The incomplete handoff does not match this failed launch's durable request interval.")
            self.state["late_launch_expected_prior_sha256"] = expected_sha
            self.state["late_launch_failed_response_sha256"] = q.digest(original)
            self.persist()
        if self.state["actions"].get(action) is None:
            q.require(self.handoff_reader()["sha256"] == self.state["late_launch_expected_prior_sha256"],
                      "late_handoff_not_exact", "The handoff changed before its observer could reconcile it.")
        response = self.action(action, "game_observe_launch", {"pid": status["pid"]})
        data = response.get("result", {})
        if launch_attribution(response, self.state, status, "Client"):
            self.state["independent_attachment"] = dict(observation_action=action, resolution="verified-independent-client-start",
                pid=status["pid"], prior_handoff_succeeded=False, prior_handoff_sha256=data["previous_sha256"],
                observer_response_sha256=q.digest(response), original_response_sha256=q.digest(original))
            if legacy and self.state.get("registered_launch_pid") == status["pid"]:
                self.state["unverified_previous_registered_pid"] = self.state.pop("registered_launch_pid")
            self.persist()
            return
        if legacy or not launch_attribution(response, self.state, status, "RTP"):
            self.state["launch_reconciliation_skipped"] = dict(reason="retail-launch-attribution-unverified",
                proof_sha256=self.state["late_launch_expected_prior_sha256"])
            self.persist()
            return
        self.state["launch_resolution"] = dict(action="launch", resolution="verified-late-registered-process",
            pid=status["pid"], prior_handoff_sha256=data["previous_sha256"], observer_response_sha256=q.digest(response),
            original_response_sha256=q.digest(original), original_receipts_modified=False)
        self.record_registered_pid(response)
        self.persist()

    def poll(self, observe, predicate, reason, detail):
        deadline = self.clock() + self.startup_timeout
        limit = max(1, int(self.startup_timeout / max(self.poll_interval, .25)) + 1)
        for _ in range(limit):
            value = observe()
            if predicate(value):
                return value
            if self.clock() >= deadline:
                break
            self.sleeper(min(self.poll_interval, max(0, deadline - self.clock())))
        self.terminal(reason, detail)

    def record_registered_pid(self, response):
        pid = registered_pid(response)
        if pid is not None:
            prior = self.state.get("registered_launch_pid")
            q.require(prior in (None, pid), "game_session_changed", "The registered handoff process changed.")
            self.state["registered_launch_pid"] = pid
            self.persist()

    def ready(self, status):
        if not all(status.get(k) is True for k in ("script_connected", "owner_ready", "event_loop_ready")):
            return None
        world_reply = self.observe("world_status")
        if world_reply.get("ok") is not True or world_reply.get("state") != "completed":
            return None
        world = world_reply["result"]
        expected = {"save_slot": self.target["slot_id"], "save_guid": self.target["save_guid"],
                    "household_id": self.target["household_id"], "active_sim_id": self.target["sim_id"]}
        if any(world.get(key) != value for key, value in expected.items()):
            if self.state.get("waiting_for_live"):
                return None  # A load/Play transition may still be leaving the previous owner.
            self.terminal("different_live_target", "Fresh native world identities do not match the marked target.")
        q.require(world.get("owner_thread_verified") is True and world.get("request_state") == "completed",
                  "world_readback_unverified", "World status did not verify its owner-thread completion.")
        paused = self.pause_target(status, world)
        if paused is None:
            return None
        world, snapshot = paused
        result = dict(schema=LIFECYCLE_SCHEMA, state="passed", ready=True, paused=True,
            verified_by_fresh_reads=True, target_sha256=self.state["target_sha256"],
            game_status=status, world_status=world, sim_status=snapshot, input_authorization=self.input_authorization,
            observations=self.state["observations"],
            action_count=len(self.state["actions"]), player_release_qualified=False,
            save_commands=0, sim_data_edits=0, exit_commands=0, desktop_input=0,
            pause_commands=int("pause-loaded-target" in self.state["actions"]),
            launch_reconciliation_skipped=self.state.get("launch_reconciliation_skipped"),
            operator_permissions=self.operator_permissions,
            recovered_backend_operations=list(self.state.get("recovery_chains", {}).values()),
            scheduler_batch_receipts_complete=not bool(self.state.get("recovery_chains")),
            prior_terminal=self.archive_terminal())
        unverified = []
        attached = independent_attachment(self.state["actions"], self.state, status)
        for name, entry in self.state["actions"].items():
            receipt = entry.get("response", {})
            data = receipt.get("result", {})
            confirmed = verified_transition(receipt)
            if name == "launch":
                confirmed = receipt.get("ok") is True and data.get("launched") is True
            elif name == "confirm-launch":
                confirmed = (receipt.get("ok") is True and data.get("acknowledged") is True
                             and data.get("launch_resubmitted") is False and data.get("windows_uac_automated") is False)
            elif name == "pause-loaded-target":
                confirmed = (receipt.get("ok") is True and receipt.get("state") == "completed"
                             and data.get("ok") is True and snapshot.get("clock_speed") == 0 and world.get("clock_speed") == 0)
            elif name in {"observe-late-launch", "observe-independent-runtime"}:
                confirmed = ((name == "observe-late-launch" and launch_resolution(self.state["actions"], self.state, status) is not None)
                             or (attached is not None and attached["observation_action"] == name))
            if not confirmed:
                unverified.append(name)
        chains = []
        arrived = arrival_resolution(self.state["actions"], self.target, status, world, snapshot)
        if arrived:
            chains.append(arrived)
        launched = launch_resolution(self.state["actions"], self.state, status)
        if launched:
            chains.append(launched)
        resolved = {chain["action"] for chain in chains}
        remaining = [name for name in unverified if name not in resolved]
        result.update(unverified_prior_action_receipts=unverified, original_action_receipts_all_verified=not unverified,
                      unresolved_action_outcomes=remaining, resolution_chains=chains,
                      independently_attached=attached is not None, independent_attachment=attached,
                      action_sequence_fully_verified=not remaining)
        q.write_json(self.root / "result.json", result)
        q.write_json(self.root / "latest-outcome.json", dict(schema=LIFECYCLE_SCHEMA, state="passed",
            target_sha256=self.state["target_sha256"], result_sha256=q.digest(result),
            prior_terminal_preserved=result["prior_terminal"], verified_by_fresh_reads=True))
        return result

    def checked_snapshot(self):
        response = self.observe("sim_status", {"sim_id": self.target["sim_id"]})
        if response.get("ok") is not True or response.get("state") != "completed":
            return None
        snapshot = response["result"]
        q.require(type(snapshot.get("save_slot")) is int and snapshot.get("save_slot") == self.target["slot_id"] and snapshot.get("save_guid") == self.target["save_guid"]
                  and snapshot.get("household_id") == self.target["household_id"]
                  and snapshot.get("sim", {}).get("id") == self.target["sim_id"]
                  and snapshot.get("request_state") == "completed",
                  "sim_pause_target_mismatch", "Fresh Sim status did not prove the exact loaded save and Sim.")
        if (snapshot.get("zone_running") is not True or snapshot.get("in_build_buy") is not False
                or snapshot.get("sim", {}).get("instanced") is not True):
            return None
        q.require(type(snapshot.get("clock_speed")) is int and 0 <= snapshot["clock_speed"] <= 3,
                  "clock_readback_invalid", "Native Sim clock speed must be an actual integer.")
        return snapshot

    def pause_target(self, status, world):
        before = self.checked_snapshot()
        if before is None:
            return None
        if before.get("clock_speed") != 0 and "pause-loaded-target" not in self.state["actions"]:
            q.require(re.fullmatch(r"[a-f0-9]{64}", str(before.get("revision", ""))) is not None,
                      "clock_revision_missing", "Native pause needs the exact fresh Sim revision.")
            self.action("pause-loaded-target", "sim_clock", dict(sim_id=self.target["sim_id"],
                        expected_revision=before["revision"], speed=0))
        def readback():
            game = self.current()
            if not all(game.get(key) is True for key in ("script_connected", "owner_ready", "event_loop_ready")):
                return None
            reply = self.observe("world_status")
            if reply.get("ok") is not True or reply.get("state") != "completed":
                return None
            latest_world = reply["result"]
            latest_sim = self.checked_snapshot()
            if latest_sim is None:
                return None
            exact = (type(latest_world.get("save_slot")) is int and latest_world.get("save_slot") == self.target["slot_id"]
                     and latest_world.get("save_guid") == self.target["save_guid"]
                     and latest_world.get("household_id") == self.target["household_id"]
                     and latest_world.get("active_sim_id") == self.target["sim_id"]
                     and latest_world.get("owner_thread_verified") is True
                     and latest_world.get("request_state") == "completed")
            q.require(exact, "sim_pause_target_mismatch", "Independent post-pause world readback changed identity.")
            q.require(type(latest_world.get("clock_speed")) is int, "clock_readback_invalid", "Native world clock speed must be an integer.")
            return (latest_world, latest_sim) if latest_world.get("clock_speed") == 0 and latest_sim.get("clock_speed") == 0 else None
        after_world, after_sim = self.poll(readback, lambda item: item is not None,
            "pause_not_verified", "Pause has no exact independent readback; sim_clock will not be repeated.")
        q.write_json(self.root / "pause-readback.json", dict(before_game=status, before_world=world,
            before_sim=before, after_world=after_world, after_sim=after_sim, paused=True))
        return after_world, after_sim

    def wait_live(self):
        return self.poll(lambda: self.ready(self.current()), lambda item: item is not None,
            "waiting_for_verified_live", "The bounded read-only wait did not prove the exact live owner; Play/load will not be repeated.")

    def pending(self):
        response = self.observe("game_pending_launch")
        data = response.get("result", {})
        if response.get("ok") is not True:
            return None
        q.require(data.get("confirmation") == "EA game launch only"
                  and data.get("windows_uac_automated") is False
                  and data.get("launch_resubmitted") is False
                  and re.fullmatch(r"[a-f0-9]{64}", str(data.get("revision", ""))),
                  "pending_launch_unverified", "No unique, unchanged EA-only pending notice was verified.")
        return data

    def ensure_started(self):
        for name in ("launch", "confirm-launch"):
            if name in self.state["actions"] and "response" in self.state["actions"][name]:
                self.record_registered_pid(self.state["actions"][name]["response"])
        status = self.current()
        if status.get("script_connected") is True:
            return status
        if self.state.get("registered_launch_pid"):
            return self.poll(self.current, lambda item: item.get("script_connected") is True,
                "waiting_for_verified_runtime", "The registered PID is still starting; no additional launch or confirmation is sent.")
        if "observe-late-launch" in self.state["actions"] or "observe-independent-runtime" in self.state["actions"]:
            return self.poll(self.current, lambda item: item.get("script_connected") is True,
                "waiting_for_verified_runtime", "A runtime was already observed; launch and confirmation are single-use.")
        pending = self.pending()
        if pending is None and "launch" not in self.state["actions"]:
            plan = q.success(self.observe("game_launch_plan"))
            q.require(plan.get("game_sha256") == self.target["expected_game_sha256"],
                      "game_build_changed", "The verified signed game differs from the reviewed target.")
            launched = self.action("launch", "game_launch", dict(
                expected_game_sha256=self.target["expected_game_sha256"], confirm_ea=True))
            if launched.get("result", {}).get("confirmation_uncertain") is True:
                self.terminal("launch_confirmation_unresolved", "A prior acknowledgement may have been delivered.")
            self.record_registered_pid(launched)
            if self.state.get("registered_launch_pid"):
                return self.poll(self.current, lambda item: item.get("script_connected") is True,
                    "waiting_for_verified_runtime", "The acknowledged registered PID has not connected within the observation budget.")
            status = self.current()
            if status.get("script_connected") is True:
                return status
            pending = self.pending()
        if pending is not None:
            previous = self.state["actions"].get("confirm-launch")
            if previous and previous["arguments"].get("expected_revision") != pending["revision"]:
                self.terminal("pending_launch_changed", "The pending EA notice differs from the single-use confirmation intent.")
            confirmed = self.action("confirm-launch", "game_confirm_launch", {"expected_revision": pending["revision"]})
            data = confirmed.get("result", {})
            if data.get("windows_uac_automated") is not False or data.get("launch_resubmitted") is not False:
                self.terminal("launch_confirmation_unresolved", "EA-only/no-resubmit confirmation was not explicitly verified.")
            self.record_registered_pid(confirmed)
        return self.poll(self.current, lambda item: item.get("script_connected") is True,
            "waiting_for_verified_runtime", "No bound script connection is ready within the observation budget; intents remain single-use.")

    def menu(self):
        frame = q.success(self.observe("menu_inspect"))
        q.require(frame.get("archived") is False, "archived_menu_refused", "Lifecycle actions require a fresh native menu observation.")
        return frame

    def wait_menu(self):
        def observe():
            self.current()  # Retain fresh verified process ownership during renderer startup.
            response = self.observe("menu_inspect")
            if response.get("ok") is not True or response.get("state") != "completed":
                return None
            menu = response["result"]
            close_only_pack = (menu.get("blocked_labels") == ["buy now"]
                               and menu.get("surface") == "promotion"
                               and set(menu.get("actions", {})) == {"dismiss-promotion"})
            if menu.get("blocked_labels") and not close_only_pack:
                self.terminal("blocked-choice", "The native menu reports an approval, account or other blocked surface.", menu=menu)
            q.require(menu.get("archived") is False, "archived_menu_refused", "Startup requires a fresh native menu.")
            return menu if menu.get("surface") in {"home", "promotion"} else None
        return self.poll(observe, lambda item: item is not None, "waiting_for_verified_menu",
            "The bounded observation-only startup wait did not recognize a safe home/promotion menu.")

    def choice(self, menu, prior):
        screen_response = self.observe("screen_observe")
        screen = screen_response.get("result", {}) if screen_response.get("ok") else {}
        context = dict(menu=menu, screen=screen, previous_action=prior, target_sha256=self.state["target_sha256"])
        kind = choice_kind(menu, screen)
        resolver = self.extensions.get(kind) if kind != "blocked-choice" else None
        if resolver is None or prior is None:
            self.terminal(kind, "No reviewed high-level navigation extension covers this native choice screen.",
                          navigation_extension_required=True, choice_context=context)
        decision = resolver(context, dict(self.target))
        q.require(isinstance(decision, NavigationDecision) and decision.operation in REVIEWED_NAVIGATION_OPERATIONS,
                  "unreviewed_navigation_operation", "An extension must use a reviewed verified-transition SDK operation.")
        q.require(re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,70}", decision.key) is not None,
                  "invalid_navigation_extension", "A navigation intent needs a stable logical key, independent of fresh frame revisions.")
        bindings = {key: self.target[key] for key in ("sim_id", "household_id", "save_guid", "slot_id", "expected_save_sha256")}
        q.require(all(key not in decision.arguments or decision.arguments[key] == value for key, value in bindings.items()),
                  "navigation_target_changed", "Navigation extension changed a bound target identity.")
        logical = "choice-" + decision.key
        if logical in self.state["actions"]:
            self.terminal("navigation_already_attempted", "This logical choice already has an action receipt; fresh observations do not authorize repeating it.")
        response = self.action(logical, decision.operation, decision.arguments)
        if not verified_transition(response):
            self.state["halted_action"] = response
            self.persist()
            self.terminal("navigation_delivery_unverified", "The navigation extension did not prove its destination.")
        return response

    def validate_save(self):
        data = q.success(self.observe("save_inspect", dict(
            save=f"Slot_{self.target['slot_id']:08x}.save", source="test")))
        q.require(data.get("revision") == self.target["expected_save_sha256"]
                  and data.get("slot", {}).get("title") == self.target["slot_name"],
                  "marked_save_changed", "The exact marked test save title or digest changed.")
        rows = [row for row in data.get("sims", []) if int(row["id"], 16 if row["id"].startswith("0x") else 10) == int(self.target["sim_id"])]
        q.require(len(rows) == 1 and int(rows[0]["household_id"], 16 if rows[0]["household_id"].startswith("0x") else 10) == int(self.target["household_id"]),
                  "marked_save_identity_mismatch", "The target Sim/household is not present in this marked save.")
        if "arrival" in self.target:
            households = [row for row in data.get("households", [])
                          if int(row["id"], 16 if row["id"].startswith("0x") else 10) == int(self.target["household_id"])]
            q.require(len(households) == 1 and households[0].get("name") == self.target["arrival"]["expected_household_name"],
                      "marked_household_name_mismatch", "The arrival household label differs from the exact native save household.")

    def arrival(self, status):
        """Optional first-party route; named actions come only from a bound fresh inspect."""
        source = self.state["actions"]["load-target"]["response"].get("result", {})
        q.require(re.fullmatch(r"[a-f0-9]{32}", str(source.get("proof_id", ""))) is not None
                  and re.fullmatch(r"[a-f0-9]{64}", str(source.get("proof_sha256", ""))) is not None,
                  "arrival_load_proof_missing", "Arrival requires the exact prior native load proof, not a submitted-input guess.")
        args = {key: self.target[key] for key in ("slot_id", "household_id", "save_guid", "expected_save_sha256")}
        q.require(type(status.get("pid")) is int and status["pid"] > 0,
                  "runtime_pid_missing", "Arrival needs a fresh bound process ID.")
        args.update(expected_pid=status.get("pid"), expected_household_name=self.target["arrival"]["expected_household_name"],
                    load_proof_id=source["proof_id"], load_proof_sha256=source["proof_sha256"])
        def inspect():
            return q.success(self.observe("arrival_inspect", args))
        inspected = self.poll(inspect,
            lambda data: bool(data.get("actions")) or data.get("surface") not in {"loading"},
            "arrival_still_loading", "Arrival remained in verified loading pixels; no navigation input was repeated.")
        self.latest["arrival_inspect"] = inspected
        if inspected.get("surface") == "live-pixels-unverified":
            self.state["waiting_for_live"] = True
            self.persist()
            return inspected  # Pixels only trigger native observation; they are not Live proof.
        available = inspected.get("actions", {})
        if isinstance(available, list):
            available = {name: {} for name in available if isinstance(name, str)}
        q.require(isinstance(available, dict), "arrival_contract_changed", "Arrival inspect must publish named permitted actions.")
        order = ("select-spring", "confirm-spring", "select-lot", "play-household")
        action = next((name for name in order if name in available and "arrival-" + name not in self.state["actions"]), None)
        if action is None:
            self.terminal("arrival_choice_unavailable", "No new reviewed named arrival action is available on the exact bound surface.",
                          navigation_extension_required=True, arrival=inspected)
        q.require(re.fullmatch(r"[a-f0-9]{64}", str(inspected.get("revision", ""))) is not None,
                  "arrival_revision_missing", "Arrival action needs the exact fresh inspection revision.")
        response = self.action("arrival-" + action, "arrival_action", dict(action=action, expected_revision=inspected["revision"]))
        if action == "play-household":
            self.state["waiting_for_live"] = True
            self.persist()
            return response  # Independent target reads resolve Play; never submit it again.
        if not verified_transition(response):
            self.state["halted_action"] = response
            self.persist()
            self.terminal("arrival_delivery_unverified", "Arrival delivery did not independently verify its destination.")
        return response

    def run(self):
        # Unknown inputs from this coordinator are terminal even on resume.
        if self.state.get("halted_action"):
            self.terminal("prior_navigation_unresolved", "An earlier action has delivery-only or ambiguous evidence.")
        self.recover_actions()
        self.validate_save()
        status = self.ensure_started()
        live = self.ready(status)
        if live:
            return live
        if self.state.get("waiting_for_live") or "arrival-play-household" in self.state["actions"]:
            return self.wait_live()
        prior_load = self.state["actions"].get("load-target", {}).get("response")
        if prior_load is None:
            for _ in range(5):
                menu = self.wait_menu()
                if menu.get("surface") == "home":
                    break
                if menu.get("surface") != "promotion" or "dismiss-promotion" not in menu.get("actions", {}):
                    self.choice(menu, None)
                campaign = menu.get("anchors", {}).get("campaign") or menu.get("image_sha256")
                q.require(campaign and campaign not in self.state["campaigns"], "promotion_still_present", "A dismissed promotion is still present; no repeat click is allowed.")
                q.require(re.fullmatch(r"[a-f0-9]{64}", str(menu.get("revision", ""))), "menu_revision_missing", "Fresh measured controls need an exact revision.")
                self.state["campaigns"].append(campaign)
                self.persist()
                response = self.action("dismiss-" + q.digest(campaign)[:24], "menu_action",
                    {"action": "dismiss-promotion", "expected_revision": menu["revision"]})
                if not verified_transition(response):
                    self.state["halted_action"] = response
                    self.persist()
                    self.terminal("promotion_delivery_unverified", "A submitted promotion input did not independently prove its transition.")
            else:
                self.terminal("promotion_budget_exhausted", "The bounded distinct-promotion budget was reached.")
            status = self.current()
            already = self.ready(status)
            if already:
                return already
            q.require(type(status.get("pid")) is int and status["pid"] > 0, "runtime_pid_missing", "No exact bound game process was observed.")
            prior_load = self.action("load-target", "game_load", {
                **{key: self.target[key] for key in ("sim_id", "household_id", "save_guid", "slot_id", "slot_name", "expected_save_sha256")},
                "pid": status["pid"]})
        if (prior_load.get("result", {}).get("native_live_verified") is True or
                prior_load.get("result", {}).get("outcome") == "observing-existing-load"):
            self.state["waiting_for_live"] = True
            self.persist()
            return self.wait_live()
        # A pending load is never sent a second time. Fresh readbacks can prove
        # the exact target or expose a choice that needs a new reviewed operation.
        for index in range(5):
            status = self.current()
            live = self.ready(status)
            if live:
                return live
            if index == 4:
                break
            prior_load = self.arrival(status) if "arrival" in self.target else self.choice(self.menu(), prior_load)
            if self.state.get("waiting_for_live"):
                return self.wait_live()
        self.terminal("navigation_budget_exhausted", "The bounded distinct-navigation budget was reached.")


def run_lifecycle(root, source, manifest, target, *, execute=False, client_factory=Client, extensions=None,
                  startup_timeout=180, poll_interval=2):
    target = validate_target(target)
    plan = lifecycle_plan(target)
    plan["polling"] = dict(seconds_per_phase=startup_timeout, interval=poll_interval)
    q.write_json(root / "lifecycle-plan.json", plan)
    if not execute:
        return plan
    q.require((root / "offline.json").is_file() and q.read_json(root / "offline.json").get("state") == "passed",
              "offline_run_required", "Complete the isolated offline qualification before initiating a lifecycle.")
    q.require(SCOPES.issubset(source.get("scopes", [])) and source.get("state") and source.get("game"),
              "lifecycle_scope_missing", "Use the reviewed marked runtime binding with launch/live/preview/read/project grants.")
    binding = verify_bound_inventory(source, target)
    q.require(q.sha(Path(source["game"]) / "Game" / "Bin" / "TS4_x64.exe") == target["expected_game_sha256"],
              "game_build_changed", "The configured game image differs from the reviewed target.")
    directory = root / "lifecycle"
    directory.mkdir(exist_ok=True)
    q.write_json(directory / "binding.json", binding)
    (directory / "journal").mkdir(exist_ok=True)
    config = dict(source, scratch=str(directory / "journal"), scopes=sorted(SCOPES))
    q.write_json(directory / "runtime.local.json", config)
    client = client_factory(directory / "runtime.local.json", grants=SCOPES)
    permissions = verified_operator_permissions(client)
    def handoff_reader():
        path = q.plain(Path(source["state"]).parent / "registered-launch.json")
        q.require(path.stat().st_size <= 1024 * 1024 and path.stat().st_nlink == 1,
                  "late_handoff_not_exact", "The retained launch proof is oversized or shared.")
        raw = path.read_bytes()
        proof = q.strict_json(raw)
        old = proof.get("prior_sha256", "")
        observation = proof.get("observation", {})
        if (observation.get("outcome") == "matched-late-retail-start" and "ea_attribution" not in observation
                and re.fullmatch(r"[a-f0-9]{64}", old)):
            initial = q.plain(path.with_name("registered-initial-" + old + ".json"))
            q.require(initial.stat().st_nlink == 1 and 1 <= initial.stat().st_size <= 1024 * 1024,
                      "late_handoff_not_exact", "The archived original launch proof is oversized or shared.")
            initial_raw = initial.read_bytes()
            q.require(hashlib.sha256(initial_raw).hexdigest() == old and path.read_bytes() == raw,
                      "late_handoff_not_exact", "The archived launch evidence changed.")
            raw, proof = initial_raw, q.strict_json(initial_raw)
        return {"proof": proof, "sha256": hashlib.sha256(raw).hexdigest()}
    return Lifecycle(directory, client, target, manifest["run_id"], extensions=extensions,
                     startup_timeout=startup_timeout, poll_interval=poll_interval, handoff_reader=handoff_reader,
                     input_authorization=binding, operator_permissions=permissions).run()
