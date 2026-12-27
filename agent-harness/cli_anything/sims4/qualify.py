"""Seatweave offline qualification, observation-only readiness and optional lifecycle.

Run with SIMS4_CONFIG pointing to the reviewed installation. The default mode
copies previously exported native material into one new evidence-owned run.
Offline/readiness modes never launch or send UI input. Lifecycle actions need
the explicit operator flag and an exact reviewed marked-save target plan.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
from uuid import uuid4

from cli_anything.sims4.sdk import Client
from cli_anything.sims4.utils.sims4_backend import plain, strict_json

SCHEMA = "seatweave/qualification-1"
CONFIG_KEYS = {"schema", "apex", "pins", "editor", "save_editor", "transfer", "external", "link", "cas_link", "tools"}
TRAY_SUFFIXES = {".trayitem", ".householdbinary", ".sgi", ".hhi", ".bpi", ".blueprint", ".room", ".rmi"}


class Blocked(RuntimeError):
    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(detail)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def sha(path):
    with plain(Path(path)).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _record_stamp(path):
    if not os.path.lexists(path):
        return None
    stat=plain(path).stat()
    if stat.st_nlink != 1:
        raise ValueError("Qualification receipt has a shared identity.")
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _publish_record(temp, path, raw, prior):
    # Windows readers can briefly deny replacement. Only repeat the rename of
    # the same fsynced bytes, never the job, client call, or input that made them.
    for delay in (0, .01, .025, .05, .1, .2, .4):
        if delay:
            time.sleep(delay)
            if (_record_stamp(path) != prior or _record_stamp(temp) is None
                    or temp.stat().st_size != len(raw) or temp.read_bytes() != raw):
                raise ValueError("Qualification record changed before publication.")
        try:
            os.replace(temp, path)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33) or delay == .4:
                raise


def write_json(path, value):
    """Commit an exact own-run record before advancing, including before dispatch."""
    plain(path.parent, directory=True)
    prior = _record_stamp(path)
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode()
    temp = path.with_name(path.name + "." + uuid4().hex + ".incoming")
    with temp.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    _publish_record(temp, path, raw, prior)


def read_json(path):
    return strict_json(plain(path).read_bytes())


def require(condition, reason, detail):
    if not condition:
        raise Blocked(reason, detail)


def tree(path):
    root = plain(path, directory=True)
    result = {}
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs:
            plain(Path(directory) / name, directory=True)
        for name in files:
            file = plain(Path(directory) / name)
            result[file.relative_to(root).as_posix()] = sha(file)
    return result


def artifacts(root):
    return {name + "/" + relative: checksum for name in ("projects", "reimport-projects")
            if (root / name).is_dir() for relative, checksum in tree(root / name).items()}


@contextmanager
def run_lock(root):
    """OS-held lock releases after a crash; no stale-lock override or deletion."""
    with (root / "run.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Blocked("run_locked", "Another qualification process owns this run.") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


class Receipts:
    """A prepared write is recovered by receipt lookup, never submitted again."""
    def __init__(self, root, run_id):
        self.root, self.run_id = root, run_id
        root.mkdir(exist_ok=True)
        plain(root, directory=True)

    def call(self, client, name, operation, arguments=None, *, write=False, session="offline"):
        args = arguments or {}
        request = dict(operation=operation, arguments=args, write=write, session=session)
        fingerprint = digest(request)
        path = self.root / (name + ".json")
        ident = "qa_" + digest([self.run_id, session, name])[:40]
        record = read_json(path) if path.exists() else None
        if record:
            require(record["request_sha256"] == fingerprint, "step_changed", f"Step {name} changed; start a new run.")
            if "response" in record:
                require(record["response_sha256"] == digest(record["response"]), "receipt_changed", f"Step {name} receipt changed.")
                response = record["response"]
                if not write or response.get("state") not in {"unresolved", "submitted", "busy"}:
                    return response
            if write:
                lookup = client.call("bridge_receipt", {"id": ident})
                data = lookup.get("result", {})
                response = data.get("response")
                require(lookup.get("ok") and data.get("operation") == operation
                        and data.get("phase") in {"completed", "refused", "cancelled"}
                        and isinstance(response, dict) and response.get("dispatch_id") == ident,
                        "prior_write_unresolved", f"Inspect {ident} and its targets. This command will not replay it.")
                record.update(phase="recovered", response=response, response_sha256=digest(response))
                write_json(path, record)
                return response
        record = dict(schema=SCHEMA, name=name, dispatch_id=ident, request=request,
                      request_sha256=fingerprint, phase="prepared")
        write_json(path, record)
        try:
            response = client.call(operation, args, dispatch_id=ident, execute_write=write)
        except Exception as exc:
            record.update(phase="unresolved", error=str(exc)[:650])
            write_json(path, record)
            raise Blocked("prior_write_unresolved" if write else "backend_unavailable",
                          f"Interrupted {name}; inspect {ident} before continuing.") from exc
        record.update(phase="recorded", response=response, response_sha256=digest(response))
        write_json(path, record)
        require(not write or response.get("state") not in {"unresolved", "submitted", "busy"},
                "prior_write_unresolved", f"Inspect {ident}; no automatic replay is allowed.")
        return response


def success(response):
    require(response.get("ok") is True and response.get("state") == "completed",
            "backend_refused", str(response.get("error", response))[:650])
    return response["result"]


def batch_results(response, expected=None):
    data = response.get("result", {})
    require(data.get("protocol") == "seatweave/operations-1" and data.get("done") is True,
            "scheduler_incomplete", "Seatweave did not return a complete batch receipt.")
    rows = data.get("results", [])
    if expected is not None:
        require([row["state"] for row in rows] == expected, "unexpected_job_states", str(rows)[:650])
    else:
        require(response.get("ok") is True and all(row["state"] == "completed" for row in rows),
                "job_failed", str(rows)[:650])
    for row in rows:
        if "receipt" in row:
            require(digest(row["receipt"]) == row["result_sha256"], "scheduler_digest_mismatch", row["id"])
    return rows


def peak(rows):
    events = []
    for row in rows:
        if "timing" in row:
            events += [(row["timing"]["start_ns"], 1), (row["timing"]["finish_ns"], -1)]
    current = maximum = 0
    for _, change in sorted(events):
        current += change
        maximum = max(current, maximum)
    return maximum


def job(run_id, name, operation, arguments=None, *, write=False, after=(), seat=None):
    return dict(id="job_" + digest([run_id, name])[:36], seat=seat or name,
                operation=operation, arguments=arguments or {}, execute_write=write, after=list(after))


def safe_copy_input(path, allowed, *, directory=False):
    p = plain(Path(path), directory=directory)
    require(any(root == p or root in p.parents for root in allowed), "source_not_isolated",
            "Select an already exported copy below a development .local folder.")
    require(not any(part.casefold() in {"electronic arts", "mods", "saves", "the sims 4"}
                    or part.casefold().startswith("the sims 4 ") for part in p.parts),
            "source_not_isolated", "Active and original profile locations are not test inputs.")
    return p


def discover(config, save, tray):
    workspace = plain(Path(config["workspace"]), directory=True)
    # The existing registered development library is the only discovery root.
    local = next((p for p in (workspace, *workspace.parents) if p.name == ".local"), None)
    allowed = [Path(config["apex"]) / ".local"] + ([local] if local else [])
    if save is None and local:
        source = local / "save-qualification"
        if source.is_dir():
            candidates = []
            for directory in sorted(source.iterdir()):
                if directory.is_dir() and not directory.is_symlink():
                    try:
                        plain(directory, directory=True)
                    except ValueError:
                        continue
                    candidates += sorted(directory.glob("Slot_*.save"))
            save = next(iter(candidates), None)
    if tray is None:
        candidates = [workspace]
        if workspace.is_dir():
            for child in sorted(workspace.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    try:
                        plain(child, directory=True)
                    except ValueError:
                        continue
                    candidates += [child, child / "native"]
        def exported(p):
            if not p.is_dir():
                return False
            try:
                plain(p, directory=True)
            except ValueError:
                return False
            return any(p.glob("*.trayitem")) and any(p.glob("*.householdbinary"))
        tray = next((p for p in candidates if exported(p)), None)
    require(save is not None, "missing_native_save_copy", "Supply --save-copy with a previously exported real native .save.")
    require(tray is not None, "missing_complete_tray_copy", "Supply --tray-copy with a complete exported native household group.")
    return safe_copy_input(save, allowed), safe_copy_input(tray, allowed, directory=True)


def prepare_run(config_path, args):
    config_path = plain(config_path)
    config = strict_json(config_path.read_text(encoding="utf-8-sig"))
    require({"read", "project"}.issubset(config.get("scopes", [])), "project_scope_missing",
            "The reviewed source configuration must permit read and project operations.")
    parent = plain(Path(config["apex"]) / ".local" / "evidence", directory=True)
    output = parent / "seatweave-qa"
    output.mkdir(exist_ok=True)
    plain(output, directory=True)
    if args.resume:
        require(args.resume.replace("-", "").replace("_", "").isalnum(), "invalid_run_id", "Use the exact prior run ID.")
        root = plain(output / args.resume, directory=True)
        manifest = read_json(root / "run.json")
        require(manifest["source_config_sha256"] == sha(config_path), "configuration_changed", "Reviewed configuration changed; start a new run.")
        return root, config, manifest
    require(args.mode == "offline", "offline_run_required", "Start with an offline run; use --resume RUN_ID for readiness/release.")
    save, tray = discover(config, args.save_copy, args.tray_copy)
    require(save.suffix.lower() == ".save", "missing_native_save_copy", "Select an exported .save copy.")
    run_id = "run-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    root = output / run_id
    root.mkdir()
    for name in ("projects", "journal", "tray", "steps"):
        (root / name).mkdir()
    source_files = {str(save): sha(save)}
    shutil.copy2(save, root / "projects" / "input.save")
    for p in sorted(tray.iterdir()):
        if p.suffix.lower() in TRAY_SUFFIXES:
            p = plain(p)
            source_files[str(p)] = sha(p)
            shutil.copy2(p, root / "tray" / p.name)
            require(sha(root / "tray" / p.name) == source_files[str(p)], "copy_mismatch", "A copied native Tray document did not match.")
    require(any((root / "tray").glob("*.trayitem")) and any((root / "tray").glob("*.householdbinary")),
            "missing_complete_tray_copy", "No complete native household document set was copied.")
    for name, expected in source_files.items():
        require(sha(Path(name)) == expected, "source_changed", "An input changed while it was being copied.")
    require(sha(root / "projects" / "input.save") == source_files[str(save)], "copy_mismatch", "Native save copy did not match.")
    offline = {k: v for k, v in config.items() if k in CONFIG_KEYS}
    offline.update(workspace=str(root / "projects"), scratch=str(root / "journal"),
                   tray=str(root / "tray"), scopes=["read", "project"])
    write_json(root / "offline.local.json", offline)
    manifest = dict(schema=SCHEMA, run_id=run_id, source_config_sha256=sha(config_path),
                    source_files=source_files, source_tray=str(tray), source_save=str(save),
                    offline_config_sha256=sha(root / "offline.local.json"))
    write_json(root / "run.json", manifest)
    return root, config, manifest


def run_offline(root, manifest, parallelism):
    require(sha(root / "offline.local.json") == manifest["offline_config_sha256"], "configuration_changed", "Offline run binding changed.")
    client = Client(root / "offline.local.json", grants={"read", "project"})
    current_health = success(client.call("bridge_status"))
    require(all(row["matches"] for row in current_health["native"].values() if row["configured"]),
            "binary_pin_mismatch", "A current native build differs from the reviewed pins.")
    write_json(root / "current-health.json", current_health)
    steps = Receipts(root / "steps", manifest["run_id"])
    rid = manifest["run_id"]
    call = lambda name, op, args=None, **kw: steps.call(client, name, op, args, **kw)
    def batch(name, jobs, expected=None):
        return batch_results(call(name, "seatweave_run", dict(jobs=jobs, parallelism=parallelism), write=True), expected)
    scheduler = success(call("scheduler", "seatweave_status"))
    require(scheduler["protocol"] == "seatweave/operations-1", "scheduler_missing_or_changed", "Unexpected scheduler protocol.")
    jobs = [job(rid, "native-health", "bridge_status"), job(rid, "save-index", "save_inspect", dict(save="input.save", source="copies")),
            job(rid, "save-valid", "save_validate", dict(save="input.save", source="copies")),
            job(rid, "tray-index", "household_list"), job(rid, "recipes", "preview_recipes"), job(rid, "tools-health", "tools_status")]
    initial = batch("parallel-readiness", jobs)
    health, save_index, valid, library = [row["receipt"]["result"] for row in initial[:4]]
    require(not health["has_profile"] and not health["game_contacted"], "offline_binding_failed", "Offline qualification acquired a game/profile binding.")
    require(all(row["matches"] for row in health["native"].values() if row["configured"]), "binary_pin_mismatch", "A configured native build changed; rebind the reviewed binaries.")
    require(valid["valid"], "native_save_invalid", str(valid.get("issues")))
    groups = [row for row in library["groups"] if row["complete"]]
    require(groups, "missing_complete_tray_copy", "Native editor found no complete copied Tray group.")
    bad = job(rid, "expected-invalid-path", "project_status", {"project": ".."}, seat="dependency-check")
    blocked = job(rid, "expected-blocked", "project_history", after=[bad["id"]], seat="dependency-check")
    negative = batch("expected-failures", [bad, blocked, job(rid, "independent-health", "bridge_status")],
                     ["refused", "blocked", "completed"])
    require("project" in negative[0]["receipt"]["error"].lower() or "name" in negative[0]["receipt"]["error"].lower(),
            "unexpected_refusal_reason", negative[0]["receipt"]["error"])
    created = batch("independent-copy-import", [
        job(rid, "save-copy", "save_copy", dict(save="input.save", revision=save_index["revision"], output="copied.save", source="copies"), write=True),
        job(rid, "tray-import", "household_import", dict(group_key=groups[0]["group_key"], project="tray-base"), write=True)])
    require(sha(root / "projects" / "copied.save") == sha(root / "projects" / "input.save"), "copy_mismatch", "Native save_copy was not byte exact.")
    imported = created[1]["receipt"]["result"]
    def slots(project, prefix, active_client=client):
        all_rows, offset, revision = [], 0, None
        while True:
            data = success(steps.call(active_client, f"{prefix}-{offset}", "project_slots", dict(project=project, offset=offset, count=100)))
            require(revision in (None, data["revision"]), "project_changed", "Project changed while paging slots.")
            revision = data["revision"]
            all_rows += data["slots"]
            if data["next"] is None:
                break
            offset = data["next"]
            require(offset <= 100000, "slot_bound_exceeded", "Slot inventory exceeds qualification's bounded page budget.")
        return revision, all_rows
    original_revision, before = slots("tray-base", "base-slots")
    selected = next((row for row in before if row.get("color") is not None), None)
    require(selected is not None, "no_editable_color", "The copied household has no existing packed color to test.")
    after_color = f"{int(selected['color'], 16) ^ 0x80:016X}"
    edit = dict(project="tray-base", revision=original_revision, slot=selected["slot"], before=selected["color"], after=after_color, output="tray-edited")
    edited = batch("native-project-edit", [job(rid, "color-change", "color_edit", edit, write=True)])[0]["receipt"]["result"]
    require(edited.get("reopened_byte_exact") and edited.get("undo_redo_verified"), "native_recovery_unverified", "The native editor did not verify reopen and undo/redo.")
    _, after = slots("tray-edited", "edited-slots")
    require(len(before) == len(after) and sum(x.get("color") != y.get("color") for x, y in zip(before, after)) == 1,
            "slot_readback_mismatch", "Exactly one existing packed color must change.")
    require(any(row.get("color") == after_color for row in after), "slot_readback_mismatch", "The requested packed color is absent.")
    stable = lambda rows: [{k: v for k, v in row.items() if k not in {"slot", "color"}} for row in rows]
    require(stable(before) == stable(after) and after[before.index(selected)]["color"] == after_color,
            "unrelated_slot_changed", "An untargeted slot field changed or the selected target was substituted.")
    for index, (operation, values, expected) in enumerate([
        ("project_open", {"project": "tray-edited", "generation": 0}, "tray-edited"),
        ("project_undo", {"generation": 1}, "tray-base"),
        ("project_redo", {"generation": 2, "branch": "tray-edited"}, "tray-edited")]):
        data = batch("history-" + str(index), [job(rid, "history-" + str(index), operation, dict(values, seat="qualification"), write=True)])[0]["receipt"]["result"]
        require(data["project"] == expected, "history_readback_mismatch", "Undo/redo selected a different project.")
    export = batch("native-tray-export", [job(rid, "tray-export", "tray_export", dict(project="tray-edited", revision=edited["revision"], output="tray-exported"), write=True)])[0]["receipt"]["result"]
    require(export["export"]["verified"], "tray_export_unverified", "Native export verification did not pass.")
    require(tree(root / "projects" / "tray-exported") == tree(root / "projects" / "tray-edited" / "native"),
            "tray_export_mismatch", "Exported native documents differ from the edited project's native bytes.")
    # Reopen exported documents through a fresh native library binding, not a cached project manifest.
    reimport_config = read_json(root / "offline.local.json")
    (root / "reimport-journal").mkdir(exist_ok=True)
    (root / "reimport-projects").mkdir(exist_ok=True)
    reimport_config.update(tray=str(root / "projects" / "tray-exported"), scratch=str(root / "reimport-journal"),
                           workspace=str(root / "reimport-projects"))
    write_json(root / "reimport.local.json", reimport_config)
    reimport_client = Client(root / "reimport.local.json", grants={"read", "project"})
    exported_groups = success(steps.call(reimport_client, "exported-library", "household_list", session="reimport"))["groups"]
    exported_group = next((row for row in exported_groups if row["complete"]), None)
    require(exported_group is not None, "tray_reimport_failed", "Exported native document set is incomplete.")
    reimport_job = job(rid, "reimport-exported", "household_import",
                      dict(group_key=exported_group["group_key"], project="tray-reimported"), write=True)
    batch_results(steps.call(reimport_client, "reimport-exported", "seatweave_run",
                            dict(jobs=[reimport_job], parallelism=parallelism), write=True, session="reimport"))
    _, reopened = slots("tray-reimported", "reimported-slots", reimport_client)
    without_key = lambda rows: [{k: v for k, v in row.items() if k != "slot"} for row in rows]
    require(without_key(after) == without_key(reopened)
            and tree(root / "reimport-projects" / "tray-reimported" / "native") == tree(root / "projects" / "tray-exported"),
            "tray_reimport_mismatch", "Native exported household did not independently reimport byte-exactly.")
    stale = dict(edit, revision="0" * 64, output="must-not-exist")
    refused = batch("stale-revision-refusal", [job(rid, "stale-color", "color_edit", stale, write=True)], ["refused"])
    require(not (root / "projects" / "must-not-exist").exists(), "unexpected_publication", "Stale revision published output.")
    # A native save edit uses another real Sim's existing skin-tone resource, not an invented asset.
    sims = save_index["sims"]
    source_sim = success(call("source-sim", "save_sim", dict(save="copied.save", sim_id=sims[0]["id"], source="copies")))
    tone = source_sim["base"].get("skin_tone")
    donor = None
    for index, sim in enumerate(sims[1:]):
        observed = success(call(f"donor-sim-{index}", "save_sim", dict(save="copied.save", sim_id=sim["id"], source="copies")))
        if observed["base"].get("skin_tone") not in (None, tone):
            donor = observed["base"]["skin_tone"]
            break
    require(donor is not None, "no_alternate_skin_tone", "No different existing native skin-tone resource was found.")
    batch("native-save-edit", [job(rid, "save-tone-edit", "save_edit", dict(save="copied.save", revision=save_index["revision"],
        sim_id=sims[0]["id"], sim_revision=source_sim["sim"]["revision"], operation="set_skin_tone", replacement=donor,
        expected_value=tone, output="edited.save", source="copies"), write=True)])
    final = batch("save-edit-readback", [job(rid, "edited-validation", "save_validate", dict(save="edited.save", source="copies")),
        job(rid, "edited-index", "save_inspect", dict(save="edited.save", source="copies")),
        job(rid, "edited-sim", "save_sim", dict(save="edited.save", sim_id=sims[0]["id"], source="copies")),
        job(rid, "save-native-comparison", "save_compare", dict(before="copied.save", after="edited.save", source="copies", destination="copies"))])
    require(final[0]["receipt"]["result"]["valid"], "edited_save_invalid", "Edited native save failed validation.")
    new_index, new_sim = final[1]["receipt"]["result"], final[2]["receipt"]["result"]
    require(new_sim["base"]["skin_tone"] == donor, "save_edit_readback_mismatch", "Requested skin-tone resource was not read back.")
    expected_sim = deepcopy(source_sim)
    expected_sim["base"]["skin_tone"] = donor
    expected_sim["base"]["revision"] = new_sim["base"]["revision"]
    expected_sim["sim"]["revision"] = new_sim["sim"]["revision"]
    require(expected_sim == new_sim, "unrelated_appearance_changed",
            "Another returned appearance, outfit, genetics or identity field changed.")
    comparison = final[3]["receipt"]["result"]
    require(comparison["households"] == {"added": [], "changed": [], "removed": []}
            and comparison["sims"] == {"added": [], "changed": [sims[0]["id"]], "removed": []}
            and comparison["slot_changed"] is False, "save_membership_changed", "Native record comparison found an unrelated change.")
    old_sims = {s["id"]: s["revision"] for s in sims}
    new_sims = {s["id"]: s["revision"] for s in new_index["sims"]}
    require(old_sims.keys() == new_sims.keys() and [key for key in old_sims if old_sims[key] != new_sims[key]] == [sims[0]["id"]],
            "unrelated_sim_changed", "A different Sim or household membership changed during the isolated save edit.")
    for source, expected in manifest["source_files"].items():
        require(sha(Path(source)) == expected, "source_changed", "An original exported input changed.")
    artifact_hashes = artifacts(root)
    receipt = dict(schema=SCHEMA, state="passed", run_id=rid, scheduler=scheduler,
        offline_only=True, profile_bound=False, game_commands=0, expected_negative_states=[r["state"] for r in negative],
        observed_peak_parallelism=peak(initial), copied_import_peak=peak(created), save_sims=len(sims), tray_slots=len(before),
        save_edit_changed_sims=1, source_inputs_unchanged=True, undo_redo_verified=True, export_byte_exact=True,
        tray_reimport_byte_exact=True, complete_returned_appearance_preserved=True,
        artifact_hashes=artifact_hashes, artifact_sha256=digest(artifact_hashes), native_health=health,
        player_release_qualified=False, runtime_qualified=False)
    write_json(root / "offline.json", receipt)
    return receipt


def readiness(root, source, manifest, parallelism):
    runtime = dict(source, scratch=str(root / "runtime-journal"), scopes=["read", "project"])
    (root / "runtime-journal").mkdir(exist_ok=True)
    write_json(root / "runtime.local.json", runtime)
    client = Client(root / "runtime.local.json", grants={"read", "project"})
    operations = ["bridge_status", "apex_status", "tools_status", "ui_workflows"]
    for name in operations:
        require(client.describe(name)["operations"][0]["scope"] == "read", "runtime_contract_changed", "Readiness operation became mutating.")
    observation = "runtime-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    jobs = [job(manifest["run_id"], observation + name, name) for name in operations]
    steps = Receipts(root / "steps", manifest["run_id"])
    response = steps.call(client, observation, "seatweave_run", dict(jobs=jobs, parallelism=parallelism), write=True, session="runtime")
    rows = batch_results(response)
    actual = rows[1]["receipt"]["result"]
    ready = all(actual.get(k) is True for k in ("isolated", "script_connected", "owner_ready", "event_loop_ready"))
    result = dict(schema=SCHEMA, ready=ready, observation_only=True, launch_attempted=False,
        ui_inputs_sent=0, profile_changes=0, observed_peak_parallelism=peak(rows), owner=actual,
        player_release_qualified=False, reason=None if ready else "runtime_not_ready")
    write_json(root / "runtime.json", result)
    require(ready, "runtime_not_ready", "Readiness is incomplete; this command will not launch, prompt or send UI input.")
    return result


def release(root, manifest):
    require((root / "offline.json").is_file(), "offline_run_required", "Offline qualification has not completed.")
    report = read_json(root / "offline.json")
    require(report["state"] == "passed", "offline_failed", "Offline qualification did not pass.")
    require(digest(report["artifact_hashes"]) == report["artifact_sha256"], "receipt_changed", "The artifact receipt hash changed.")
    require(artifacts(root) == report["artifact_hashes"], "artifact_changed", "An output changed after its verified readback.")
    for source, expected in manifest["source_files"].items():
        require(sha(Path(source)) == expected, "source_changed", "An exported input changed after qualification.")
    health = success(Client(root / "offline.local.json", grants={"read"}).call("bridge_status"))
    require(all(row["matches"] for row in health["native"].values() if row["configured"]),
            "binary_pin_mismatch", "A native build differs from the qualified pins.")
    write_json(root / "release-health.json", health)
    runtime = read_json(root / "runtime.json") if (root / "runtime.json").exists() else None
    result = dict(schema=SCHEMA, offline_release_checks_passed=True, runtime_ready=bool(runtime and runtime.get("ready")),
        player_release_qualified=False, player_gameplay_roundtrips="unrun", tray_gallery_game_reload="unrun",
        source_and_output_hashes_verified=True, reason="runtime_not_qualified" if not runtime or not runtime.get("ready") else "player_qa_unqualified")
    write_json(root / "release.json", result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=os.environ.get("SIMS4_CONFIG"), type=Path)
    parser.add_argument("--mode", choices=("offline", "readiness", "release", "lifecycle-plan", "next-lifecycle-plan", "lifecycle", "forms"), default="offline")
    parser.add_argument("--resume", metavar="RUN_ID")
    parser.add_argument("--save-copy", type=Path)
    parser.add_argument("--tray-copy", type=Path)
    parser.add_argument("--parallelism", type=int, default=4)
    parser.add_argument("--target-plan", type=Path, help="Reviewed lifecycle target JSON; no target is inferred from a recent save.")
    parser.add_argument("--forms-plan", type=Path, help="Immutable one-shot forms plan bound to this exact passed lifecycle.")
    parser.add_argument("--operator-initiate", action="store_true", help="Explicitly initiate the reviewed optional game lifecycle. Never implied by offline/readiness.")
    parser.add_argument("--startup-seconds", type=float, default=180, help="Read-only polling budget per startup/menu/Live phase; maximum 600.")
    parser.add_argument("--poll-interval", type=float, default=2, help="Seconds between fresh startup observations; no action is retried.")
    args = parser.parse_args(argv)
    root = None
    try:
        require(args.config is not None, "configuration_missing", "Set SIMS4_CONFIG or supply --config.")
        require(1 <= args.parallelism <= 32, "invalid_parallelism", "Use parallelism 1–32.")
        require(0 <= args.startup_seconds <= 600 and 0 <= args.poll_interval <= 10
                and (args.startup_seconds == 0 or args.poll_interval >= .25),
                "invalid_poll_budget", "Use a bounded startup budget and polling interval of at least 0.25 seconds.")
        root, config, manifest = prepare_run(args.config, args)
        with run_lock(root):
            if args.mode == "offline":
                result = run_offline(root, manifest, args.parallelism)
            elif args.mode == "readiness":
                result = readiness(root, config, manifest, args.parallelism)
            elif args.mode == "forms":
                require(args.operator_initiate and args.forms_plan is not None, "operator_initiation_required",
                        "Forms require --operator-initiate and an exact --forms-plan; no Sim will be created implicitly.")
                from cli_anything.sims4.qualify_forms import run_forms
                result = run_forms(root, config, read_json(args.forms_plan), execute=True,
                                   startup_timeout=args.startup_seconds, poll_interval=args.poll_interval)
            elif args.mode in {"lifecycle-plan", "next-lifecycle-plan", "lifecycle"}:
                require(args.target_plan is not None, "lifecycle_target_missing", "Supply --target-plan with the exact marked test-save identities.")
                require(args.mode != "lifecycle" or args.operator_initiate, "operator_initiation_required",
                        "Lifecycle actions require the explicit --operator-initiate flag; no input was sent.")
                from cli_anything.sims4.qualify_lifecycle import run_lifecycle, next_saved_plan
                if args.mode == "next-lifecycle-plan":
                    result = next_saved_plan(root, config, read_json(args.target_plan))
                else:
                    result = run_lifecycle(root, config, manifest, read_json(args.target_plan), execute=args.mode == "lifecycle",
                                           startup_timeout=args.startup_seconds, poll_interval=args.poll_interval)
            else:
                result = release(root, manifest)
            code = 0 if args.mode != "release" else 2
            report_path = root / args.mode / "result.json" if args.mode in {"lifecycle", "forms"} else root / ((args.mode if args.mode != "readiness" else "runtime") + ".json")
            summary = dict(schema=SCHEMA, mode=args.mode, state="planned" if args.mode in {"lifecycle-plan", "next-lifecycle-plan"} else "passed" if code == 0 else "blocked",
                           run_id=manifest["run_id"], report=str(report_path),
                           reason=result.get("reason"), player_release_qualified=False)
            write_json(root / "summary.json", summary)
            print(json.dumps(summary))
            return code
    except (Blocked, OSError, ValueError, RuntimeError) as exc:
        summary = dict(schema=SCHEMA, mode=args.mode, state="blocked", reason=getattr(exc, "reason", "qualification_error"),
                       detail=str(exc)[:1000], run_id=root.name if root else None, player_release_qualified=False)
        if root is not None and summary["reason"] != "run_locked":
            write_json(root / "summary.json", summary)
        print(json.dumps(summary))
        return 2
    except Exception as exc:
        summary = dict(schema=SCHEMA, mode=args.mode, state="failed", reason="qualification_regression",
                       detail=f"{type(exc).__name__}: {exc}"[:1000], run_id=root.name if root else None,
                       player_release_qualified=False)
        if root is not None:
            write_json(root / "summary.json", summary)
        print(json.dumps(summary))
        return 1


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
