"""Observed game-only UI recipes over the existing owned background-input API."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from time import monotonic, sleep, time
from typing import Literal
from uuid import uuid4

from . import menus
from .export import _digest, _json as _read_json, _ordinary
from .live import _Session, _expect, _id, _json, _pattern, _revision, _text


@dataclass(frozen=True)
class Recipe:
    label: str | None
    sources: tuple[str, ...]
    destinations: tuple[str, ...]
    key: int | None = None
    effect: str = "navigation"


_OPTIONS = ("options", "options-graphics", "options-audio", "options-gameplay", "options-camera", "options-packs", "options-accessibility", "options-other")
_BUILD = ("build-buy", "build-buy-room", "build-buy-function", "build-buy-filter")
_LIBRARY = ("gallery-library", "gallery-library-households", "gallery-library-lots", "gallery-library-rooms")
_HOUSEHOLDS = ("households", "households-my", "households-other")
_MAPS = ("world-map", "lot-map", "travel-participants")

RECIPES = {
    "build-rooms": Recipe("objects by room", _BUILD, ("build-buy-room",)),
    "build-functions": Recipe("objects by function", _BUILD, ("build-buy-function",)),
    "build-filters": Recipe("filter items", _BUILD, ("build-buy-filter",)),
    "households-my": Recipe("my households", _HOUSEHOLDS, ("households-my",)),
    "households-other": Recipe("other households", _HOUSEHOLDS, ("households-other",)),
    "options-graphics": Recipe("graphics", _OPTIONS, ("options-graphics",)),
    "options-audio": Recipe("audio", _OPTIONS, ("options-audio",)),
    "options-gameplay": Recipe("gameplay", _OPTIONS, ("options-gameplay",)),
    "options-camera": Recipe("game camera", _OPTIONS, ("options-camera",)),
    "options-packs": Recipe("pack settings", _OPTIONS, ("options-packs",)),
    "options-accessibility": Recipe("accessibility", _OPTIONS, ("options-accessibility",)),
    "options-other": Recipe("other", _OPTIONS, ("options-other",)),
    "library-local": Recipe("my library", ("gallery", "gallery-community"), _LIBRARY),
    "library-households": Recipe("households", _LIBRARY, ("gallery-library-households",)),
    "library-lots": Recipe("lots", _LIBRARY, ("gallery-library-lots",)),
    "library-rooms": Recipe("rooms", _LIBRARY, ("gallery-library-rooms",)),
    "clubs-browse": Recipe("join a club", ("clubs",), ("club-browser",)),
    "map-back": Recipe("back", _MAPS, ("world-map", "paused-live")),
    "travel-cancel": Recipe("cancel", ("lot-map", "travel-participants"), ("world-map", "paused-live")),
    "travel-confirm": Recipe("travel", ("lot-map",), ("paused-live",), effect="travel"),
    "dialog-cancel": Recipe("cancel", ("manage-worlds-dialog", "confirmation-dialog"), ("paused-live", "pause-menu", "world-map")),
    "camera-left": Recipe(None, ("paused-live",), ("paused-live",), key=37, effect="camera"),
    "camera-up": Recipe(None, ("paused-live",), ("paused-live",), key=38, effect="camera"),
    "camera-right": Recipe(None, ("paused-live",), ("paused-live",), key=39, effect="camera"),
    "camera-down": Recipe(None, ("paused-live",), ("paused-live",), key=40, effect="camera"),
}

UiAction = Literal[
    "build-rooms", "build-functions", "build-filters", "households-my", "households-other",
    "options-graphics", "options-audio", "options-gameplay", "options-camera", "options-packs",
    "options-accessibility", "options-other", "library-local", "library-households", "library-lots",
    "library-rooms", "clubs-browse", "map-back", "travel-cancel", "travel-confirm", "dialog-cancel",
    "camera-left", "camera-up", "camera-right", "camera-down",
]

_UNSAFE = re.compile(r"^(?:buy now|purchase(?: now)?|confirm purchase|sign in|log in|create an account|share to gallery|upload|send message|delete household|evict household|save and exit|play save with missing content|keep changes|revert changes|do you want to keep these settings\?)(?:\b|$)")
_MAX_AGE = 120


def _recognize(observation: dict) -> dict:
    """Recognize concrete panels only from corroborated native OCR and measured boxes."""
    from game_load import normalized

    base = menus._screen(observation)  # shared bounds, fallback and blocked-modal policy
    index = {}
    for row in observation["lines"]:
        label = normalized(row["text"])
        if label:
            index.setdefault(label, []).append((row, menus._measured(observation, row)))
    labels = set(index)
    result = {"surface": "unknown", "width": observation["width"], "height": observation["height"],
              "actions": {}, "anchors": {}, "visible_text": [row["text"] for row in observation["lines"]],
              "blocked_labels": [], "catalog": None}
    blocked = sorted(label for label in labels if _UNSAFE.search(label))
    if base["surface"] == "blocked" or blocked:
        return {**result, "surface": "blocked", "blocked_labels": sorted(set(blocked + base["blocked_labels"]))}

    def one(*values):
        return all(len(index.get(value, ())) == 1 for value in values)

    def count(values):
        return sum(one(value) for value in values)

    surface = base["surface"]
    anchors = []
    candidates = []
    if one("game options") and count(("graphics", "audio", "gameplay", "other", "accessibility")) >= 3:
        anchors = ["game options", "graphics", "audio", "gameplay", "other", "accessibility"]
        detail = {
            "options-graphics": ("display type", "resolution", "graphics quality"),
            "options-audio": ("master volume", "music", "sound effects"),
            "options-gameplay": ("autonomy", "auto age (played sims)", "sim lifespan"),
            "options-camera": ("the sims 3 camera", "edge scrolling", "invert vertical camera"),
            "options-packs": ("weather", "rain", "snow"),
            "options-accessibility": ("cursor scale", "text size", "color filters"),
            "options-other": ("custom content and mods", "script mods allowed", "enable custom content and mods"),
        }
        selected = [name for name, markers in detail.items() if count(markers) >= 2]
        candidates.append(selected[0] if len(selected) == 1 else "options" if not selected else "unknown")
        if selected:
            anchors += [value for name in selected for value in detail[name]]
    if one("manage households", "my households", "other households"):
        anchors += ["manage households", "my households", "other households", "played households", "unplayed households"]
        candidates.append("households-my" if one("played households") and not one("unplayed households") else
                          "households-other" if one("unplayed households") and not one("played households") else "households")
    build_navigation = count(("objects by room", "objects by function", "build mode")) >= 2
    if build_navigation and count(("search", "filter items", "search catalog")) >= 1:
        anchors += ["objects by room", "objects by function", "build mode", "search", "search catalog", "filter items"]
        specific = []
        if one("objects by room") and count(("kitchen", "bathroom", "bedroom", "living room")) >= 2:
            specific.append("build-buy-room")
        if one("objects by function") and count(("comfort", "surfaces", "plumbing", "activities and skills")) >= 2:
            specific.append("build-buy-function")
        if count(("show items tagged with", "content", "styles", "colors", "packs")) >= 3:
            specific.append("build-buy-filter")
        candidates.append(specific[0] if len(specific) == 1 else "build-buy" if not specific else "unknown")
        result["catalog"] = {"visible_only": True, "search_prompt_observed": one("search") or one("search catalog"),
                             "native_query_entry_supported": False,
                             "visible_labels": [row["text"] for row in observation["lines"]]}
    if one("select a world") and count(("residential worlds", "destination worlds")) >= 1:
        candidates.append("world-map")
        anchors += ["select a world", "residential worlds", "destination worlds", "back"]
    if one("travel", "cancel") and count(("select a destination", "select a lot")) == 1:
        candidates.append("lot-map")
        anchors += ["travel", "cancel", "select a destination", "select a lot", "back"]
    if one("travel", "select sims to travel with", "cancel"):
        candidates.append("travel-participants")
        anchors += ["travel", "select sims to travel with", "cancel"]
    if one("manage worlds", "save and manage worlds", "cancel"):
        candidates.append("manage-worlds-dialog")
        anchors += ["manage worlds", "save and manage worlds", "cancel"]
    if one("are you sure?", "cancel", "ok"):
        candidates.append("confirmation-dialog")
        anchors += ["are you sure?", "cancel", "ok"]
    if one("clubs") and one("join a club", "create a club"):
        candidates.append("clubs")
        anchors += ["clubs", "join a club", "create a club"]
    if one("join a club") and count(("club requirements", "requirements", "open invitation")) >= 2:
        candidates.append("club-browser")
        anchors += ["join a club", "club requirements", "requirements", "open invitation"]
    if one("preferences", "likes and dislikes") and count(("activities", "music genres", "colors", "conversation topics")) >= 2:
        candidates.append("preferences")
        anchors += ["preferences", "likes and dislikes", "activities", "music genres", "colors", "conversation topics"]

    if len(candidates) > 1 or candidates == ["unknown"]:
        return {**result, "ambiguous_surfaces": candidates}
    if candidates and base["surface"] in ("exit-dialog", "promotion", "load-list", "home"):
        return {**result, "ambiguous_surfaces": [base["surface"], *candidates]}
    if (labels & {"ok", "confirm", "yes", "no"}) and not candidates == ["confirmation-dialog"]:
        return {**result, "unrecognized_dialog": True}
    if candidates:
        surface = candidates[0]
    elif surface == "gallery-library":
        detail = []
        if count(("household size", "number of sims")) >= 1:
            detail.append("gallery-library-households")
        if one("lot size", "lot type"):
            detail.append("gallery-library-lots")
        if one("room type"):
            detail.append("gallery-library-rooms")
        if len(detail) > 1:
            return {**result, "ambiguous_surfaces": detail}
        surface = detail[0] if detail else surface
        anchors += ["my library", "view content by", "household size", "number of sims", "lot size", "lot type", "room type"]
    else:
        anchors += list(base.get("anchors", {}))

    result["surface"] = surface
    result["anchors"] = {label: index[label][0][1] for label in anchors if one(label)}
    for name, recipe in RECIPES.items():
        if surface not in recipe.sources or (recipe.destinations == (surface,) and recipe.effect == "navigation"):
            continue
        if recipe.key is not None:
            result["actions"][name] = {"key": recipe.key}
        elif one(recipe.label):
            result["actions"][name] = index[recipe.label][0][1]
    return result


def _frame(path: Path, receipt: dict) -> dict:
    from windows_ocr import recognize

    digest = _digest(path)
    renderer = receipt.get("renderer_preparation")
    bootstrap = renderer.get("bootstrap") if isinstance(renderer, dict) else None
    if (receipt.get("schema") != 1 or receipt.get("operation") != "capture-game"
            or receipt.get("ok") is not True or receipt.get("capture_completed_verified") is not True
            or receipt.get("sha256") != digest or not isinstance(bootstrap, dict)
            or bootstrap.get("background") is not True or renderer.get("plain_backbuffer_only") is not True
            or path.suffix.lower() != ".bmp" or not 0 < path.stat().st_size <= 256 * 1024 * 1024):
        raise ValueError("Workflow OCR requires a verified native background BMP and its exact capture receipt")
    observation = recognize(path)
    if (receipt.get("width"), receipt.get("height")) != (observation.get("width"), observation.get("height")):
        raise ValueError("OCR dimensions differ from the authenticated game viewport")
    if _digest(path) != digest:
        raise ValueError("Workflow pixels changed during OCR")
    return {**_recognize(observation), "image_sha256": digest}


def _capture(session: _Session, path: Path) -> dict:
    from game_capture import capture

    def verify(state):
        return session.cli.verified_identity(state, transport=session.transport)

    receipt = capture(session.state, path, session.owned, identity=session.identity,
                      identity_provider=verify, background=True)
    if receipt.get("test_token") != session.token:
        raise ValueError("Workflow frame belongs to a different disposable session")
    return _frame(path, receipt)


def _root(ctx, create=False) -> Path:
    if ctx.scratch is None:
        raise ValueError("Configure private scratch for observed game workflows")
    scratch = _ordinary(Path(ctx.scratch), directory=True)
    for name in ("profile", "original", "game"):
        protected = getattr(ctx, name, None)
        if protected is not None and (scratch == Path(protected).resolve() or Path(protected).resolve() in scratch.parents):
            raise ValueError("Workflow evidence must be outside game and profile roots")
    root = scratch / "workflows"
    if create:
        root.mkdir(exist_ok=True)
    return _ordinary(root, directory=True)


def _signature(frame: dict) -> str:
    return _revision(frame["surface"], frame["width"], frame["height"], frame["anchors"],
                     frame["actions"], frame["visible_text"], frame["blocked_labels"])


def _archive(ctx, path: Path) -> Path:
    path = _ordinary(path)
    if ctx is not None:
        roots = [Path(value).resolve() for value in (getattr(ctx, "apex", None), getattr(ctx, "workspace", None), getattr(ctx, "scratch", None)) if value is not None]
        if not any(path == root or root in path.parents for root in roots):
            raise ValueError("Archived workflow evidence must remain inside the project or QA workspace")
        for name in ("game", "profile", "original"):
            protected = getattr(ctx, name, None)
            if protected is not None and (path == Path(protected).resolve() or Path(protected).resolve() in path.parents):
                raise ValueError("Game and profile files are outside archived workflow input scope")
    return path


def _inspect(ctx, image: str = "", report: str = "") -> dict:
    if image:
        path = _archive(ctx, Path(image))
        receipt = _read_json(_archive(ctx, Path(report) if report else path.with_suffix(".json")))
        return {"ok": True, **_frame(path, receipt), "archived": True, "revision": None}
    if report:
        raise ValueError("An archived receipt requires its matching image")
    session = _Session(ctx)
    root = _root(ctx, create=True)
    observation_id = uuid4().hex
    frame = _capture(session, root / ("frame-" + observation_id + ".bmp"))
    revision = None
    if frame["actions"]:
        revision = _revision(observation_id, session.generation, frame["image_sha256"])
        menus._write(root / f"observe-{revision}.json", {
            "generation": session.generation, "created_at_epoch": time(), "signature": _signature(frame), "frame": frame,
        }, exclusive=True)
    return {"ok": True, **frame, "archived": False, "revision": revision}


def _live_context(session: _Session, *, require_paused: bool = True) -> dict:
    value = session.request("test_status", test=True)
    if (value.get("ok") is not True or value.get("zone_running") is not True
            or value.get("in_build_buy") is not False or type(value.get("clock_speed")) is not int
            or not 0 <= value["clock_speed"] <= 3 or (require_paused and value["clock_speed"] != 0)):
        raise ValueError("Camera/travel input requires a settled paused Live zone")
    return {name: _id(value.get(name), name) for name in ("zone_id", "household_id", "save_guid")}


def _unresolved(root: Path, generation: str) -> None:
    for path in root.glob("input-*.json"):
        if re.fullmatch(r"input-[a-f0-9]{64}\.json", path.name) is None:
            continue
        prior = _read_json(path)
        prior_generation = prior.get("generation")
        # Existing menu receipts bind generation in the observation rather than
        # the input receipt. Respect that module's unresolved native UUID too.
        if prior_generation is None and re.fullmatch(r"[a-f0-9]{64}", str(prior.get("revision", ""))):
            observation = root / f"observe-{prior['revision']}.json"
            if observation.is_file():
                prior_generation = _read_json(observation).get("generation")
        if prior_generation == generation and (prior.get("input_submitted") is None or prior.get("outcome") == "native-input-unresolved"):
            raise ValueError("A previous native workflow input is unresolved; retain its receipt and do not replay")


def _act(ctx, action: str, expected_revision: str) -> dict:
    from reusable_profile import mutation_lock

    if action not in RECIPES:
        raise ValueError("Choose one named action returned by ui_observe")
    # Share the existing menu module's native input slot rather than create a
    # competing pointer/key writer for the same owned window.
    menu_root = menus._root(ctx, create=True)
    try:
        with mutation_lock(menu_root / "menu-navigation"):
            return _act_once(ctx, action, expected_revision)
    except FileExistsError as error:
        raise ValueError("Another observed game UI action owns the native input slot") from error


def _act_once(ctx, action: str, expected_revision: str) -> dict:
    root = _root(ctx)
    revision = _pattern(expected_revision, r"[a-f0-9]{64}", "live workflow observation revision")
    saved = _read_json(root / f"observe-{revision}.json")
    age = time() - saved["created_at_epoch"]
    if not 0 <= age <= _MAX_AGE:
        raise ValueError("The workflow observation expired; observe the current game UI again")
    session = _Session(ctx)
    _expect(saved["generation"], session.generation)
    if session.identity.get("native_cli_available") is not True:
        raise ValueError("Owned background native input is unavailable; foreground fallback is prohibited")
    _unresolved(root, session.generation)
    _unresolved(menus._root(ctx), session.generation)
    planned = saved["frame"]
    recipe = RECIPES[action]
    if planned["surface"] not in recipe.sources or action not in planned["actions"]:
        raise ValueError("This named control was not uniquely measured on the observed game panel")
    proof_path = root / f"input-{revision}.json"
    proof = {"ok": False, "generation": session.generation, "revision": revision, "action": action,
             "outcome": "preflight", "input_submitted": False, "ui_transition_verified": False,
             "retry_safe": False}
    try:
        menus._write(proof_path, proof, exclusive=True)
    except FileExistsError as error:
        raise ValueError("This observation already has an input receipt; do not replay") from error
    try:
        current = _capture(session, root / f"input-{revision}-before.bmp")
        if _signature(current) != saved["signature"]:
            raise ValueError("The panel or measured control layout changed; observe again")
        before_context = None
        if recipe.effect in ("camera", "travel"):
            menus._require_idle_cas(session, allow_cold_home=False)
            before_context = _live_context(session)
        point = current["actions"][action]
        command = {"command": 5, "x": recipe.key, "y": 0} if recipe.key else {"command": 4, **point}
        command.update(width=current["width"], height=current["height"])
        proof.update(outcome="dispatch-intent", input_submitted=None, before=current, native_input_value=command,
                     before_context=before_context)
        menus._write(proof_path, proof)

        def submitted(_action, request_id):
            proof["native_request_id"] = request_id
            menus._write(proof_path, proof)

        result = session.owned(session.state, "test_input", seconds=5,
                               value=_json({"test_token": session.token, "value": command}), submission_observer=submitted)
        proof["native_input"] = session.public(result)
        if not menus._native_input(result, command, session.identity["pid"]):
            proof.update(outcome="native-input-unresolved", input_submitted=result.get("input_submitted"))
            menus._write(proof_path, proof)
            return session.public(proof)
        proof.update(outcome="destination-pending", input_submitted=True)
        menus._write(proof_path, proof)
        deadline = monotonic() + (60 if recipe.effect == "travel" else 8)
        for attempt in range(30 if recipe.effect == "travel" else 3):
            if monotonic() >= deadline:
                break
            sleep(1)
            observed = _capture(session, root / f"input-{revision}-after-{attempt}.bmp")
            proof["after"] = observed
            if observed["surface"] == "blocked":
                proof["outcome"] = "blocked-destination"
                break
            if recipe.effect == "camera":
                if observed["surface"] not in recipe.destinations:
                    continue
                context = _live_context(session)
                if context != before_context:
                    raise ValueError("Live save/household/zone changed during camera navigation")
                proof.update(ok=True, outcome="camera-input-completed", camera_motion_verified=False,
                             rendered_pixels_changed=observed["image_sha256"] != current["image_sha256"],
                             after_context=context)
                break
            if recipe.effect == "travel":
                try:
                    context = _live_context(session, require_paused=False)
                except ValueError:
                    continue  # A loading screen is not completed travel.
                proof["after_context"] = context
                if any(context[name] != before_context[name] for name in ("save_guid", "household_id")):
                    raise ValueError("Travel did not retain the exact active save and household")
                if context["zone_id"] == before_context["zone_id"]:
                    continue
                proof["travel_zone_change_verified"] = True
            elif observed["surface"] not in recipe.destinations:
                continue
            proof.update(ok=True, outcome="verified-ui-transition", ui_transition_verified=True)
            break
        if proof["outcome"] == "destination-pending":
            proof["outcome"] = "destination-unverified"
    except (OSError, ValueError, RuntimeError, TimeoutError, KeyError, TypeError) as error:
        proof.update(outcome="stopped-before-input" if proof["input_submitted"] is False else "unresolved", message=str(error))
    menus._write(proof_path, proof)
    return session.public(proof)


def register(api, ctx):
    """Register the shared CLI/API/SDK/MCP game UI workflow contract."""

    @api.operation("ui_workflows")
    def ui_workflows() -> dict:
        """List implemented measured-label recipes and their independently checked destinations."""
        return {"recipes": {name: {"label": recipe.label, "sources": list(recipe.sources),
                                   "destinations": list(recipe.destinations), "effect": recipe.effect}
                            for name, recipe in RECIPES.items()},
                "actual_game_qualification": False,
                "gaps": ["native text/search entry", "object placement", "household transfer", "club/preference mutations", "camera motion telemetry"]}

    @api.operation("ui_observe", scope="live")
    def ui_observe(image: str = "", report: str = "") -> dict:
        """Recognize native game panels and measured controls, or read an archived frame without game access."""
        return _inspect(ctx, image, report)

    @api.operation("ui_catalog_visible", scope="live")
    def ui_catalog_visible(query: str = "", image: str = "", report: str = "") -> dict:
        """Read/filter currently visible Build/Buy text; this does not type a native catalog search."""
        if query:
            _text(query, 128, "visible catalog text filter")
        observed = _inspect(ctx, image, report)
        if observed["surface"] not in _BUILD:
            raise ValueError("The captured panel is not a corroborated Build/Buy catalog")
        result = observed["catalog"]
        return {"ok": True, "surface": observed["surface"], "revision": observed["revision"],
                "archived": observed["archived"], **result,
                "matches": [label for label in result["visible_labels"] if query.casefold() in label.casefold()]}

    @api.operation("ui_action", scope="live")
    def ui_action(action: UiAction, expected_revision: str) -> dict:
        """Submit one observed game-only recipe and retain its UUID plus independent destination evidence."""
        return _act(ctx, action, expected_revision)

    @api.operation("ui_receipt")
    def ui_receipt(revision: str) -> dict:
        """Read a prior workflow outcome without resubmitting any native input."""
        revision = _pattern(revision, r"[a-f0-9]{64}", "used workflow observation revision")
        return _read_json(_root(ctx) / f"input-{revision}.json")
