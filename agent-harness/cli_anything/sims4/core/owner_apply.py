"""Reviewed Live appearance edits through Apex's authenticated Studio owner."""
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal

from cli_anything.sims4.core.live import _Session, _form, _id, _integer, _pattern, _sha
from cli_anything.sims4.core.menus import _write
from cli_anything.sims4.utils.sims4_backend import plain, separate, strict_json

_HEX = r"[0-9A-F]{16}"
_TOKEN = r"[0-9a-f]{32}"
_SLOT_KEYS = ("index", "category", "ordinal", "outfit_id")
_ROW_KEYS = ("index", "body_type", "target", "cas_part_id", "color_hex", "object_id", "layer_id")
_WORLD_KEYS = ("world_revision", "save_guid", "save_slot", "zone_id", "household_id", "client_id", "active_sim_id")


class OwnerMoved(ValueError):
    """The game-owned selection no longer identifies this reviewed target."""


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                             separators=(",", ":")).encode("ascii")).hexdigest()


def _ok(result, operation):
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise ValueError(f"Apex did not acknowledge {operation}. Inspect the Studio owner before continuing.")
    return result


def _world(session, sim):
    value = _ok(session.request("test_gameplay", value={"operation": "world_status"}, test=True), "Live selector")
    if value.get("active_sim_id") != sim:
        raise OwnerMoved("Select the exact target Sim in the loaded Live household.")
    _sha(value.get("world_revision"), "Live owner revision")
    for name in ("save_guid", "zone_id", "client_id", "household_id"):
        _id(value.get(name), name.replace("_", " "))
    _integer(value.get("save_slot"), 0, 0xffffffff, "Save slot")
    return {name: value[name] for name in _WORLD_KEYS}


def _wardrobe(inventory):
    if type(inventory) is not list or not 1 <= len(inventory) <= 128:
        raise ValueError("The Studio wardrobe inventory is incomplete.")
    outfits = []
    total = 0
    for index, outfit in enumerate(inventory):
        if (type(outfit) is not dict or type(outfit.get("index")) is not int or outfit["index"] != index
                or type(outfit.get("parts")) is not list):
            raise ValueError("The native outfit order or inventory changed.")
        _integer(outfit.get("category"), 0, 255, "Outfit category")
        _integer(outfit.get("ordinal"), 0, 127, "Outfit ordinal")
        _id(outfit.get("outfit_id"), "outfit ID")
        rows = []
        for ordinal, row in enumerate(outfit["parts"]):
            if (type(row) is not dict or type(row.get("index")) is not int or row["index"] != ordinal
                    or row.get("target") != f'{index}:{row.get("body_type")}:{ordinal}'):
                raise ValueError("A Studio part row lacks its exact outfit/body/index identity.")
            _integer(row.get("body_type"), 0, 0xffffffff, "Body type")
            _id(row.get("cas_part_id"), "CAS part ID")
            if row.get("color_hex") is not None:
                _pattern(row["color_hex"], _HEX, "packed color")
            if row.get("object_id") is not None and row["object_id"] != "0":
                _id(row["object_id"], "equipped object ID")
            if row.get("layer_id") is not None:
                _integer(row["layer_id"], 0, 0xffffffff, "Layer ID")
            rows.append({key: row[key] for key in _ROW_KEYS})
            total += 1
            if total > 16384:
                raise ValueError("The native wardrobe exceeds the complete Studio inventory bound.")
        outfits.append({**{key: outfit[key] for key in _SLOT_KEYS}, "parts": rows})
    return outfits


def _row(wardrobe, outfit, part):
    _integer(outfit, 0, 127, "Outfit index")
    _integer(part, 0, 16383, "Part index")
    if outfit >= len(wardrobe) or part >= len(wardrobe[outfit]["parts"]):
        raise ValueError("The exact existing outfit and part row are unavailable.")
    return wardrobe[outfit]["parts"][part]


