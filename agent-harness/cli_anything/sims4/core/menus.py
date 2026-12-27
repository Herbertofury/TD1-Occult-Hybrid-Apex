"""Observe native menu surfaces and submit one owned navigation input."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from time import monotonic, sleep, time
from uuid import uuid4

from .export import _digest, _json as _read_json, _ordinary
from .live import _Session, _expect, _json, _pattern, _revision


@dataclass(frozen=True)
class Action:
    label: str | None
    destinations: tuple[str, ...]


ACTIONS = {
    "home": {
        "list-load-games": Action("load game", ("load-list",)),
        "new-game": Action("new game", ("cas",)),
        "open-gallery": Action("gallery", ("gallery", "gallery-library", "gallery-community")),
        "open-menu": Action(None, ("pause-menu",)),
    },
    "paused-live": {"open-menu": Action(None, ("pause-menu",))},
    "pause-menu": {
        "open-options": Action("game options", ("options",)),
        "open-exit-dialog": Action("exit game", ("exit-dialog", "home-exit")),
        "close-modal": Action(None, ("home", "paused-live")),
    },
    "load-list": {"close-modal": Action(None, ("home",))},
    "options": {"close-modal": Action(None, ("pause-menu", "home", "paused-live"))},
    "gallery": {
        "browse-library": Action("my library", ("gallery-library",)),
        "browse-community": Action("community", ("gallery-community",)),
        "close-modal": Action(None, ("home", "paused-live", "pause-menu")),
    },
    "gallery-library": {
        "browse-community": Action("community", ("gallery-community",)),
        "close-modal": Action(None, ("home", "paused-live", "pause-menu")),
    },
    "gallery-community": {
        "browse-library": Action("my library", ("gallery-library",)),
        "close-modal": Action(None, ("home", "paused-live", "pause-menu")),
    },
    "exit-dialog": {"close-modal": Action("cancel", ("pause-menu", "home", "paused-live"))},
    "home-exit": {"close-modal": Action(None, ("pause-menu", "home"))},
    "promotion": {"dismiss-promotion": Action("dismiss", ("home",))},
}

_HOME_ALIASES = {
    "enew game": "new game", "'new game": "new game", "led game": "load game",
    "iresume game": "resume game", "resume'game": "resume game",
}
_BLOCKED_LABELS = frozenset({
    "buy now", "purchase now", "confirm purchase", "play save with missing content",
    "get missing packs?", "get missing packs", "this game requires permissions",
    "you don't have access", "you don’t have access", "sign in", "log in", "create an account",
    "reset current household", "leaving so soon?", "share to gallery",
})
_PROMOTION_HEADINGS = ("welcome back", "welcome to the sims 4", "new content available", "weekly rewards")
_PROMOTION_CLOSERS = ("not now", "no thanks", "maybe later")
_OBSERVATION_AGE_LIMIT = 180


def _measured(observation, row):
    from game_load import measured_target, normalized

    measured = measured_target({**observation, "lines": [row]}, normalized(row["text"]))
    return {key: measured[key] for key in ("x", "y")}


def _load_rows(observation, lines, title):
    """Locate displayed names and independent Play controls inside the Load dialog."""
    result = []
    heading = _measured(observation, title)
    width, height = observation["width"], observation["height"]
    for play in lines.get("play", []):
        point = _measured(observation, play)
        if not (heading["y"] < point["y"] <= heading["y"] + height * .6
                and heading["x"] < point["x"] <= heading["x"] + width * .25):
            continue
        candidates = []
        for text, matches in lines.items():
            if text in ("load game", "delete", "play", "cancel"):
                continue
            for row in matches:
                position = _measured(observation, row)
                if (0 < point["x"] - position["x"] < width * .30
                        and abs(position["y"] - point["y"]) <= max(12, height // 90)):
                    candidates.append((row["text"], position))
        if len(candidates) == 1:
            name, position = candidates[0]
            result.append({"display_name": name, "name_point": position, "play_point": point})
    return sorted(result, key=lambda item: item["play_point"]["y"])


def _screen(observation: dict) -> dict:
    """Recognize complete, distinct surfaces from original game viewport boxes."""
    from game_load import missing_content, normalized

    width, height = observation.get("width"), observation.get("height")
    rows = observation.get("lines")
    if (
        observation.get("ok") is not True
        or type(width) is not int or type(height) is not int
        or not 200 <= width <= 8192 or not 200 <= height <= 8192
        or not isinstance(rows, list) or len(rows) > 256
        or any(not isinstance(row, dict) or not isinstance(row.get("text"), str)
               or len(row["text"]) > 256 for row in rows)
        or (isinstance(observation.get("contrast_fallback"), dict)
            and observation["contrast_fallback"].get("accepted") is not True)
    ):
        raise ValueError("Menu recognition requires bounded original native viewport evidence.")

    lines = {}
    for row in rows:
        title = normalized(row["text"])
        if title:
            lines.setdefault(_HOME_ALIASES.get(title, title), []).append(row)

    def one(*labels):
        return all(len(lines.get(label, [])) == 1 for label in labels)

    result = {"surface": "unknown", "width": width, "height": height, "actions": {},
              "save_rows": [], "blocked_labels": []}
    labels = set(lines)
    blocked = sorted(labels & _BLOCKED_LABELS)
    if blocked or missing_content(observation):
        return {**result, "surface": "blocked", "blocked_labels": blocked}
    if one("save game?", "cancel", "exit game") and (
        "are you sure you want to exit the game?" in labels or "would you like to save your game?" in labels
    ):
        surface, anchors = "exit-dialog", ("save game?", "cancel", "exit game")
    elif one("game options") and len(labels & {"graphics", "audio", "gameplay", "other", "accessibility"}) >= 3:
        surface, anchors = "options", ("game options", "graphics", "audio", "gameplay", "other", "accessibility")
    elif one("menu", "game options", "exit game") and labels & {"exit to main menu", "technical support", "save"}:
        surface, anchors = "pause-menu", ("menu", "game options", "exit game")
    elif one("load game") and not one("new game", "gallery") and "play" in labels:
        saves = _load_rows(observation, lines, lines["load game"][0])
        if len(saves) < 1:
            return result
        result["save_rows"] = saves
        surface, anchors = "load-list", ("load game",)
    elif one("my library") and ("gallery" in labels or "community" in labels) and not one("new game"):
        # Selected scope needs content-specific evidence in addition to the
        # tabs that remain visible on both surfaces.
        surface = "gallery"
        if labels & {"view content by", "custom content only", "your saved households"}:
            surface = "gallery-library"
        elif labels & {"popular now", "most popular", "maxis curated", "ea account id"}:
            surface = "gallery-community"
        anchors = ("gallery", "my library", "community", "popular now", "view content by")
    else:
        headings = [name for name in _PROMOTION_HEADINGS if one(name)]
        closers = [name for name in _PROMOTION_CLOSERS if one(name)]
        if len(headings) == len(closers) == 1:
            heading = _measured(observation, lines[headings[0]][0])
            closer = _measured(observation, lines[closers[0]][0])
            if (.23 * width < heading["x"] < .77 * width
                    and .12 * height < heading["y"] < .65 * height
                    and heading["y"] < closer["y"] < .9 * height
                    and abs(heading["x"] - closer["x"]) < .32 * width):
                lines["dismiss"] = lines[closers[0]]
                surface, anchors = "promotion", (headings[0], closers[0])
            else:
                return result
        elif one("load game", "new game", "gallery") and (
            one("home") or one("marketplace")
        ) and not labels & {"cancel", "autosave", "play", "save game?"}:
            surface, anchors = "home", ("home", "marketplace", "load game", "new game", "gallery")
        elif one("paused") and not labels & {"cancel", "save game?", "exit game", "create a sim", "add a sim"}:
            surface, anchors = "paused-live", ("paused",)
        else:
            return result

    # Coordinates are measured from actual native pixels. A keyboard action
    # has no pointer target and is enabled only on the full recognized surface.
    for name, action in ACTIONS[surface].items():
        if action.label is None:
            result["actions"][name] = {"key": "ESC"}
        elif one(action.label):
            result["actions"][name] = _measured(observation, lines[action.label][0])
        elif name == "browse-community" and not lines.get("community") and one("gallery"):
            result["actions"][name] = _measured(observation, lines["gallery"][0])
    result["surface"] = surface
    result["anchors"] = {name: _measured(observation, lines[name][0]) for name in anchors if one(name)}
    if surface == "home":
        controls = [result["anchors"][name] for name in ("load game", "new game", "gallery")]
        horizontal = [point["x"] for point in controls]
        if (max(horizontal) - min(horizontal) > .14 * width or max(horizontal) > .56 * width
                or not controls[0]["y"] < controls[1]["y"] < controls[2]["y"]):
            return {"surface": "unknown", "width": width, "height": height, "actions": {},
                    "save_rows": [], "blocked_labels": []}
    return result


def _pack_banner(observation: dict) -> bool:
    """Allow only a close-X on the full-screen in-game pack ad layout."""
    from game_load import missing_content
    width, height = observation["width"], observation["height"]
    at = {}
    for row in observation["lines"]:
        at.setdefault(" ".join(row["text"].casefold().split()), []).append(row)
    if (set(at) & _BLOCKED_LABELS != {"buy now"} or missing_content(observation)
            or len(at["buy now"]) != 1 or len(at) < 5 or
            any(word in line for line in at for word in ("payment", "checkout", "confirm", "sign in",
                "purchase", "cart", "billing", "account", "cancel", "privacy", "terms", "save game", "exit game"))):
        return False
    kinds = [s for s in ("expansion pack", "game pack", "stuff pack", "kit") if len(at.get(s,[])) == 1]
    if len(kinds) != 1:
        return False
    pack = _measured(observation, at[kinds[0]][0])
    buy = _measured(observation, at["buy now"][0])
    return (0.04*width < pack["x"] < .31*width and .16*height < pack["y"] < .46*height
            and .04*width < buy["x"] < .30*width and .76*height < buy["y"] < .98*height
            and any(len(line)>3 and len(rows)==1 and
                    .03*width < (point:=_measured(observation,rows[0]))["x"] < .47*width
                    and .025*height < point["y"] < .16*height for line,rows in at.items()))


def _marketplace_feature(observation: dict) -> bool:
    """Match the weekly campaign layout, never a store or confirmation screen."""
    import re
    from game_load import missing_content
    width, height = observation["width"], observation["height"]
    rows = {}
    for line in observation["lines"]:
        label = " ".join(line["text"].casefold().replace("’", "'").split())
        if label in rows or label in _BLOCKED_LABELS or any(term in label for term in (
                "payment", "checkout", "confirm", "sign in", "purchase", "cart", "billing",
                "account", "cancel", "privacy", "terms", "save game", "exit game", "buy now",
                "currency", "redeem", "install", "download", "delete", "replace", "continue")):
            return False
        rows[label] = line
    if missing_content(observation):
        return False
    # Both are full-screen campaign cards with a white corner tab. No call
    # to action on either card is a valid click target.
    candidates = []
    if "it's snuggle season" in rows and "visit marketplace" in rows and any(
            "your sims stay toasty" in key for key in rows):
        candidates.append(("it's snuggle season","visit marketplace","this week we're featuring packs"))
    if {"holiday sale", "celebrate with savings", "save now", "select packs and expand your game."} <= rows.keys():
        banner = _measured(observation, rows["celebrate with savings"])
        if (.05*width < banner["x"] < .32*width and .23*height < banner["y"] < .39*height
                and any(re.fullmatch(r"time with your sims\. save up to [1-9][0-9]?% on", line) for line in rows)):
            candidates.append(("holiday sale","save now","'tis the season to settle in"))
    if len(candidates) != 1:
        return False
    heading, cta, prefix = candidates[0]
    body = [key for key in rows if key.startswith(prefix)]
    if len(body) != 1:
        return False
    for label, lo, hi in ((heading, .33, .50), (body[0], .51, .72), (cta, .80, .97)):
        point = _measured(observation, rows[label])
        if not (.035 * width < point["x"] < .40 * width and lo * height < point["y"] < hi * height):
            return False
    return True


def _promo_close(path: Path, observation: dict) -> dict | None:
    """Recognize only a promotional page with the game's isolated corner X."""
    from PIL import Image
    lines = {" ".join(r["text"].casefold().split()) for r in observation["lines"]}
    if (not lines.intersection({"creator challenge","free drops from makers!","claim free gifts","limited time event","new content available",
                                "weekly rewards","featured creations","holiday challenge"})
            or not lines.intersection({"start decorating","get your gifts","learn more","see more","view event","view details"})
            or lines.intersection(_BLOCKED_LABELS | {"cancel","save game?","exit game"})) and not (
                _pack_banner(observation) or _marketplace_feature(observation)):
        return None
    with Image.open(path) as image:
        width,height=image.size
        if (width,height)!=(observation["width"],observation["height"]):
            return None
        # Width of the white tab and its black glyph are measured afresh.
        px=image.load()
        edge=0
        for x in range(width-2,max(0,width-120),-1):
            if min(px[x,2][:3])<210:
                break
            edge+=1
        if not 22<=edge<=100:
            return None
        region=(width-int(.75*edge),int(.18*edge),width-int(.12*edge),int(.84*edge))
        dark=[(x,y) for x in range(region[0],region[2]) for y in range(region[1],region[3])
              if max(px[x,y][:3])<90]
        if not dark:
            return None
        left,top=min(x for x,y in dark),min(y for x,y in dark)
        right,bottom=max(x for x,y in dark),max(y for x,y in dark)
        w,h=right-left+1,bottom-top+1
        if not .23*edge<=min(w,h)<=max(w,h)<=.56*edge or not .6<w/h<1.4:
            return None
        points=[((x-left+.5)/w,(y-top+.5)/h) for x,y in dark]
        if (not .19<len(points)/(w*h)<.76
                or not all(any(abs(x-a)<.20 and abs(y-b)<.20 for x,y in points)
                           for a,b in ((.10,.10),(.90,.10),(.5,.5),(.1,.9),(.9,.9)))
                or sum(min(abs(x-y),abs(x+y-1))<.24 for x,y in points)<.8*len(points)):
            return None
        return {"x":round((left+right)/2),"y":round((top+bottom)/2)}


