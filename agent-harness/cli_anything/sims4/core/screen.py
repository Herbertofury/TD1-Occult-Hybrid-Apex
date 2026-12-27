"""Game-window observations shared by menus, Live, CAS and Build/Buy controls.

All targeting uses verified Apex backbuffers. Neither coordinates nor keystrokes
are sent to the host desktop. A native receipt is not a gameplay postcondition.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import time
import unicodedata
from typing import Any, Literal
from uuid import uuid4

from PIL import Image, ImageChops, ImageStat

from cli_anything.sims4.core import menus, workflows
from cli_anything.sims4.core.live import _Session, _json, _revision
from cli_anything.sims4.core.project import key
from cli_anything.sims4.utils.sims4_backend import Context, plain, checksum, strict_json

NAV = {"escape": 27, "enter": 13, "tab": 9, "space": 32,
       "left": 37, "up": 38, "right": 39, "down": 40, "home": 36, "end": 35,
       "page-up": 33, "page-down": 34}
Button = Literal["left", "right", "middle"]
Key = Literal["f11", "escape", "enter", "tab", "space", "left", "up", "right", "down",
              "home", "end", "page-up", "page-down", "backspace", "delete", "f1", "f2",
              "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "w", "a", "s", "d", "q",
              "e", "z", "x", "c", "v", "comma", "period", "minus", "plus"]
UNSAFE = ("confirm purchase", "buy now", "payment method", "enter your password", "sign in",
          "change password", "verify your identity", "publish to gallery", "share to gallery",
          "privacy policy", "license agreement", "send message", "terms of service",
          "account settings", "delete save", "delete household", "are you sure you want to delete")


def _root(ctx: Context) -> Path:
    p = plain(ctx.scratch, directory=True) / "game-frames"
    p.mkdir(exist_ok=True)
    return plain(p, directory=True)


def _lines(observation: dict) -> list[dict]:
    lines = []
    for item in observation.get("lines", []):
        words = item.get("words", [])
        if not words or not item.get("text", "").strip():
            continue
        edges = [min(w["x"] for w in words), min(w["y"] for w in words),
                 max(w["x"] + w["width"] for w in words), max(w["y"] + w["height"] for w in words)]
        lines.append({"text": item["text"].strip(), "rect": [round(n) for n in edges]})
    return lines


def _observe(ctx: Context, session: _Session, overlay: bool = False) -> dict:
    from game_capture import capture
    from windows_ocr import recognize

    root = _root(ctx)
    frame_id = uuid4().hex
    file = root / (frame_id + ".bmp")
    result = capture(session.state, file, session.owned, overlay=overlay, identity=session.identity,
                     identity_provider=lambda state: session.cli.verified_identity(state, transport=session.transport),
                     background=True)
    if (result.get("ok") is not True or result.get("test_token") != session.token
            or result.get("capture_completed_verified") is not True or result.get("sha256") != checksum(file)):
        raise RuntimeError("No verified local game capture. Check the selected profile and overlay.")
    observed = recognize(file)
    size = [result["width"], result["height"]]
    if size != [observed["width"], observed["height"]] or not observed["ok"]:
        raise ValueError("Observed and captured viewport dimensions disagree.")
    lines = _lines(observed)
    text = "\n".join(l["text"].casefold() for l in lines)
    screen = menus._screen(observed)
    matches = [s for s in UNSAFE if s in text]
    revision = _revision(frame_id, session.generation, result["sha256"])
    state = {"frame": frame_id, "width": size[0], "height": size[1], "lines": lines,
             "surface": screen["surface"], "image_sha256": result["sha256"], "overlay": overlay,
             "revision": revision, "pid": session.identity["pid"], "created": time.time(),
             "blocked": sorted(set(matches) | set(screen.get("blocked_labels", [])))}
    if overlay:
        state["overlay_owner"] = _overlay_owner(session.request("overlay_status"))
    menus._write(root / f"observe-{revision}.json", dict(state, generation=session.generation), exclusive=True)
    return dict(state, image=str(file))


def _frame(ctx: Context, observation: dict) -> Path:
    identifier = observation["frame"]
    if not re.fullmatch(r"[0-9a-f]{32}", identifier):
        raise ValueError("Invalid frame identity.")
    path = plain(_root(ctx) / (identifier + ".bmp"))
    if checksum(path) != observation["image_sha256"]:
        raise ValueError("The observation was changed.")
    return path


def _lot_center(file: Path, world: str) -> tuple[int, int]:
    """Rejoin a moving map by native world, marker and four independent lot edges."""
    from game_map import marker_target
    from windows_ocr import recognize
    with Image.open(file) as image:
        marker = marker_target(image, recognize(file), world)
        if marker.get("marker_shape") != "measured-four-part-diamond":
            raise ValueError("This map marker needs independent ground-footprint qualification.")
        cx, cy = marker["x"], marker["y"]
        if not (160 < cx < image.width - 162 and cy + 180 < image.height):
            raise ValueError("Clipped native lot.")
        # The map lighting changes continuously. Anchor to both sides of
        # the outlined parcel above, across and below the projected center.
        spans = ((45,-75,16),(65,-148,46),(79,-143,67),(113,-95,119),
                 (132,-68,147),(157,-33,86))
        def line(x, y):
            red, green, blue = image.getpixel((x,y))[:3]
            return 195<=red<=216 and 216<=green<=234 and 222<=blue<=244 and blue-red>=19
        for dy,left,right in spans:
            if not all(any(line(cx+dx+d,cy+dy) for d in range(-4,5)) for dx in (left,right)):
                raise ValueError("The occupied lot outline or map zoom changed.")
        return cx+20,cy+113


def _same_target(ctx: Context, before: dict, current: dict, gesture: dict) -> None:
    if (current.get("blocked") or before.get("blocked") or
            any(before[k] != current[k] for k in ("pid", "width", "height", "overlay", "surface"))):
        raise ValueError("The target changed or an account, store or consequential dialog is present.")
    if gesture["kind"] == "played-lot":
        p = _lot_center(_frame(ctx,before),gesture["world"])
        q = _lot_center(_frame(ctx,current),gesture["world"])
        if p != q or p != (gesture["x"],gesture["y"]):
            raise ValueError("The marked lot moved during inspection.")
        return
    if "x" in gesture:
        x, y = gesture["x"], gesture["y"]
        if not (0 <= x < current["width"] and 0 <= y < current["height"]):
            raise ValueError("The pointer must be inside the current game frame.")
        area = (max(0, x - 24), max(0, y - 17), min(current["width"], x + 25), min(current["height"], y + 18))
        with Image.open(_frame(ctx, before)) as first, Image.open(_frame(ctx, current)) as last:
            diff = ImageChops.difference(first.crop(area).convert("RGB"), last.crop(area).convert("RGB"))
            if max(ImageStat.Stat(diff).mean) > 8:
                raise ValueError("The target moved or changed. Observe the game again.")
    else:
        # New dialogs and text focus changes must not silently redirect a key.
        if before["lines"] != current["lines"] and before["image_sha256"] != current["image_sha256"]:
            raise ValueError("The visible controls changed. Inspect the intended key target again.")


def _native_payload(request: dict, width: int, height: int) -> tuple[str, dict]:
    base = {"width": width, "height": height}
    kind = request["kind"]
    if kind == "key" and request["key"] == "f11":
        return "apex_overlay_toggle", {}
    if kind == "played-lot":
        return "test_input", dict(base,command=4,x=request["x"],y=request["y"])
    if kind == "key" and request["key"] in NAV:
        return "test_input", dict(base, command=5, x=NAV[request["key"]], y=0)
    if kind in ("wheel-up", "wheel-down") or (kind == "click" and request["button"] == "left"):
        return "test_input", dict(base, command={"click": 4, "wheel-up": 7, "wheel-down": 6}[kind],
                                  x=request["x"], y=request["y"])
    return "test_gesture", {**base, **request}


def _overlay_owner(value: dict) -> dict:
    if (value.get("ok") is not True or value.get("game_window_verified") is not True or
            type(value.get("visible")) is not bool or type(value.get("toggle_events")) is not int or
            not re.fullmatch(r"[a-fA-F0-9]{64}", str(value.get("dll_sha256", "")))):
        raise ValueError("A verified native F11 owner is required.")
    return {k: value[k] for k in ("visible", "toggle_events", "dll_sha256")}


def _toggle_overlay(ctx, session, current, receipt, outcome, expect, dispatched):
    # Background window messages cannot drive a physical keyboard poll.
    # Use Apex's explicit visibility command and check the rendered state.
    original = current["overlay_owner"]
    visible = not original["visible"]
    action = "overlay_show" if visible else "overlay_hide"
    status = session.owned(session.state, action, seconds=8, submission_observer=dispatched)
    outcome.update(native=session.public(status), route="apex-visibility", physical_key_sent=False,
                   intended_visible=visible, outcome="native-input-unresolved")
    menus._write(receipt, outcome)
    if status.get("ok") is not True:
        return outcome
    deadline = time.monotonic() + 4
    while True:
        owner = session.request("overlay_status")
        current_owner = _overlay_owner(owner)
        if (current_owner["toggle_events"] != original["toggle_events"] or
                current_owner["dll_sha256"] != original["dll_sha256"]):
            outcome.update(message="The active F11 owner changed during dispatch.")
            menus._write(receipt, outcome)
            return outcome
        if current_owner["visible"] is visible and (not visible or
                (owner.get("frame_submission_verified") is True and owner.get("rendered_frames", 0) > 0)):
            break
        if time.monotonic() > deadline:
            outcome.update(message="An independent F11 visibility readback is still required.")
            menus._write(receipt, outcome)
            return outcome
        time.sleep(0.08)
    after = _observe(ctx, session, True)
    confirmed = after["overlay_owner"] == current_owner
    matched = bool(expect) and any(s["text"].casefold() == expect.strip().casefold() for s in after["lines"])
    outcome.update(ok=confirmed and (not expect or matched), input_submitted=True,
                   ui_transition_verified=confirmed, expected_label_visible=matched, after=after,
                   rendered_frames=owner.get("rendered_frames"), visible=current_owner["visible"],
                   frame_changed=after["image_sha256"] != current["image_sha256"],
                   outcome="postcondition-observed" if confirmed and (not expect or matched) else "unresolved")
    menus._write(receipt, outcome)
    return outcome


def _act(ctx: Context, revision: str, gesture: dict, expect: str, *, preflight=None, cancel_confirmation=None) -> dict:
    """Once only, including late or failed readback. Record input intent before submission."""
    from reusable_profile import mutation_lock
    root = _root(ctx)
    gate = menus._root(ctx, create=True)
    before = strict_json(plain(root / ("observe-" + key(revision) + ".json")).read_bytes())
    session = _Session(ctx)
    if (session.generation != before["generation"] or before["revision"] != revision or
            not 0 <= time.time() - before["created"] <= 120):
        raise ValueError("Game or frame changed. Request a fresh observation.")
    if len(expect) > 160:
        raise ValueError("Use a short, exact post-action label.")
    with mutation_lock(gate / "menu-navigation"):
        for candidate in (root, gate, workflows._root(ctx, create=True)):
            workflows._unresolved(candidate, session.generation)
        payload_name, payload = _native_payload(gesture, before["width"], before["height"])
        if payload_name == "test_gesture" and session.identity.get("gesture_version") != 1:
            raise ValueError("This running Apex build does not provide the extended gesture adapter.")
        if gesture["kind"] == "drag" and not (
                0 <= gesture["to_x"] < before["width"] and 0 <= gesture["to_y"] < before["height"]
                and 40 <= gesture["duration_ms"] <= 500):
            raise ValueError("Drag inside the viewport for 40–500 milliseconds.")
        receipt = root / ("input-" + revision + ".json")
        if os.path.lexists(receipt):
            raise ValueError("This frame already owns an action. Read its receipt.")
        current = _observe(ctx, session, before["overlay"])
        if cancel_confirmation is not None:
            from .cas_cancel import CancelConfirmation
            if type(cancel_confirmation) is not CancelConfirmation or preflight is not None or expect:
                raise ValueError("Only the bound CAS Exit confirmation can handle the discard surface")
            cancel_confirmation.check(ctx,session,before,current,gesture)
        elif payload_name == "apex_overlay_toggle" and before["overlay"]:
            if (before.get("overlay_owner") != current.get("overlay_owner") or
                    before["blocked"] or current["blocked"] or
                    any(before[k] != current[k] for k in ("pid", "width", "height", "surface"))):
                raise ValueError("F11 state changed. Observe the overlay again.")
        else:
            _same_target(ctx, before, current, gesture)
        if preflight is not None:
            preflight(before, current, gesture)
            if payload_name == "apex_overlay_toggle":
                current["overlay_owner"] = _overlay_owner(session.request("overlay_status"))
        outcome = {"revision": revision, "generation": session.generation, "action": gesture["kind"],
                   "input_submitted": None, "outcome": "dispatch-intent", "ok": False,
                   "ui_transition_verified": False}
        menus._write(receipt, outcome, exclusive=True)

        def dispatched(action, native_id):
            outcome["native_request_id"] = native_id
            menus._write(receipt, outcome)

        if payload_name == "apex_overlay_toggle":
            return _toggle_overlay(ctx, session, current, receipt, outcome, expect, dispatched)
        status = session.owned(session.state, payload_name, seconds=8,
                               value=_json({"test_token": session.token, "value": payload}),
                               submission_observer=dispatched)
        outcome["input_submitted"] = status.get("input_submitted")
        outcome["native"] = session.public(status)
        verified = menus._native_input(status, payload, session.identity["pid"])
        if payload_name == "test_gesture":
            metrics = status.get("window_metrics", {})
            verified = (status.get("gesture_protocol") == 1 and status.get("native_code") == 0
                        and status.get("input_state") == 4 and status.get("ok") is True
                        and status.get("window_messages_accepted") is True
                        and status.get("os_cursor_moved") is False and status.get("input_submitted") is True
                        and status.get("foreground_changed") is False and isinstance(metrics, dict)
                        and metrics.get("available") is True and metrics.get("overlay_pid") == session.identity["pid"]
                        and (metrics.get("width"), metrics.get("height")) == (payload["width"], payload["height"]))
        if not verified:
            outcome.update(outcome="native-input-unresolved", message="Inspect the current frame before any new input.")
            menus._write(receipt, outcome)
            return outcome
        outcome.update(outcome="submitted", input_submitted=True)
        menus._write(receipt, outcome)
        after = _observe(ctx, session, before["overlay"])
        matched = bool(expect) and any(s["text"].casefold() == expect.strip().casefold() for s in after["lines"])
        was_present = bool(expect) and any(s["text"].casefold() == expect.strip().casefold() for s in current["lines"])
        verified = matched and not was_present
        outcome.update(after=after, frame_changed=after["image_sha256"] != current["image_sha256"],
                       ui_transition_verified=verified, expected_label_visible=matched, ok=verified if expect else True,
                       outcome="postcondition-observed" if verified else "delivery-only" if not expect else "unresolved")
        if expect and not verified:
            outcome["message"] = "The requested new label was not independently confirmed. Do not repeat the input."
        menus._write(receipt, outcome)
        return outcome


def register(api: Any, ctx: Context) -> None:
    @api.operation("screen_select_lot", scope="live")
    def select_lot(revision: str, world: str) -> dict:
        """Select the outlined played lot below the sole verified marker. Does not press Play."""
        saved = strict_json(plain(_root(ctx) / ("observe-" + key(revision) + ".json")).read_bytes())
        x,y = _lot_center(_frame(ctx,saved),world)
        return _act(ctx,revision,dict(kind="played-lot",x=x,y=y,world=world),"")

    @api.operation("screen_observe", scope="preview")
    def observe(overlay: bool = False) -> dict:
        """Capture the exact marked game's client image and local OCR boxes for any in-game panel."""
        return _observe(ctx, _Session(ctx), overlay)

    @api.operation("screen_pointer", scope="live")
    def pointer(revision: str, x: int, y: int,
                kind: Literal["click", "hover", "double-click", "wheel-up", "wheel-down"] = "click",
                button: Button = "left", expect: str = "") -> dict:
        """Submit a verified game-client pointer action once. Optional expect names a new visible label."""
        value = {"kind": kind, "x": x, "y": y}
        if kind in ("click", "double-click"):
            value["button"] = button
        elif button != "left":
            raise ValueError("A wheel or hover has no alternate button.")
        return _act(ctx, revision, value, expect)

    @api.operation("screen_drag", scope="live")
    def drag(revision: str, x: int, y: int, to_x: int, to_y: int,
             button: Button = "left", duration_ms: int = 180, expect: str = "") -> dict:
        """Send one bounded drag within a fresh game window for camera, placement or a CAS adjustment."""
        return _act(ctx, revision, dict(kind="drag", x=x, y=y, to_x=to_x, to_y=to_y,
                                        button=button, duration_ms=duration_ms), expect)

    @api.operation("screen_key", scope="live")
    def press(revision: str, key: Key, expect: str = "") -> dict:
        """Send one navigation key to the matched game. No global hotkeys or desktop focus changes."""
        return _act(ctx, revision, {"kind": "key", "key": key}, expect)

    @api.operation("screen_text", scope="live")
    def text(revision: str, text: str, field: Literal["sim-name", "household-name", "catalog", "save-name",
             "lot-name", "outfit-name", "search", "description"], expect: str = "") -> dict:
        """Type printable text into the selected local game field. No console or account input."""
        if not 1 <= len(text) <= 96 or any(not c.isprintable() or unicodedata.category(c).startswith("C")
                                         or c in "~\x60" for c in text):
            raise ValueError("Use 1–96 printable game text characters.")
        return _act(ctx, revision, {"kind": "text", "text": text}, expect)

    @api.operation("screen_receipt")
    def receipt(revision: str) -> dict:
        """Observe an earlier game input without repeating it. Delivery and UI change are separate."""
        result = strict_json(plain(_root(ctx) / ("input-" + key(revision) + ".json")).read_bytes())
        return {"observation": result}