def _observe(session, sim, form, outfit, part):
    _id(sim)
    _form(form)
    world = _world(session, sim)
    data, owner = session.studio_status(sim, form)
    _ok(data, "Studio owner")
    if (not isinstance(owner, dict) or type(data.get("current_form_flags")) is not int
            or data["current_form_flags"] != form or data.get("appearance_source") != "Current live form"
            or type(data.get("current_outfit_index")) is not int or data["current_outfit_index"] != outfit):
        raise OwnerMoved("The Studio form or outfit differs from the active Live selection.")
    if _world(session, sim) != world:
        raise OwnerMoved("The native Live selector changed during Studio observation.")
    wardrobe = _wardrobe(data.get("outfit_inventory"))
    row = _row(wardrobe, outfit, part)
    target = {
        "world": world, "generation": session.generation, "form": form,
        "slot": {key: wardrobe[outfit][key] for key in _SLOT_KEYS},
        "part_index": part, "layer_id": row["layer_id"], "body_type": row["body_type"],
        "lane": owner["lane"],
    }
    state = {
        "target": target, "part": row, "wardrobe_sha256": _digest(wardrobe),
        "appearance_sha256": _sha(owner["appearance_sha256"], "native appearance"),
        "history_node": _pattern(data.get("history_cursor"), _TOKEN, "Studio history node"),
        "pending_preview": data.get("pending_preview"),
    }
    if state["pending_preview"] is not None:
        _pattern(state["pending_preview"], _TOKEN, "Studio preview")
    return {**state, "revision": _digest(state)}, wardrobe


def _catalog_color(session, target, row, appearance):
    editor = _ok(session.studio(target["world"]["active_sim_id"], target["form"], "color_inspect",
                                row["target"]), "Studio packed color inspection").get("color_editor")
    match = (isinstance(editor, dict) and editor.get("target") == row["target"]
             and editor.get("cas_part_id") == row["cas_part_id"] and editor.get("color_hex") == row["color_hex"]
             and editor.get("appearance_sha256") == appearance and editor.get("resource_key_query") == "native-key")
    if not match:
        raise ValueError("The effective native CAS part or packed preimage changed.")
    resource = _pattern(editor.get("resource_tgi"), r"034AEECB:[0-9A-F]{8}:[0-9A-F]{16}", "CASP TGI")
    if int(resource.rsplit(":", 1)[1], 16) != int(row["cas_part_id"]):
        raise ValueError("The effective resource does not match the equipped CASP instance.")
    return _sha(editor.get("resource_sha256"), "effective CASP digest"), editor.get("channels")


def _row_after(wardrobe, before, after):
    target = before["target"]
    outfit = target["slot"]["index"]
    part = target["part_index"]
    # Only one previously observed row can differ. Do not reconstruct the
    # native wardrobe. Apex retains its complete opaque serialized preimage.
    wardrobe[outfit]["parts"][part] = after
    return _digest(wardrobe)


def _review_folder(ctx, review=None):
    root = plain(Path(ctx.scratch), directory=True)
    for protected in (ctx.profile, ctx.original, ctx.game):
        if protected is not None and not separate(root, Path(protected)):
            raise ValueError("Studio review evidence requires private scratch outside the game and profiles.")
    folder = root / "owner-apply"
    if review is None:
        folder.mkdir(exist_ok=True)
        return plain(folder, directory=True)
    return plain(folder / _sha(review, "owner review digest"), directory=True)


def _checked_json(path):
    entry = plain(path)
    info = entry.stat()
    if info.st_nlink != 1 or not 1 <= info.st_size <= 32 * 1024:
        raise ValueError("Owner review evidence is linked or outside its byte bound.")
    with entry.open("rb") as stream:
        return strict_json(stream.read(32 * 1024 + 1))


def _write_once(path, value):
    _write(path, value, exclusive=True)