def _menu_frame(path: Path, receipt: dict) -> dict:
    from windows_ocr import recognize

    digest = _digest(path)
    renderer = receipt.get("renderer_preparation")
    boot = renderer.get("bootstrap") if isinstance(renderer, dict) else None
    if (
        receipt.get("schema") != 1 or receipt.get("operation") != "capture-game"
        or receipt.get("ok") is not True or receipt.get("capture_completed_verified") is not True
        or receipt.get("sha256") != digest or not isinstance(boot, dict)
        or boot.get("background") is not True or renderer.get("plain_backbuffer_only") is not True
        or path.suffix.casefold() != ".bmp" or path.stat().st_size > 256 * 1024 * 1024
    ):
        raise ValueError("Menu evidence must be one verified Apex background backbuffer and its receipt.")
    observation = recognize(path)
    if (receipt.get("width"), receipt.get("height")) != (observation.get("width"), observation.get("height")):
        raise ValueError("OCR and native backbuffer viewport dimensions differ.")
    if _digest(path) != digest:
        raise ValueError("The native menu pixels changed during recognition.")
    frame = _screen(observation)
    if frame["surface"] == "unknown" or (
            frame["surface"] == "blocked" and frame["blocked_labels"] == ["buy now"]):
        close = _promo_close(path, observation)
        if close:
            labels = sorted(" ".join(line["text"].split()).lower() for line in observation["lines"]
                            if "close" not in line["text"].lower())
            frame.update(surface="promotion", actions={"dismiss-promotion": close},
                         anchors={"close": close, "campaign": _revision(labels)})
    if frame["surface"] == "unknown":
        from game_lifecycle import home_exit_confirmation
        try:
            target = home_exit_confirmation(observation, path)
        except ValueError:
            pass
        else:
            frame.update(surface="home-exit", actions={"close-modal": {"key": "ESC"},
                "confirm-home-exit": {"x": target["x"], "y": target["y"]}},
                anchors={"exit": {"x": target["x"], "y": target["y"]}})
    return {**frame, "image_sha256": digest}


