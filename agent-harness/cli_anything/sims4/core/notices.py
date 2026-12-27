"""Acknowledge the exact harmless Apex save refusal; never retry its save."""
from __future__ import annotations

from pathlib import Path
import re
import time

from . import menus, screen
from .live import _Session, _pattern
from ..utils.sims4_backend import checksum, plain, strict_json


_KIND = "apex-save-preservation-refusal"
_BODY = (
    "apex could not finish automatic appearance preservation",
    "for this save. originals and edited forms remain retained:",
    "the save was not started.",
)
_MAX_AGE = 120


def _root(ctx) -> Path:
    base = plain(Path(ctx.scratch), directory=True)
    for name in ("profile", "original", "game"):
        protected = getattr(ctx, name, None)
        if protected is not None and (base == Path(protected) or Path(protected) in base.parents):
            raise ValueError("Notice evidence must remain outside profiles and the game installation")
    root = base / "notices"
    root.mkdir(exist_ok=True)
    return plain(root, directory=True)


def _read(path: Path) -> dict:
    path = plain(path)
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("Notice receipt exceeds its bounded JSON size")
    value = strict_json(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError("Notice proof must be an object")
    return value


def _recognize(observation: dict) -> dict:
    """Only the complete measured QA04 not-started refusal permits its one OK."""
    unknown = {"recognized": False, "kind": None, "acknowledge_permitted": False,
               "save_not_started_verified": False, "save_resubmitted": False}
    if (not isinstance(observation, dict) or observation.get("blocked")
            or observation.get("overlay") is not False
            or (observation.get("width"), observation.get("height")) != (2560, 1385)):
        return {**unknown, "reason": "unknown-or-obstructed-notice"}
    lines = observation.get("lines")
    if not isinstance(lines, list) or len(lines) != 4:
        return {**unknown, "reason": "incomplete-or-ambiguous-refusal"}
    rows = {}
    for line in lines:
        if not isinstance(line, dict) or not isinstance(line.get("text"), str):
            return {**unknown, "reason": "untyped-notice-text"}
        label = " ".join(line["text"].split()).casefold()
        # This sole punctuation alias is the actual OCR semicolon/colon error.
        if label == _BODY[1][:-1] + ";":
            label = _BODY[1]
        if label in ("ok", "0k"):
            label = "ok"
        rect = line.get("rect")
        if (not isinstance(rect, list) or len(rect) != 4 or any(type(n) is not int for n in rect)
                or not 0 <= rect[0] < rect[2] <= observation["width"]
                or not 0 <= rect[1] < rect[3] <= observation["height"]):
            return {**unknown, "reason": "unmeasured-notice-text"}
        rows.setdefault(label, []).append(rect)
    if set(rows) != set((*_BODY, "ok")) or any(len(value) != 1 for value in rows.values()):
        return {**unknown, "reason": "not-the-exact-not-started-refusal"}
    body = [rows[label][0] for label in _BODY]
    button = rows["ok"][0]
    width, height = observation["width"], observation["height"]
    if (max(row[0] for row in body)-min(row[0] for row in body) > 3
            or not all(body[i][3] < body[i+1][1] <= body[i][3]+12 for i in range(2))
            or any(not width*.4 < row[0] < row[2] < width*.6 or not height*.44 < row[1] < row[3] < height*.51 for row in body)
            or not width*.48 < button[0] < button[2] < width*.52
            or not body[-1][3]+30 < button[1] < button[3] < height*.57):
        return {**unknown, "reason": "refusal-layout-differs-from-qualified-dialog"}
    point = {"x": round((button[0]+button[2])/2), "y": round((button[1]+button[3])/2)}
    return {"recognized": True, "kind": _KIND, "acknowledge_permitted": True,
            "save_not_started_verified": True, "diagnostic_source": "complete-native-apex-refusal-text",
            "originals_and_edits_retained_text_verified": True, "preservation_problem_resolved": False,
            "save_resubmitted": False, "ok_target": point, "body_rectangles": body, "ok_rectangle": button}


def _verified_frame(ctx, observation: dict) -> dict:
    # screen._frame verifies the exact backbuffer hash and approved frame ID.
    frame = screen._frame(ctx, observation)
    result = _recognize(observation)
    return {**result, "image_sha256": checksum(frame)}


def _gate(root: Path, generation: str) -> Path:
    return root / ("ack-" + generation + ".json")


def _paused_return(observation: dict) -> bool:
    if observation.get("surface") != "paused-live" or observation.get("blocked") or observation.get("overlay") is not False:
        return False
    labels = [" ".join(row.get("text", "").split()).casefold() for row in observation.get("lines", [])]
    # The actual QA04 acknowledged destination has these three independent HUD
    # readbacks. Unknown additional dialogs do not qualify as a finished return.
    return (len(labels) == 3 and labels.count("paused") == 1
            and sum(re.fullmatch(r"[s§$] ?[0-9]{1,3}(?:,[0-9]{3})*", label) is not None for label in labels) == 1
            and sum(re.fullmatch(r"(?:sun|mon|tue|wed|thu|fri|sat)\. [0-9]{1,2}:[0-9]{2} (?:am|pm)", label) is not None for label in labels) == 1)


def _inspect(ctx, pid: int) -> dict:
    if type(pid) is not int or not 0 < pid < 2**32:
        raise ValueError("Use the exact positive running game PID")
    root = _root(ctx)
    session = _Session(ctx)
    if session.identity["pid"] != pid:
        raise ValueError("The requested notice game PID changed")
    observed = screen._observe(ctx, session)
    if observed.get("pid") != pid:
        raise ValueError("Fresh notice frame belongs to another game PID")
    recognized = _verified_frame(ctx, observed)
    if _gate(root, session.generation).exists():
        recognized.update(acknowledge_permitted=False, reason="this-process-already-owns-one-notice-acknowledgement")
    revision = observed["revision"]
    if recognized["recognized"]:
        menus._write(root / f"observe-{revision}.json", {
            "expected_pid": pid, "generation": session.generation, "created": time.time(),
            "observation": observed, "recognized": recognized,
        }, exclusive=True)
    return {"ok": True, **recognized, "revision": revision if recognized["recognized"] else None,
            "frame": observed, "input_submitted": False}


def _acknowledge(ctx, revision: str) -> dict:
    _pattern(revision, r"[a-f0-9]{64}", "notice observation revision")
    root = _root(ctx)
    saved = _read(root / f"observe-{revision}.json")
    if not 0 <= time.time()-saved["created"] <= _MAX_AGE:
        raise ValueError("Notice observation expired; inspect the current modal")
    session = _Session(ctx)
    if session.generation != saved["generation"] or session.identity["pid"] != saved["expected_pid"]:
        raise ValueError("The exact notice process generation changed")
    receipt = _gate(root, session.generation)
    if receipt.exists():
        prior = _read(receipt)
        if prior.get("revision") == revision:
            return {**prior, "acknowledgement_repeated": False, "already_recorded": True,
                    "proof_path": str(receipt), "proof_sha256": checksum(receipt)}
        return {"ok": False, "acknowledged": False, "input_submitted": False,
                "save_resubmitted": False, "reason": "a-notice-acknowledgement-already-owns-this-process"}
    recognized = _verified_frame(ctx, saved["observation"])
    if not recognized["recognized"] or not recognized["save_not_started_verified"]:
        raise ValueError("Only the exact Apex not-started save refusal can be acknowledged")
    if recognized != {k:v for k,v in saved["recognized"].items() if k != "reason"}:
        raise ValueError("The recorded refusal changed")
    proof = {"ok": False, "acknowledged": False, "kind": _KIND, "revision": revision,
             "generation": session.generation, "expected_pid": saved["expected_pid"],
             "save_not_started_verified": True, "save_resubmitted": False,
             "preservation_problem_resolved": False, "input_submitted": None,
             "ui_transition_verified": False, "outcome": "acknowledgement-intent"}
    menus._write(receipt, proof, exclusive=True)

    def preflight(before, current, gesture):
        if current.get("pid") != saved["expected_pid"]:
            raise ValueError("Fresh refusal belongs to another PID")
        fresh = _verified_frame(ctx, current)
        if ({k:v for k,v in fresh.items() if k != "image_sha256"}
                != {k:v for k,v in recognized.items() if k != "image_sha256"}):
            raise ValueError("The exact fresh not-started refusal or measured OK changed")
        if gesture != {"kind": "click", "button": "left", **fresh["ok_target"]}:
            raise ValueError("Only this measured refusal OK is permitted")
    try:
        delivered = screen._act(ctx, revision, {"kind": "click", "button": "left", **recognized["ok_target"]},
                                "PAUSED", preflight=preflight)
        proof.update(native=delivered, input_submitted=delivered.get("input_submitted"),
                     native_request_id=delivered.get("native_request_id"), outcome="acknowledgement-unverified")
        after = delivered.get("after")
        native = delivered.get("native", {})
        native_verified = (isinstance(native, dict) and native.get("request_state") == "completed"
                           and native.get("execution") == "fixed-native-control"
                           and native.get("request_id") == delivered.get("native_request_id")
                           and re.fullmatch(r"[a-f0-9]{32}", str(native.get("request_id", ""))) is not None
                           and menus._native_input(native, {"width": 2560, "height": 1385}, saved["expected_pid"]))
        if (native_verified and delivered.get("input_submitted") is True and delivered.get("outcome") != "native-input-unresolved"
                and isinstance(after, dict) and after.get("pid") == saved["expected_pid"]):
            recognized_after = _verified_frame(ctx, after)
            if (not recognized_after["recognized"] and not after.get("blocked")
                    and _paused_return(after)
                    and after.get("image_sha256") != saved["observation"]["image_sha256"]):
                proof.update(ok=True, acknowledged=True, ui_transition_verified=True,
                             after=after, outcome="save-refusal-acknowledged")
    except (OSError, ValueError, RuntimeError, TimeoutError, KeyError) as error:
        proof.update(ok=False, acknowledged=False, outcome="acknowledgement-unresolved", message=str(error))
    menus._write(receipt, proof)
    proof.update(proof_path=str(receipt), proof_sha256=checksum(receipt))
    return proof


def acknowledge_current_save_refusal(ctx, pid: int) -> dict:
    """Acknowledge one exact current refusal, or return a reason with no input."""
    acknowledgement_attempted = False
    try:
        inspected = _inspect(ctx, pid)
        if not inspected["acknowledge_permitted"] or not inspected["save_not_started_verified"]:
            return {"ok": False, "acknowledged": False, "input_submitted": False,
                    "save_resubmitted": False, "reason": inspected.get("reason", "not-an-exact-save-refusal"),
                    "observation": inspected}
        acknowledgement_attempted = True
        return _acknowledge(ctx, inspected["revision"])
    except (OSError, ValueError, RuntimeError, TimeoutError, KeyError) as error:
        return {"ok": False, "acknowledged": False, "input_submitted": None if acknowledgement_attempted else False,
                "save_resubmitted": False, "reason": str(error)}


def register(api, ctx):
    @api.operation("notice_inspect", scope="preview")
    def notice_inspect(expected_pid: int) -> dict:
        """Recognize only the exact current Apex not-started save-refusal dialog."""
        return _inspect(ctx, expected_pid)

    @api.operation("notice_acknowledge", scope="live")
    def notice_acknowledge(expected_revision: str) -> dict:
        """Acknowledge one measured refusal OK and verify return to paused Live; never repeat Save."""
        return _acknowledge(ctx, expected_revision)