def _save_review(ctx, plan):
    root = _review_folder(ctx)
    # Repeated previews of the same pending decision coalesce. A deliberate
    # new edit after a verified Undo needs a distinct intent, even if all
    # appearance and history bytes have returned to the original revision.
    for _ in range(256):
        review = _digest(plan)
        folder = root / review
        if not folder.exists():
            break
        plain(folder, directory=True)
        if _checked_json(folder / "plan.json") != plan:
            raise ValueError("An existing owner review has different content.")
        decision = folder / "decision.json"
        if not decision.exists():
            break
        previous = _checked_json(decision)
        reverted = folder / "rollback-result.json"
        if reverted.exists():
            previous = _checked_json(reverted)
            if previous.get("after") != plan["before"] or previous.get("readback_verified") is not True:
                raise ValueError("The previous Undo no longer matches the selected owner.")
        elif (folder / "apply-result.json").exists():
            previous = _checked_json(folder / "apply-result.json")
        if (previous.get("review") != review or previous.get("state") not in ("rolled-back", "stashed")
                or (previous.get("state") == "stashed" and previous.get("appearance_written") is not False)):
            raise ValueError("An earlier native submission exists. Inspect its receipt before a new review.")
        plan = {**plan, "supersedes": review}
    else:
        raise ValueError("This review has a long history of reversals. Inspect the retained branch.")
    folder.mkdir(exist_ok=True)
    plain(folder, directory=True)
    try:
        _write_once(folder / "plan.json", plan)
    except FileExistsError:
        if _checked_json(folder / "plan.json") != plan:
            raise ValueError("An existing owner review has different content.") from None
    return {"state": "reviewed", "review": review, "plan": plan, "appearance_written": False}


def _load_review(ctx, review):
    folder = _review_folder(ctx, review)
    plan = _checked_json(folder / "plan.json")
    if (not isinstance(plan, dict) or plan.get("version") != 1
            or plan.get("configuration") != ctx.binding or _digest(plan) != review):
        raise ValueError("The owner review differs from its immutable plan or trusted configuration.")
    return folder, plan


def _target_observation(session, target):
    return _observe(session, target["world"]["active_sim_id"], target["form"],
                    target["slot"]["index"], target["part_index"])


def _different(before, current):
    return [key for key in ("target", "part", "wardrobe_sha256", "appearance_sha256", "history_node", "pending_preview")
            if before[key] != current[key]]


def _result(folder, phase, payload):
    _retain(folder / (phase + "-result.json"), payload)
    return payload


def _retain(path, value):
    try:
        _write_once(path, value)
    except FileExistsError:
        if _checked_json(path) != value:
            raise ValueError("The retained owner receipt changed.") from None


def _request_record(folder, phase, purpose, review, token, generation):
    path = folder / (phase + "-" + purpose + "-request.json")
    binding = {"review": review, "preview_id": token, "generation": generation,
               "action": "studio_" + ("apply" if purpose == "apply" else "cancel")}

    def submitted(action, request_id):
        if action != binding["action"]:
            raise ValueError("The issued Apex command differs from this owner transaction.")
        _pattern(request_id, _TOKEN, "Apex request ID")
        _write_once(path, {**binding, "request_id": request_id})

    def read():
        issued = _checked_json(path)
        if any(issued.get(k) != v for k, v in binding.items()):
            raise ValueError("The issued request belongs to a different owner transaction.")
        return _pattern(issued.get("request_id"), _TOKEN, "Apex request ID")

    return path, submitted, read


def _terminal(session, request_id):
    reply = session.request_receipt(request_id)
    state, native = reply.get("state"), reply.get("result")
    if (reply.get("request_id") != request_id or state not in ("completed", "failed", "cancelled")
            or not isinstance(native, dict) or reply.get("ok") is not (state == "completed")
            or native.get("ok") is not (state == "completed")):
        return None, None
    return state, native


def _recoverable_preview(session, target, preview):
    sim, form = target["world"]["active_sim_id"], target["form"]
    check = session.studio(sim, form, "recovery_inspect")
    history = check.get("legacy_history")
    return (check.get("ok") is True and check.get("recovery_pending") is False
            and check.get("appearance_written") is False and isinstance(history, dict)
            and history.get("legacy_history_present") is True
            and history.get("legacy_pending") is (preview is not None)
            and history.get("legacy_stage") == ("prepared" if preview is not None else None)
            and history.get("legacy_transaction_id") == preview)