def _capture(session: _Session, output: Path) -> dict:
    from game_capture import capture

    def verify(state):
        return session.cli.verified_identity(state, transport=session.transport)

    receipt = capture(session.state, output, session.owned, identity=session.identity,
                      identity_provider=verify, background=True)
    if receipt.get("test_token") != session.token:
        raise ValueError("Menu backbuffer belongs to a different disposable session.")
    return _menu_frame(output, receipt)


def _engine_cas(session: _Session) -> dict | None:
    current_bridge = session.transport("/api/bridge", timeout=5)
    if current_bridge.get("core_tick_ready") is not True and current_bridge.get("alarm_ready") is not True:
        return None
    diagnostics = session.owned(session.state, "cas_ui_diagnostics", seconds=3)
    transport = diagnostics.get("socket_transport")
    peers = diagnostics.get("native_peers")
    if (
        diagnostics.get("ok") is not True or not isinstance(transport, dict)
        or transport.get("native_connection_verified") is not True or not isinstance(peers, list)
    ):
        return None
    current = [peer for peer in peers if isinstance(peer, dict)
               and type(peer.get("age_seconds")) in (int, float) and 0 <= peer["age_seconds"] <= 3]
    if len(current) == 1:
        sim_id = current[0].get("sim_id")
        if isinstance(sim_id, str) and sim_id.isascii() and sim_id.isdecimal() and 0 < int(sim_id) < 2**64:
            return {"surface": "cas", "sim_id": sim_id, "native_peer_verified": True}
    return None