def _resolve_dispatch(ctx, folder, plan, phase, review, *, session=None, allow_cancel=False):
    outcome = folder / (phase + "-result.json")
    if outcome.exists():
        return _checked_json(outcome)
    pending = {"ok": False, "review": review, "state": "unresolved", "request_state": "unresolved", "phase": phase,
               "native_apply_intent_recorded": True, "automatic_replay_authorized": False,
               "message": "The native Apply outcome is unresolved. Inspect its receipt. Do not repeat Apply."}
    try:
        intent = _checked_json(folder / (phase + "-intent.json"))
        before = intent["preimage"]
        target = before["target"]
        dispatch = _checked_json(folder / (phase + "-dispatch.json"))
        token = _pattern(dispatch.get("preview_id"), _TOKEN, "owned Studio preview")
        if intent.get("review") != review or intent.get("phase") != phase or dispatch.get("review") != review:
            return pending
        _, _, read_request = _request_record(folder, phase, "apply", review, token, target["generation"])
        request_id = read_request()
        pending["request_id"] = request_id
        native_proof = folder / (phase + "-native-receipt.json")
        if native_proof.exists():
            retained = _checked_json(native_proof)
            if retained.get("request_id") == request_id:
                pending.update(retained)
        session = session if session is not None else _Session(ctx)
        if session.generation != target["generation"]:
            return pending
        state, native = _terminal(session, request_id)
        if state is None:
            return pending
        if state != "completed":
            reason = session.public(native.get("message"))
            if not isinstance(reason, str) or not reason or any(ord(ch) < 32 for ch in reason):
                reason = "Apex refused the guarded Studio preview."
            terminal = {"request_id": request_id, "native_request_state": state, "native_reason": reason[:512]}
            _retain(native_proof, terminal)
            pending.update(terminal)
            pending["message"] = "Apex refused Apply. The prepared preview and preimage still require verification."
            cleanup, observe_cancel, read_cancel = _request_record(folder, phase, "cleanup", review, token, target["generation"])
            if not cleanup.exists():
                if not allow_cancel:
                    return pending
                current, _ = _target_observation(session, target)
                if (current["pending_preview"] != token
                        or any(current[key] != before[key] for key in (
                            "target", "part", "wardrobe_sha256", "appearance_sha256", "history_node"))):
                    return pending
                if not _recoverable_preview(session, target, token):
                    return pending
                sim, form = target["world"]["active_sim_id"], target["form"]
                session.studio(sim, form, "cancel", token, submission_observer=observe_cancel)
            cleanup_id = read_cancel()
            pending["cleanup_request_id"] = cleanup_id
            cleanup_state, cancelled = _terminal(session, cleanup_id)
            if cleanup_state != "completed" or "pending_preview" not in cancelled or cancelled["pending_preview"] is not None:
                return pending
            after, _ = _target_observation(session, target)
            if after != before or not _recoverable_preview(session, target, None):
                return pending
            return _result(folder, phase, {"ok": False, "state": "failed", "review": review,
                "request_state": state, **terminal, "message": terminal["native_reason"],
                "cleanup_request_id": cleanup_id, "preview_cancelled": True, "readback_verified": True,
                "appearance_written": False, "automatic_replay_authorized": False, "after": after})
        after, _ = _target_observation(session, target)
        original = plan["before"]
        expected_wardrobe = plan["after_wardrobe_sha256"] if phase == "apply" else original["wardrobe_sha256"]
        expected_row = plan["after_part"] if phase == "apply" else original["part"]
        if (after["target"] != target or after["pending_preview"] is not None
                or after["wardrobe_sha256"] != expected_wardrobe or after["part"] != expected_row
                or after["appearance_sha256"] != native.get("appearance_sha256")
                or after["history_node"] != native.get("history_cursor")):
            return pending
        if phase == "rollback" and (after["appearance_sha256"] != original["appearance_sha256"]
                                    or after["history_node"] != original["history_node"]):
            return pending
        return _result(folder, phase, {"ok": True, "state": "applied" if phase == "apply" else "rolled-back",
            "review": review, "native_preview_id": token, "request_id": request_id, "request_state": state,
            "after": after, "readback_verified": True, "appearance_written": True,
            "rendered_result_verified": False, "save_reload_verified": False})
    except (OSError, ValueError, KeyError, TypeError):
        return pending