def _require_idle_cas(session: _Session, *, allow_cold_home: bool) -> None:
    from game_lifecycle import shutdown_cas_state

    current = session.transport("/api/bridge", timeout=5)
    queue = current.get("queue")
    if (
        allow_cold_home and current.get("native_cli_available") is True
        and current.get("alarm_ready") is False and current.get("core_tick_ready") is False
        and type(current.get("core_ticks")) is int and current["core_ticks"] == 0
        and isinstance(queue, dict) and queue.get("closed") is False
        and all(type(queue.get(name)) is int and queue[name] == 0 for name in ("pending", "retained"))
    ):
        return
    diagnostic = session.owned(session.state, "cas_ui_diagnostics", seconds=3)
    if not shutdown_cas_state(diagnostic)["safe"]:
        raise ValueError("The game has active or unresolved native CAS work.")


def _root(ctx, create=False):
    if ctx.scratch is None:
        raise ValueError("Configure private harness scratch before handling native menu evidence.")
    scratch = _ordinary(Path(ctx.scratch), directory=True)
    for value in (ctx.profile, ctx.original, ctx.game):
        if value is not None:
            protected = Path(value).resolve()
            if scratch == protected or protected in scratch.parents:
                raise ValueError("Native menu evidence must be outside the game installation and profiles.")
    path = scratch / "menus"
    if create:
        path.mkdir(exist_ok=True)
    return _ordinary(path, directory=True)