def _review_base(ctx, session, sim, form, outfit, part, expected, origin, source_revision):
    _sha(expected, "expected Live revision")
    _sha(source_revision, "source draft revision")
    if origin not in ("tray", "save", "live"):
        raise ValueError("Provide an exact Tray, save or Live draft origin.")
    before, wardrobe = _observe(session, sim, form, outfit, part)
    if before["revision"] != expected or before["pending_preview"] is not None:
        raise ValueError("The Live owner changed or has a pending Studio preview. Inspect it again.")
    return {"version": 1, "configuration": ctx.binding, "origin": origin,
            "source_revision": source_revision, "before": before}, wardrobe


def _preview_matches(preview, token, before, expected_wardrobe):
    _ok(preview, "exact Studio preview")
    delta = preview.get("preview_delta")
    if (preview.get("preview_id") != token or preview.get("pending_preview") != token
            or preview.get("appearance_sha256") != before["appearance_sha256"]
            or not isinstance(delta, dict) or delta.get("changed_fields") != ["__outfits__"]
            or type(delta.get("part_change_count")) is not int or delta["part_change_count"] != 1
            or delta.get("part_changes_truncated") is not False
            or _digest(_wardrobe(preview.get("preview_outfit_inventory"))) != expected_wardrobe):
        raise ValueError("The game-owned preview differs from the exact one-row review.")


def _commit(ctx, review, phase, expected=None):
    folder, plan = _load_review(ctx, review)
    if phase == "apply" and (folder / "rollback-intent.json").exists():
        raise ValueError("This submission has an Undo request. Review the current state before applying again.")
    outcome = folder / (phase + "-result.json")
    if outcome.exists():
        return _checked_json(outcome)
    decision = folder / "decision.json"
    if decision.exists():
        recorded = _checked_json(decision)
        if recorded.get("state") == "stashed":
            raise ValueError("This draft is stashed. Prepare a fresh review from the current Live owner.")
        if phase == "apply":
            raise ValueError("An earlier submission is unresolved. Inspect the native Studio journal; do not replay.")
    intent = folder / (phase + "-intent.json")
    if intent.exists():
        raise ValueError("An earlier submission is unresolved. Inspect the native Studio journal; do not replay.")
    session = _Session(ctx)
    try:
        base, _ = _target_observation(session, plan["before"]["target"])
    except OwnerMoved:
        return {"state": "conflict", "review": review, "differences": ["target"], "appearance_written": False}
    if phase == "apply":
        before, wanted = plan["before"], plan["after_wardrobe_sha256"]
        action, value = plan["action"], plan["value"]
    else:
        accepted = _checked_json(folder / "apply-result.json")
        if (accepted.get("state") != "applied" or accepted.get("review") != review
                or accepted["after"]["part"] != plan["after_part"]
                or accepted["after"]["wardrobe_sha256"] != plan["after_wardrobe_sha256"]
                or accepted["after"]["target"] != plan["before"]["target"]
                or _sha(expected, "post-Apply revision") != accepted["after"]["revision"]):
            raise ValueError("Rollback requires the exact independently verified post-Apply revision.")
        before, wanted = accepted["after"], plan["before"]["wardrobe_sha256"]
        action, value = "jump", plan["before"]["history_node"]
    if base["revision"] != before["revision"]:
        return {"state": "conflict", "review": review, "differences": _different(before, base), "appearance_written": False}
    if phase == "apply":
        _write_once(decision, {"review": review, "state": "apply"})
    _write_once(intent, {"review": review, "phase": phase, "preimage": base})
    sim = base["target"]["world"]["active_sim_id"]
    form = base["target"]["form"]
    preview = session.studio(sim, form, action, value)
    token = _pattern(preview.get("preview_id"), _TOKEN, "Studio preview")
    _write_once(folder / (phase + "-preview.json"), {"review": review, "preview_id": token})
    _preview_matches(preview, token, before, wanted)
    check, _ = _target_observation(session, before["target"])
    if check["pending_preview"] != token or any(check[key] != before[key] for key in (
            "target", "part", "wardrobe_sha256", "appearance_sha256", "history_node")):
        raise ValueError("The active target or native preimage changed after Studio preview. Apply was withheld.")
    _write_once(folder / (phase + "-resolution.json"), {"review": review, "preview_id": token, "action": "apply"})
    _write_once(folder / (phase + "-dispatch.json"), {"review": review, "preview_id": token})
    _, submitted, _ = _request_record(folder, phase, "apply", review, token, session.generation)
    try:
        session.studio(sim, form, "apply", token, submission_observer=submitted)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # Only the pre-dispatch UUID and its read-only native receipt can resolve the outcome.
    return _resolve_dispatch(ctx, folder, plan, phase, review, session=session, allow_cancel=True)


def register(api, ctx):
    """Register explicit Live owner transactions alongside the CAS observer."""

    @api.operation("owner_live_target")
    def target(sim_id: str, form: int, outfit_index: int, part_index: int) -> dict:
        """Read a single exact row on the selected Live Sim and active outfit."""
        current, _ = _observe(_Session(ctx), sim_id, form, outfit_index, part_index)
        return current

    @api.operation("owner_live_review_color", scope="preview")
    def review_color(sim_id: str, form: int, outfit_index: int, part_index: int, expected_revision: str,
                     origin: Literal["tray", "save", "live"], source_revision: str,
                     before_color: str, after_color: str) -> dict:
        """Stash an exact packed-color diff for review without starting a native preview."""
        from apex_core import color_shift
        prior = _pattern(before_color, _HEX, "original packed color")
        wanted = _pattern(after_color, _HEX, "reviewed packed color")
        session = _Session(ctx)
        plan, wardrobe = _review_base(ctx, session, sim_id, form, outfit_index, part_index,
                                      expected_revision, origin, source_revision)
        preimage = plan["before"]
        row = preimage["part"]
        if row["color_hex"] != prior or prior == wanted:
            raise ValueError("The exact existing color differs from the supplied before/after edit.")
        resource, limits = _catalog_color(session, preimage["target"], row, preimage["appearance_sha256"])
        if not isinstance(limits, dict):
            raise ValueError("The loaded CASP does not report its native color channel limits.")
        left, right = color_shift.decode(int(prior, 16)), color_shift.decode(int(wanted, 16))
        edits = {name: number for name, number in right.items() if left[name] != number}
        if color_shift.replace(int(prior, 16), edits, limits) != int(wanted, 16):
            raise ValueError("The proposed bits cannot be represented exactly by enabled native channels.")
        after = {**row, "color_hex": wanted}
        plan.update(action="color_edit", after_part=after, after_wardrobe_sha256=_row_after(wardrobe, preimage, after),
                    value={"target": row["target"], "lane": preimage["target"]["lane"], "cas_part_id": row["cas_part_id"],
                           "color_hex": prior, "appearance_sha256": preimage["appearance_sha256"],
                           "resource_sha256": resource, "edits": edits})
        return _save_review(ctx, plan)

    @api.operation("owner_live_review_part", scope="preview")
    def review_part(sim_id: str, form: int, outfit_index: int, part_index: int, expected_revision: str,
                    origin: Literal["tray", "save", "live"], source_revision: str,
                    source_outfit: int, source_part: int, replacement_cas_part_id: str) -> dict:
        """Review copying a compatible existing equipped part into the selected Live row."""
        _id(replacement_cas_part_id, "replacement CASP ID")
        session = _Session(ctx)
        plan, wardrobe = _review_base(ctx, session, sim_id, form, outfit_index, part_index,
                                      expected_revision, origin, source_revision)
        preimage = plan["before"]
        row, source_row = preimage["part"], _row(wardrobe, source_outfit, source_part)
        if (source_row["cas_part_id"] != replacement_cas_part_id
                or source_row["body_type"] != row["body_type"] or source_row["layer_id"] != row["layer_id"]
                or (source_row["color_hex"] is None) != (row["color_hex"] is None)):
            raise ValueError("The existing source CASP, body type, layer or color lane is incompatible.")
        after = {**row, "cas_part_id": source_row["cas_part_id"], "color_hex": source_row["color_hex"]}
        if after == row:
            raise ValueError("The existing source and selected row already match.")
        plan.update(action="part_preview", after_part=after, after_wardrobe_sha256=_row_after(wardrobe, preimage, after),
                    value={"target": row["target"], "source": source_row["target"], "lane": preimage["target"]["lane"],
                           "appearance_sha256": preimage["appearance_sha256"]})
        return _save_review(ctx, plan)

    @api.operation("owner_live_compare")
    def compare(review: str) -> dict:
        """Compare a retained appearance review with the exact current Live selector."""
        _, plan = _load_review(ctx, review)
        try:
            current, _ = _target_observation(_Session(ctx), plan["before"]["target"])
        except OwnerMoved:
            return {"review": review, "state": "conflict", "current": None,
                    "differences": ["target"], "appearance_written": False}
        differences = _different(plan["before"], current)
        return {"review": review, "state": "conflict" if differences else "match",
                "differences": differences, "current": current, "appearance_written": False}

    @api.operation("owner_live_stash", scope="preview")
    def stash(review: str) -> dict:
        """Keep an unsubmitted review for comparison and exclude it from Apply."""
        folder, _ = _load_review(ctx, review)
        record = {"review": review, "state": "stashed", "appearance_written": False}
        try:
            _write_once(folder / "decision.json", record)
        except FileExistsError:
            if _checked_json(folder / "decision.json") != record:
                raise ValueError("This review already has a recorded submission.") from None
        return record

    @api.operation("owner_live_apply", scope="live")
    def apply(review: str) -> dict:
        """Apply the exact approved review via the native Studio preview and owner guard."""
        return _commit(ctx, review, "apply")

    @api.operation("owner_live_rollback", scope="live")
    def rollback(review: str, expected_revision: str) -> dict:
        """Restore the exact prior native history node from its verified post-Apply revision."""
        return _commit(ctx, review, "rollback", expected_revision)

    @api.operation("owner_live_discard_preview", scope="live")
    def discard_preview(review: str, phase: Literal["apply", "rollback"]) -> dict:
        """Cancel only this review's retained, never-dispatched native Studio preview."""
        if phase not in ("apply", "rollback"):
            raise ValueError("Choose the exact review phase.")
        folder, plan = _load_review(ctx, review)
        if (folder / (phase + "-dispatch.json")).exists() or (folder / (phase + "-result.json")).exists():
            raise ValueError("The preview belongs to a completed or unresolved native dispatch. Inspect its history.")
        entry = _checked_json(folder / (phase + "-preview.json"))
        token = _pattern(entry.get("preview_id"), _TOKEN, "owned Studio preview")
        if entry.get("review") != review:
            raise ValueError("The preview does not belong to this review.")
        session = _Session(ctx)
        current, _ = _target_observation(session, plan["before"]["target"])
        if current["pending_preview"] != token:
            raise ValueError("Apex is no longer holding this preview.")
        _write_once(folder / (phase + "-resolution.json"), {"review": review, "preview_id": token, "action": "cancel"})
        target = current["target"]
        cancelled = _ok(session.studio(target["world"]["active_sim_id"], target["form"], "cancel", token),
                        "cancellation of the exact never-dispatched preview")
        after, _ = _target_observation(session, target)
        if (cancelled.get("pending_preview") is not None or after["pending_preview"] is not None
                or any(after[key] != current[key] for key in ("target", "appearance_sha256", "wardrobe_sha256"))):
            raise ValueError("Studio preview cancellation could not be independently verified. Inspect its journal.")
        return _result(folder, phase, {"review": review, "state": "stashed", "preview_cancelled": True,
                                       "appearance_written": False, "after": after})

    @api.operation("owner_live_receipt")
    def receipt(review: str) -> dict:
        """Inspect retained review or mutation evidence without resending a game operation."""
        folder, plan = _load_review(ctx, review)
        for phase in ("rollback", "apply"):
            result = folder / (phase + "-result.json")
            if result.exists():
                return _checked_json(result)
            if (folder / (phase + "-intent.json")).exists():
                dispatch = (folder / (phase + "-dispatch.json")).exists()
                if dispatch:
                    return _resolve_dispatch(ctx, folder, plan, phase, review)
                return {"review": review, "state": "unresolved", "phase": phase,
                        "native_apply_intent_recorded": dispatch, "automatic_replay_authorized": False}
        decision = folder / "decision.json"
        if decision.exists():
            value = _checked_json(decision)
            if value.get("state") == "stashed":
                return value
            return {"review": review, "state": "unresolved", "phase": "apply",
                    "native_apply_intent_recorded": False, "automatic_replay_authorized": False}
        return {"review": review, "state": "reviewed", "appearance_written": False}

    @api.operation("owner_live_reconcile", scope="live")
    def reconcile(review: str, phase: Literal["apply", "rollback"]) -> dict:
        """Check the exact issued request and cancel only its proved unchanged rejected preview."""
        if phase not in ("apply", "rollback"):
            raise ValueError("Choose the exact submitted review phase.")
        folder, plan = _load_review(ctx, review)
        if not (folder / (phase + "-dispatch.json")).exists():
            raise ValueError("This review has no native Apply dispatch to reconcile.")
        return _resolve_dispatch(ctx, folder, plan, phase, review, allow_cancel=True)

    def single_decision(sim_id,choice):
        _id(sim_id)
        session=_Session(ctx)
        world=_world(session,sim_id)
        reply=session.studio(sim_id,1,"single_owner_decision",choice)
        if reply.get("ok") is True:
            owner=reply.get("owner")
            if (not isinstance(owner,list) or len(owner)!=4 or reply.get("sim_id")!=sim_id
                    or any(str(v)!=str(world[k]) for v,k in zip(owner,("save_guid","save_slot","household_id","zone_id")))):
                raise RuntimeError("The single Human decision did not return its exact owner.")
            reply["owner"]={k:world[k] for k in ("save_guid","save_slot","household_id","zone_id")}
        return session.public(reply)

    @api.operation("owner_live_cache_review")
    def review_cache(sim_id:str)->dict:
        """Compare a detached Human-only Studio cache with the last observed active appearance and retain both versions."""
        return single_decision(sim_id,{"action":"review"})

    @api.operation("owner_live_keep_current",scope="live")
    def keep_current(sim_id:str,expected_revision:str)->dict:
        """Resolve one reviewed Human-only cache conflict in favor of the current Sim. Archive the old record without changing the Sim."""
        return single_decision(sim_id,{"action":"keep-live","revision":_sha(expected_revision,"Human cache review")})

    @api.operation("owner_live_resolve_rollback", scope="live")
    def resolve_rollback(sim_id: str, form: int, transaction_id: str, marker_sha256: str) -> dict:
        """Archive one affirmed failed rollback after Apex verifies the original complete owners."""
        _id(sim_id)
        _form(form)
        _pattern(transaction_id, _TOKEN, "Studio rollback transaction ID")
        _sha(marker_sha256, "Studio recovery marker SHA-256")
        session = _Session(ctx)
        world = _world(session, sim_id)
        marker = _ok(session.studio(sim_id, form, "recovery_inspect"), "retained Studio marker")
        expected = {"transaction_id": transaction_id, "marker_sha256": marker_sha256,
                    "save_guid": world["save_guid"], "sim_id": sim_id, "form": form}
        if (marker.get("recovery_pending") is not True
                or any(type(marker.get(name)) is not type(value) or marker[name] != value
                       for name, value in expected.items())):
            raise ValueError("The retained Studio marker does not match the current Live owner and reviewed digest.")
        result = session.studio(sim_id, form, "resolve_rollback",
                                {"transaction_id": transaction_id, "marker_sha256": marker_sha256})
        if result.get("ok") is False:
            return session.public(result)
        if (result.get("ok") is not True or result.get("state") != "resolved-failed-rollback"
                or result.get("household_id") != world["household_id"]
                or any(type(result.get(name)) is not type(value) or result[name] != value
                       for name, value in expected.items())
                or result.get("archive_verified") is not True
                or any(result.get(name) is not False for name in (
                    "recovery_pending", "appearance_written", "bank_written", "journal_written",
                    "simulation_mutated", "automatic_replay_authorized"))):
            raise RuntimeError("Apex did not verify the exact rollback marker archive. Inspect its native receipt.")
        _sha(result.get("journal_sha256"), "verified unchanged Studio journal SHA-256")
        return session.public(result)