def _write(path: Path, data: dict, exclusive=False) -> None:
    if exclusive:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(_json(data))
            stream.flush()
            os.fsync(stream.fileno())
        return
    from source_manifest import write_json
    write_json(path, data)


def _observation_signature(frame: dict) -> str:
    return _revision(frame["surface"], frame["width"], frame["height"], frame["anchors"],
                     frame["actions"], frame["save_rows"])


def _inspect(ctx, image: str, report: str) -> dict:
    if image:
        from .workflows import _archive
        path = _archive(ctx, Path(image))
        receipt = _read_json(_archive(ctx, Path(report) if report else path.with_suffix(".json")))
        return {"ok": True, **_menu_frame(path, receipt), "archived": True, "revision": None}
    if report:
        raise ValueError("An archived receipt requires its matching background BMP.")
    session = _Session(ctx)
    root = _root(ctx, create=True)
    identity = uuid4().hex
    frame = _capture(session, root / f"observe-{identity}.bmp")
    revision = None
    if frame["actions"]:
        revision = _revision(identity, session.generation, frame["image_sha256"])
        _write(root / f"observe-{revision}.json", {
            "generation": session.generation, "signature": _observation_signature(frame),
            "created_at_epoch": time(), "frame": frame,
        }, exclusive=True)
    return {"ok": True, **frame, "archived": False, "revision": revision}


def _native_input(receipt: dict, expected: dict, pid: int) -> bool:
    metrics = receipt.get("window_metrics")
    return (
        receipt.get("ok") is True and receipt.get("native_code") == 0
        and receipt.get("input_state") == 4 and receipt.get("input_version") == 2
        and receipt.get("window_messages_accepted") is True and receipt.get("foreground_required") is False
        and receipt.get("os_cursor_moved") is False and receipt.get("input_submitted") is True
        and isinstance(metrics, dict) and metrics.get("available") is True and metrics.get("overlay_pid") == pid
        and (metrics.get("width"), metrics.get("height")) == (expected["width"], expected["height"])
    )


def _navigate(ctx, action: str, expected_revision: str, *, home_exit_pid: int | None = None) -> dict:
    from reusable_profile import mutation_lock

    root = _root(ctx)
    try:
        with mutation_lock(root / "menu-navigation"):
            return _navigate_once(ctx, root, action, expected_revision, home_exit_pid=home_exit_pid)
    except FileExistsError as error:
        raise ValueError("Another native menu navigation already owns the input slot.") from error


def _navigate_once(ctx, root: Path, action: str, expected_revision: str, *, home_exit_pid: int | None = None) -> dict:
    revision = _pattern(expected_revision, r"[a-f0-9]{64}", "live menu observation revision")
    saved = _read_json(root / f"observe-{revision}.json")
    age = time() - saved["created_at_epoch"]
    if not 0 <= age <= _OBSERVATION_AGE_LIMIT:
        raise ValueError("The menu observation expired. Inspect the current game menu again.")
    session = _Session(ctx)
    _expect(saved["generation"], session.generation)
    from .workflows import _root as workflows_root, _unresolved
    if (Path(ctx.scratch) / "workflows").is_dir():
        _unresolved(workflows_root(ctx), session.generation)
    _unresolved(root, session.generation)
    planned = saved["frame"]
    allowed = ACTIONS.get(planned["surface"], {})
    if home_exit_pid is not None:
        if (action != "confirm-home-exit" or planned["surface"] != "home-exit"
                or session.identity["pid"] != home_exit_pid or session.identity.get("alarm_ready") is not False):
            raise ValueError("Home exit requires the exact launched game without a loaded household.")
        allowed = {"confirm-home-exit": Action(None, ("closed",))}
    if action not in allowed or action not in planned["actions"]:
        raise ValueError("The selected action was not observed on the current native menu.")

    proof_path = root / f"input-{revision}.json"
    proof = {"ok": False, "outcome": "preflight", "action": action, "revision": revision,
             "input_submitted": False, "ui_transition_verified": False}
    try:
        _write(proof_path, proof, exclusive=True)
    except FileExistsError as error:
        raise ValueError("This observation already has an input receipt. Read that receipt before issuing other input.") from error

    plan = allowed[action]
    try:
        current = _capture(session, root / f"input-{revision}-before.bmp")
        if current["surface"] != planned["surface"] or _observation_signature(current) != saved["signature"]:
            raise ValueError("The recognized surface or measured control positions changed. Inspect the menu again.")
        if current["surface"] == "paused-live" or action == "new-game":
            _require_idle_cas(session, allow_cold_home=current["surface"] == "home")
        point = current["actions"][action]
        input_value = {
            "width": current["width"], "height": current["height"],
            **({"command": 5, "x": 27, "y": 0} if "key" in point else {"command": 4, **point}),
        }
        proof.update(outcome="dispatch-intent", input_submitted=None, before=current, input=input_value)
        _write(proof_path, proof)

        def submitted(_action, native_id):
            proof["native_request_id"] = native_id
            _write(proof_path, proof)

        result = session.owned(session.state, "test_input", seconds=5,
                               value=_json({"test_token": session.token, "value": input_value}),
                               submission_observer=submitted)
        proof["native_input"] = session.public(result)
        if not _native_input(result, input_value, session.identity["pid"]):
            proof.update(outcome="native-input-unresolved", input_submitted=result.get("input_submitted"))
            _write(proof_path, proof)
            return proof
        proof.update(outcome="destination-pending", input_submitted=True)
        _write(proof_path, proof)
        deadline = monotonic() + 30
        if home_exit_pid is not None:
            from windows_process_snapshot import process_entries
            while monotonic() < deadline:
                if not any(entry[0] == home_exit_pid for entry in process_entries()):
                    proof.update(ok=True, outcome="verified-normal-exit", ui_transition_verified=True,
                                 game_exit_verified=True, after={"surface": "closed"})
                    break
                sleep(.2)
            else:
                proof.update(outcome="exit-unresolved", message="Normal exit not yet observed. Do not resubmit.")
            _write(proof_path, proof)
            return proof
        checks = range(30) if action == "new-game" else range(3)
        for attempt in checks:
            if monotonic() >= deadline:
                break
            sleep(1)
            observed = (_engine_cas(session) if action == "new-game" else
                        _capture(session, root / f"input-{revision}-after-{attempt}.bmp"))
            if observed is None:
                continue
            proof["after"] = observed
            next_promotion = (action=="dismiss-promotion" and observed["surface"]=="promotion"
                and current["anchors"].get("campaign") and observed["anchors"].get("campaign")
                and current["anchors"]["campaign"]!=observed["anchors"]["campaign"])
            if observed["surface"] in plan.destinations or next_promotion:
                proof.update(ok=True, outcome="verified-menu-transition", ui_transition_verified=True)
                break
            if observed["surface"] == "blocked":
                proof["outcome"] = "blocked-destination"
                break
        if proof["outcome"] == "destination-pending":
            proof["outcome"] = "destination-unverified"
    except (OSError, ValueError, RuntimeError, TimeoutError, KeyError) as error:
        proof.update(outcome="stopped-before-input" if proof["input_submitted"] is False else "unresolved",
                     message=str(error))
    _write(proof_path, proof)
    return proof


def register(api, ctx):
    @api.operation("game_home_exit", scope="exit")
    def home_exit(pid: int, expected_revision: str) -> dict:
        """Confirm a recognized main-menu Exit Game dialog and wait for that process to close."""
        return _navigate(ctx, "confirm-home-exit", expected_revision, home_exit_pid=pid)

    @api.operation("menu_inspect", scope="preview")
    def menu_inspect(image: str = "", report: str = "") -> dict:
        """Observe the current marked game menu or inspect an archived background capture."""
        return _inspect(ctx, image, report)

    @api.operation("menu_action", scope="live")
    def menu_action(action: str, expected_revision: str) -> dict:
        """Submit one observed menu action and verify the destination independently."""
        return _navigate(ctx, action, expected_revision)

    @api.operation("menu_receipt")
    def menu_receipt(revision: str) -> dict:
        """Read the retained outcome and native UUID of a previous menu action."""
        revision = _pattern(revision, r"[a-f0-9]{64}", "used menu observation revision")
        return _read_json(_root(ctx) / f"input-{revision}.json")
