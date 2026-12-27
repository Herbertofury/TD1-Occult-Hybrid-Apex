"""Typed commands on Apex's existing disposable Sims 4 bridge."""

from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlencode
from uuid import uuid4
from typing_extensions import NotRequired, TypedDict


Form = Literal[1, 2, 4, 8, 16, 32, 64]
Occult = Literal["ALIEN", "VAMPIRE", "MERMAID", "WITCH", "WEREWOLF", "FAIRY"]
TransferMode = Literal["slots", "categories", "outfits", "compatible", "fields"]


class TransferSlot(TypedDict):
    source_index: int
    source_part_id: str
    target_index: int | None
    target_part_id: str | None
    body_type: int


class TransferOutfit(TypedDict):
    source_index: int
    source_id: str
    target_index: int
    target_id: str
    slots: NotRequired[list[TransferSlot]]
    body_types: NotRequired[list[int]]


_OCCULT = dict(zip(("HUMAN", "ALIEN", "VAMPIRE", "MERMAID", "WITCH", "WEREWOLF", "FAIRY"),
                   (1, 2, 4, 8, 16, 32, 64)))
_FORMS = tuple(_OCCULT.values())
_IMAGE_IDENTITY = ("pid", "test_token", "script_sha256")
_CAS_BOUND = frozenset(("form-select", "layer-select", "member-select", "occult-view"))
_OWNER_ID = r"[a-z0-9_][a-z0-9_-]{0,63}/[a-z0-9_][a-z0-9_-]{0,63}"
_PRIVATE_KEYS = frozenset(("profile", "protected_original", "original_profile", "journal",
                           "state_path", "path", "proof", "output", "traceback"))
_PRIVATE_TEXT = re.compile(r"(?i)(?:[a-z]:[/\\]|\\\\|(?<![\w/])/(?:home|users|mnt|var|tmp)/)")


def _id(value, label="Sim ID"):
    if (type(value) is not str or re.fullmatch(r"[1-9][0-9]{0,19}", value) is None
            or int(value) >= 1 << 64):
        raise ValueError(f"Use a canonical decimal {label}.")
    return value


def _pattern(value, pattern, label):
    if type(value) is not str or re.fullmatch(pattern, value) is None:
        raise ValueError(f"Use the exact {label} returned by Apex.")
    return value


def _integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer from {low} to {high}.")
    return value


def _form(value):
    if type(value) is not int or value not in _FORMS:
        raise ValueError("Use one exact existing form flag.")
    return value


def _studio_form(value):
    if type(value) is int and (value in _FORMS or 0x40000000 <= value < 0x80000000):
        return value
    raise ValueError("Use an exact native form flag or observed independent Studio appearance handle.")


def _bool(value, label="Enabled"):
    if type(value) is not bool:
        raise ValueError(f"{label} must be a Boolean.")
    return value


def _text(value, limit, label):
    if (type(value) is not str or not 1 <= len(value.strip()) <= limit or len(value) > limit
            or any(ord(char) < 32 for char in value) or _PRIVATE_TEXT.search(value)):
        raise ValueError(f"Use bounded plain text for {label}.")
    return value


def _sha(value, label="SHA-256"):
    return _pattern(value, r"[0-9a-f]{64}", label)


def _revision(*parts):
    return sha256(json.dumps(parts, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _expect(expected, observed):
    if _sha(expected, "observation revision") != observed:
        raise ValueError("The current Apex observation differs from the expected revision. Inspect the target again.")


def _json(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _overlay_revision(session, result):
    return _revision(session.generation, result.get("ok"), result.get("native_status"), result.get("visible"),
                     result.get("toggle_events"), result.get("game_window_verified"))


class _Session:
    """One operation pinned to a registered profile and exact running process."""

    def __init__(self, ctx):
        if ctx.state is None or not ctx.state.is_absolute():
            raise ValueError("Configure the registered disposable Apex journal first.")
        import apex_cli
        import reusable_profile

        self.cli = apex_cli
        self.state = ctx.state
        self.owner_id = None
        self.cas_id = None
        try:
            _, journal, profile, original = reusable_profile.load(ctx.state)
            if ctx.profile is not None and ctx.profile.resolve(strict=True) != profile:
                raise ValueError("profile")
            configured_original = getattr(ctx, "original", None)
            if configured_original is not None and configured_original.resolve(strict=True) != original:
                raise ValueError("original")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise ValueError("The selected journal and registered disposable profile could not be verified.") from None
        try:
            self.identity = apex_cli.verified_identity(ctx.state)
            self.token = journal["token"]
            if self.identity.get("test_token") != self.token:
                raise ValueError("token")
            if self.identity.get("profile") and Path(self.identity["profile"]).resolve(strict=True) != profile:
                raise ValueError("profile")
            if ctx.game is not None:
                observed = apex_cli.game_launch.observe_game_process(self.identity["pid"])
                image = Path(observed["Path"]).resolve(strict=True)
                game = ctx.game.resolve(strict=True)
                if image != game and game not in image.parents:
                    raise ValueError("game")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise ValueError("The running game does not match the exact disposable Apex session.") from None
        self.private = (self.token, str(ctx.state), str(profile), str(original))
        self.generation = _revision(self.identity["pid"], self.identity["script_sha256"], self.token,
                                    journal.get("generation"))

    def verify_reply_identity(self, reply):
        if not isinstance(reply, dict) or any(reply.get(key) != self.identity[key] for key in _IMAGE_IDENTITY):
            raise ValueError("Apex runtime identity changed.")
        if reply.get("profile") != self.identity.get("profile"):
            raise ValueError("Apex runtime profile changed.")

    def transport(self, path, query=None, timeout=12):
        if path == "/api/native":
            # Apex can retry a lost native receipt by UUID. That UUID cache
            # belongs to the same process and cannot authorize a new instance.
            self.verify_reply_identity(self.cli.get("/api/bridge", timeout=timeout))
        reply = self.cli.get(path, query, timeout=timeout)
        if path == "/api/bridge":
            self.verify_reply_identity(reply)
        return reply

    def _submitted(self, action, request_id):
        if self.owner_id is None:
            self.owner_id = request_id

    def owned(self, state, action, sim_id=None, occult=None, value=None, seconds=30,
              transport=None, submission_observer=None):
        if state != self.state:
            raise ValueError("The operation cannot change its disposable journal.")

        def submitted(name, request_id):
            self._submitted(name, request_id)
            if name == "cas_ui_request" and isinstance(value, str):
                if json.loads(value).get("operation") != "status":
                    self.owner_id = request_id
            if submission_observer is not None:
                submission_observer(name, request_id)

        result = self.cli.owned_request(self.state, action, sim_id, occult, value, seconds,
                                        transport or self.transport, submitted)
        if not isinstance(result, dict):
            raise ValueError("The Apex reply does not match its result contract.")
        if type(result.get("cas_request_id")) is str:
            self.cas_id = result["cas_request_id"]
        return result

    def request(self, action, sim_id=None, occult=None, value=None, *, test=False, submission_observer=None):
        self.owner_id = None
        if test:
            value = _json({"test_token": self.token, "value": value})
        return self.finish(lambda: self.owned(self.state, action, sim_id, occult, value,
                                              submission_observer=submission_observer))

    def request_receipt(self, request_id):
        _pattern(request_id, r"[0-9a-f]{32}", "owned request ID")
        self.transport("/api/bridge")
        row = self.transport("/api/requests/status", {"request_id": request_id})
        self.transport("/api/bridge")
        if not isinstance(row, dict) or row.get("request_id") != request_id:
            raise ValueError("Apex returned a receipt for a different request.")
        return row

    def finish(self, function):
        try:
            return function()
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
            if self.owner_id is None:
                raise ValueError("Apex refused the request before submission or the verified bridge is unavailable.") from None
            return {"ok": False, "outcome": "unresolved", "request_id": self.owner_id,
                    "cas_request_id": self.cas_id, "retry_safe": False,
                    "message": "Apex did not return a verified completion. Retain the request identity."}

    def public(self, value):
        if isinstance(value, dict):
            return {key: self.public(item) for key, item in value.items()
                    if type(key) is str and key.casefold() not in _PRIVATE_KEYS
                    and "token" not in key.casefold() and not _PRIVATE_TEXT.search(key)
                    and not any(secret in key for secret in self.private)}
        if isinstance(value, (list, tuple)):
            return [self.public(item) for item in value]
        if isinstance(value, str):
            if _PRIVATE_TEXT.search(value) or any(secret in value for secret in self.private):
                return "[redacted]"
            return value
        if type(value) is float and not isfinite(value):
            return None
        return value

    def raw_cas(self, operation, sim_id, **arguments):
        from cas_client import execute
        from apex_core.cas_ui import envelope
        wire = {"operation": operation, **arguments}
        if operation != "result":
            if operation == "form-owner-select":
                wire["test_token"] = self.token
            envelope(sim_id, wire)
        self.owner_id = None
        self.cas_id = arguments.get("request_id")
        args = SimpleNamespace(operation=operation, state=self.state, sim_id=sim_id,
                               seconds=10, output=None, **arguments)
        return self.finish(lambda: execute(args, self.owned))

    def cas_status(self, sim_id):
        result = self.raw_cas("status", _id(sim_id))
        if result.get("ok") is not True:
            return result, None
        client = result.get("client")
        from cas_client import _owner_strip_settled
        from apex_core.cas_ui import validate_client
        validate_client(client, sim_id, {"operation": "status"})
        selected, strip = client["sim"], client.get("form_strip")
        observation = client.get("owner_pair_observation")
        if not (_owner_strip_settled(client) and isinstance(observation, dict)
                and observation.get("stable") is True):
            return result, None
        owner = _pattern(strip["selected_owner_id"], _OWNER_ID, "CAS form owner")
        household = _id(selected.get("householdId"), "household ID")
        form = _form(selected.get("occultType"))
        layer = _integer(selected.get("occultLayer"), 0, 1, "Native layer")
        session = _integer(observation.get("session"), 1, (1 << 31) - 1, "Native CAS session")
        mask = _integer(selected.get("allOccultTypes"), 1, 127, "Native occult membership")
        revision = _revision(self.generation, sim_id, household, owner, form, layer, session, mask,
                             strip.get("native_generation"), strip.get("pair_controls"),
                             strip.get("life_states"), strip.get("layout"), strip.get("variant_family"),
                             client.get("menu_state"), client.get("panel_visible"), client.get("outfit"),
                             client.get("selected"), client.get("planned_outfits"),
                             client.get("history_palette"), client.get("hair_selected_swatch_id"))
        return result, {"sim_id": sim_id, "household_id": household, "owner_id": owner, "form": form,
                        "expected_layer": layer, "native_session": session, "expected_all_occults": mask,
                        "revision": revision}

    def cas_change(self, operation, sim_id, expected_revision, **arguments):
        _sha(expected_revision, "CAS observation revision")
        result, owner = self.cas_status(sim_id)
        if owner is None:
            if result.get("outcome") == "unresolved":
                return self.public(result)
            raise ValueError("The selected CAS Sim and independent form are not settled.")
        _expect(expected_revision, owner["revision"])
        if operation in _CAS_BOUND:
            arguments.update({key: owner[key] for key in ("household_id", "expected_layer", "native_session")})
        if operation == "occult-view":
            arguments["expected_all_occults"] = owner["expected_all_occults"]
        if operation in ("pair-link", "pair-copy"):
            controls = result["client"]["form_strip"].get("pair_controls")
            pair = controls.get("pair") if isinstance(controls, dict) else None
            if (not isinstance(pair, dict) or pair.get("sim_id") != sim_id
                    or pair.get("selected_owner_id") != owner["owner_id"] or controls.get("pending") is not False):
                raise ValueError("Apex has no settled Human/form pair for the exact selected owner.")
            base = _pattern(pair.get("base_owner_id"), _OWNER_ID, "base owner")
            alt = _pattern(pair.get("alternate_owner_id"), _OWNER_ID, "alternate owner")
            human = pair.get("human_owner_id")
            if base == alt or human not in (base, alt):
                raise ValueError("The native Human/form pair is ambiguous.")
            if operation == "pair-link" and arguments["owner_id"] != (alt if base == human else base):
                raise ValueError("Linking requires the observed non-Human owner in the current pair.")
            if operation == "pair-copy" and {arguments["source_owner_id"], arguments["target_owner_id"]} != {base, alt}:
                raise ValueError("Copy requires the two distinct owners in the current pair.")
        return self.public(self.raw_cas(operation, sim_id, **arguments))

    def live_status(self, sim_id):
        result = self.request("test_status", _id(sim_id), test=True)
        return result, self.live_binding(result, sim_id)

    def live_binding(self, result, sim_id):
        if not isinstance(result, dict):
            return None
        if result.get("ok") is not True:
            return None
        sim = result.get("sim")
        if isinstance(sim, dict) and sim.get("id") != sim_id:
            raise ValueError("Live snapshot belongs to a different Sim.")
        from cas_return import live_snapshot
        if not live_snapshot(result, sim_id, result.get("household_id")):
            return None
        household = _id(result.get("household_id"), "household ID")
        save = _id(result.get("save_guid"), "save ID")
        persistence = result.get("persistence")
        checks = persistence.get("checks") if isinstance(persistence, dict) else None
        if not isinstance(checks, dict) or any(checks.get(key) is not True for key in
                ("active_household_membership", "runtime_household_identity", "manager_identity")):
            return None
        roster = persistence.get("household_sim_ids")
        if (not isinstance(roster, list) or not 1 <= len(roster) <= 8 or len(set(roster)) != len(roster)
                or sim_id not in roster):
            return None
        for member in roster:
            _id(member)
        form = _form(sim.get("current_form"))
        revision = _revision(self.generation, save, household, result["zone_id"], result["client_id"],
                             result["clock_speed"], sorted(roster), sim_id, form, sim.get("occult_flags"),
                             sim.get("membership"), sim.get("current_outfit"), sim.get("outfit_sha256"),
                             sim.get("linked_forms"))
        return {"sim_id": sim_id, "household_id": household, "save_guid": save, "form": form,
                "roster": roster, "revision": revision}

    def live_expect(self, sim_id, expected_revision):
        _sha(expected_revision, "Live observation revision")
        result, target = self.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the selected disposable household is required.")
        _expect(expected_revision, target["revision"])
        return result, target

    def form_status(self, sim_id, form, target):
        args = {"form_flags": _form(form), "save_guid": target["save_guid"],
                "household_id": target["household_id"], "include_native_record": False}
        result = self.request("test_form_snapshot", sim_id, value=args, test=True)
        appearance = result.get("appearance")
        if result.get("ok") is not True or not isinstance(appearance, dict):
            return result, None
        if result.get("sim_id") != sim_id or result.get("form_flags") != form:
            raise ValueError("Native appearance snapshot returned a different Sim/form.")
        observed = self.live_binding(result.get("live_context"), sim_id)
        if observed is None or observed["revision"] != target["revision"]:
            raise ValueError("The loaded Sim context changed during native appearance inspection.")
        appearance_hash = _sha(appearance.get("appearance_sha256"), "native appearance SHA-256")
        wrapper = _id(result.get("native_wrapper_id"), "native form identity")
        binding = {"native_wrapper_id": wrapper, "appearance_sha256": appearance_hash, "form": form}
        if target["form"] == form:
            active = result.get("active_live_appearance")
            if not isinstance(active, dict):
                raise ValueError("The active native appearance was not observed.")
            binding["active_appearance_sha256"] = _sha(active.get("appearance_sha256"), "active appearance SHA-256")
        revision = _revision(target["revision"], binding)
        return result, {**binding, "revision": revision}

    def studio(self, sim_id, form, action, value=None, *, submission_observer=None):
        _id(sim_id)
        exact_transfer = (action in ("paste_preview", "paste_live") and isinstance(value, dict)
                          and "transfer_revision" in value)
        if isinstance(value, dict):
            value = _json(value)
        envelope = _json({"form": _studio_form(form), "value": value})
        if exact_transfer:
            if len(value) > 8192 or len(urlencode({"value": envelope})) > 15000:
                raise ValueError("The exact outfit transfer exceeds the bounded Apex transport size.")
        elif len(envelope) > 3600:
            raise ValueError("Studio request exceeds the bounded transport size.")
        if submission_observer is None:
            return self.request("studio_" + action, sim_id, value=envelope)
        return self.request("studio_" + action, sim_id, value=envelope, submission_observer=submission_observer)

    def studio_status(self, sim_id, form):
        live, target = self.live_status(sim_id)
        if target is None:
            raise ValueError("Studio requires the exact instanced Sim in the loaded disposable household.")
        result = self.studio(sim_id, form, "status")
        if result.get("ok") is not True:
            return result, None
        if result.get("runtime_pid") != self.identity["pid"] or result.get("inspected_form_flags") != form:
            raise ValueError("Studio replied for a different runtime or form.")
        lane = _text(result.get("history_lane"), 250, "Studio owner lane")
        expected_lane = f"{target['save_guid']}:{live['save_slot']}:{sim_id}:{form}"
        if live["save_slot"] in (0, 0xffffffff):
            expected_lane += f":runtime-{self.identity['pid']}"
        if lane != expected_lane + ":full-appearance-v1":
            raise ValueError("Studio history lane belongs to a different save, Sim, or independent form.")
        appearance = _sha(result.get("appearance_sha256"), "Studio appearance SHA-256")
        revision = _revision(target["revision"], form, lane, appearance, result.get("history_cursor"),
                             result.get("pending_preview"), result.get("hair_policy"),
                             result.get("color_clipboard_ready"), result.get("transfer_revision"))
        return result, {"lane": lane, "appearance_sha256": appearance, "revision": revision}

    def studio_expect(self, sim_id, form, expected_revision):
        _sha(expected_revision, "Studio observation revision")
        result, owner = self.studio_status(sim_id, form)
        if owner is None:
            raise ValueError("The selected Studio lane could not be verified.")
        _expect(expected_revision, owner["revision"])
        return result, {"lane": owner["lane"], "appearance_sha256": owner["appearance_sha256"]}


def register(api, ctx):
    """Register the public gameplay commands without opening a profile."""

    def cas_change(operation, sim_id, revision, **values):
        return _Session(ctx).cas_change(operation, sim_id, revision, **values)

    @api.operation("apex_preservation")
    def apex_preservation() -> dict:
        """Inspect Apex's installed CAS preservation boundary."""
        session = _Session(ctx)
        return session.public(session.request("cas_preservation_status"))

    @api.operation("apex_overlay")
    def apex_overlay() -> dict:
        """Read the F11 overlay's availability, visibility and render verification."""
        session = _Session(ctx)
        result = session.request("overlay_status")
        revision = _overlay_revision(session, result)
        return session.public({**result, "revision": revision})

    @api.operation("apex_overlay_start", scope="live")
    def apex_overlay_start(expected_revision: str) -> dict:
        """Initialize Apex's installed F11 overlay through the verified native loader."""
        session = _Session(ctx)
        result = session.request("overlay_status")
        if result.get("outcome") == "unresolved":
            return session.public(result)
        _expect(expected_revision, _overlay_revision(session, result))
        if result.get("ok") is True and result.get("game_window_verified") is True:
            return session.public({**result, "changed": False})
        return session.public(session.request("overlay_start"))

    @api.operation("apex_overlay_visibility", scope="live")
    def apex_overlay_visibility(visible: bool, expected_revision: str) -> dict:
        """Show or hide Apex's F11 overlay through its native visibility command."""
        _bool(visible)
        session = _Session(ctx)
        current = session.request("overlay_status")
        if current.get("ok") is not True or type(current.get("visible")) is not bool:
            raise ValueError("The verified Apex F11 overlay is unavailable.")
        _expect(expected_revision, _overlay_revision(session, current))
        if current["visible"] is visible:
            return {"ok": True, "visible": visible, "changed": False}
        return session.public(session.request("overlay_show" if visible else "overlay_hide"))

    @api.operation("apex_overlay_capabilities")
    def apex_overlay_capabilities() -> dict:
        """Inspect the running Apex F11 capability report."""
        session = _Session(ctx)
        return session.public(session.request("overlay_capabilities"))

    @api.operation("cas_panels")
    def cas_panels() -> dict:
        """List the native CAS panel identifiers registered by Apex."""
        session = _Session(ctx)
        return session.public(session.request("cas_ui_panels"))

    @api.operation("cas_diagnostics")
    def cas_diagnostics() -> dict:
        """Inspect native CAS peers, transport and pending state."""
        session = _Session(ctx)
        return session.public(session.request("cas_ui_diagnostics"))

    @api.operation("cas_status")
    def cas_status(sim_id: str) -> dict:
        """Read the selected CAS Sim, form, outfit and revision for the next command."""
        session = _Session(ctx)
        result, owner = session.cas_status(sim_id)
        return session.public({**result, "owner": owner, "revision": owner["revision"] if owner else None})

    @api.operation("cas_result")
    def cas_result(sim_id: str, request_id: str) -> dict:
        """Poll a previously returned native CAS UUID without resubmitting it."""
        _pattern(request_id, r"[0-9a-f]{32}", "native CAS request ID")
        session = _Session(ctx)
        result = session.raw_cas("result", _id(sim_id), request_id=request_id)
        if result.get("cas_request_id") != request_id:
            raise ValueError("The native CAS receipt belongs to a different request.")
        member = result.get("member_selection")
        client = result.get("client", {})
        selected = client.get("sim") if isinstance(client, dict) else None
        owner = member.get("source_sim_id") if isinstance(member, dict) else None
        if owner is None and isinstance(selected, dict):
            owner = selected.get("simId")
        if owner == sim_id:
            return session.public(result)
        if owner is not None:
            raise ValueError("The native CAS receipt belongs to a different Sim.")
        return {"ok": False, "outcome": result.get("outcome", "owner-unobserved"),
                "cas_request_id": request_id}

    @api.operation("cas_navigate", scope="live")
    def cas_navigate(sim_id: str, expected_revision: str, panel: str) -> dict:
        """Navigate to one native CAS panel and verify its visibility."""
        return cas_change("panel", sim_id, expected_revision, panel=panel)

    @api.operation("cas_member_select", scope="live")
    def cas_member_select(sim_id: str, expected_revision: str, target_sim_id: str) -> dict:
        """Switch to an existing member of the same CAS household."""
        return cas_change("member-select", sim_id, expected_revision, target_sim_id=_id(target_sim_id))

    @api.operation("cas_form_select", scope="live")
    def cas_form_select(sim_id: str, expected_revision: str, form: Form) -> dict:
        """Select a form in the existing native primary/alternate pair."""
        return cas_change("form-select", sim_id, expected_revision, form_flags=_form(form))

    @api.operation("cas_layer_select", scope="live")
    def cas_layer_select(sim_id: str, expected_revision: str, target_layer: Literal[0, 1]) -> dict:
        """Select the exact primary or alternate layer of a native form pair."""
        return cas_change("layer-select", sim_id, expected_revision,
                          target_layer=_integer(target_layer, 0, 1, "Target layer"))

    @api.operation("cas_form_owner_select", scope="live")
    def cas_form_owner_select(sim_id: str, expected_revision: str, owner_id: str, native_kind: Form) -> dict:
        """Select one visible independent form owner on the marked disposable profile."""
        session = _Session(ctx)
        result, owner = session.cas_status(sim_id)
        if owner is None:
            raise ValueError("The selected CAS Sim and independent form are not settled.")
        _expect(expected_revision, owner["revision"])
        from cas_client import _require_visible_form_owner
        client = result["client"]
        _require_visible_form_owner(client, owner_id)
        native_kind = _form(native_kind)
        owned_mask = _integer(client["form_strip"].get("owned_mask"), 1, 127, "Captured membership")
        return session.public(session.raw_cas("form-owner-select", sim_id,
            owner_id=owner_id, native_kind=native_kind, owned_mask=owned_mask,
            household_id=owner["household_id"], expected_layer=owner["expected_layer"],
            native_session=owner["native_session"]))

    @api.operation("cas_occult_view", scope="live")
    def cas_occult_view(sim_id: str, expected_revision: str, form: Form) -> dict:
        """View an already-owned occult appearance using the standard native selector."""
        return cas_change("occult-view", sim_id, expected_revision, occult_type=_form(form))

    @api.operation("cas_form_menu", scope="live")
    def cas_form_menu(sim_id: str, expected_revision: str, family: str = "all") -> dict:
        """Open a named life-state family or the main native CAS form menu."""
        return cas_change("form-menu", sim_id, expected_revision, family=family)

    @api.operation("cas_pair_link", scope="live")
    def cas_pair_link(sim_id: str, expected_revision: str, owner_id: str,
                      enabled: bool, category_flags: int | None = None) -> dict:
        """Link or unlink the visible Human/form pair, optionally for an exact category mask."""
        mask = {} if category_flags is None else {"category_flags": category_flags}
        return cas_change("pair-link", sim_id, expected_revision,
                          owner_id=owner_id, enabled=enabled, **mask)

    @api.operation("cas_pair_copy", scope="live")
    def cas_pair_copy(sim_id: str, expected_revision: str, source_owner_id: str,
                      target_owner_id: str, category_flags: int | None = None) -> dict:
        """Copy in the stated direction between the two visible independent appearance owners."""
        mask = {} if category_flags is None else {"category_flags": category_flags}
        return cas_change("pair-copy", sim_id, expected_revision, source_owner_id=source_owner_id,
                          target_owner_id=target_owner_id, **mask)

    @api.operation("cas_outfit", scope="live")
    def cas_outfit(sim_id: str, expected_revision: str, category: int, index: int) -> dict:
        """Select an existing category and zero-based outfit in native CAS."""
        return cas_change("outfit", sim_id, expected_revision, category=category, index=index)

    @api.operation("cas_outfit_add", scope="live")
    def cas_outfit_add(sim_id: str, expected_revision: str, category: int) -> dict:
        """Append one outfit in a native CAS category."""
        return cas_change("outfit-add", sim_id, expected_revision, category=category)

    @api.operation("cas_choices")
    def cas_choices(sim_id: str, group: Literal["catalog-state", "hair-matching", "occults",
                    "voices", "walkstyles", "detail-status"]) -> dict:
        """Read a typed native CAS choice list or control state."""
        if group not in ("catalog-state", "hair-matching", "occults", "voices", "walkstyles", "detail-status"):
            raise ValueError("Choose a supported native CAS inspection group.")
        session = _Session(ctx)
        status, owner = session.cas_status(sim_id)
        if owner is None:
            return session.public({**status, "revision": None})
        return session.public({**session.raw_cas(group, sim_id), "revision": owner["revision"]})

    @api.operation("cas_catalog", scope="live")
    def cas_catalog(sim_id: str, expected_revision: str, panel: str, offset: int = 0, limit: int = 8) -> dict:
        """Read a bounded page from the selected native CAS catalog panel."""
        return cas_change("catalog", sim_id, expected_revision, panel=panel, offset=offset, limit=limit)

    @api.operation("cas_catalog_variants", scope="live")
    def cas_catalog_variants(sim_id: str, expected_revision: str, panel: str, data_id: str) -> dict:
        """Read the exact style and color variants of a native catalog item."""
        return cas_change("variants", sim_id, expected_revision, panel=panel, data_id=data_id)

    @api.operation("cas_catalog_select", scope="live")
    def cas_catalog_select(sim_id: str, expected_revision: str, panel: str, data_id: str,
                           base_data_id: str | None = None) -> dict:
        """Select a native catalog item, optionally bound to its exact base variant."""
        fields = {} if base_data_id is None else {"base_data_id": base_data_id}
        return cas_change("select", sim_id, expected_revision, panel=panel, data_id=data_id, **fields)

    @api.operation("cas_catalog_item", scope="live")
    def cas_catalog_item(sim_id: str, expected_revision: str, panel: str, data_id: str,
                         action: Literal["preset", "remove"]) -> dict:
        """Apply a specific native preset or remove a specific catalog item."""
        if action not in ("preset", "remove"):
            raise ValueError("Choose preset or remove.")
        return cas_change(action, sim_id, expected_revision, panel=panel, data_id=data_id)

    @api.operation("cas_catalog_search", scope="live")
    def cas_catalog_search(sim_id: str, expected_revision: str, text: str) -> dict:
        """Set the native CAS catalog search query. Empty text clears the search."""
        return cas_change("catalog-search", sim_id, expected_revision, text=text)

    @api.operation("cas_catalog_companion", scope="live")
    def cas_catalog_companion(sim_id: str, expected_revision: str,
            action: Literal["all", "favorites", "recent", "hidden", "hide-mode",
                            "toggle-favorite", "toggle-hidden", "random-favorite", "pause",
                            "play", "refresh-search", "columns-reset"],
            data_id: str | None = None) -> dict:
        """Use a named native catalog companion view, filter or exact item toggle."""
        return cas_change("catalog-companion", sim_id, expected_revision, action=action, data_id=data_id)

    @api.operation("cas_catalog_view", scope="live")
    def cas_catalog_view(sim_id: str, expected_revision: str,
                         view: Literal["category", "items", "style", "layout", "closed", "open"]) -> dict:
        """Open, close or show a specific native catalog workspace view."""
        if view == "open":
            return cas_change("catalog-open", sim_id, expected_revision)
        return cas_change("catalog-view", sim_id, expected_revision, view=view)

    @api.operation("cas_catalog_cards", scope="live")
    def cas_catalog_cards(sim_id: str, expected_revision: str, card_scale: float,
                          gap_x: float, gap_y: float) -> dict:
        """Set native catalog card scale and horizontal and vertical spacing."""
        return cas_change("catalog-cards", sim_id, expected_revision, card_scale=card_scale, gap_x=gap_x, gap_y=gap_y)

    @api.operation("cas_catalog_reset_cards", scope="live")
    def cas_catalog_reset_cards(sim_id: str, expected_revision: str) -> dict:
        """Restore native catalog card layout defaults."""
        return cas_change("catalog-card-reset", sim_id, expected_revision)

    @api.operation("cas_catalog_style", scope="live")
    def cas_catalog_style(sim_id: str, expected_revision: str, columns: int, color: int,
            glow: float = 0, animation: Literal["none", "pulse", "flash"] = "none",
            strength: float = 1, period: float = 1.2, border: float = 2) -> dict:
        """Set the native catalog columns and selection-highlight style."""
        return cas_change("catalog-style", sim_id, expected_revision, columns=columns, color=color,
            glow=glow, animation=animation, strength=strength, period=period, border=border)

    @api.operation("cas_catalog_slider", scope="live")
    def cas_catalog_slider(sim_id: str, expected_revision: str,
            control: Literal["columns", "red", "green", "blue", "glow", "border", "period",
                             "strength", "card_scale", "gap_x", "gap_y"], fraction: float) -> dict:
        """Move one semantic catalog slider to a fractional position."""
        return cas_change("catalog-slider", sim_id, expected_revision, control=control, fraction=fraction)

    @api.operation("cas_catalog_width", scope="live")
    def cas_catalog_width(sim_id: str, expected_revision: str, delta_x: float) -> dict:
        """Resize the native catalog from its observed right-edge handle."""
        return cas_change("catalog-width-drag", sim_id, expected_revision, delta_x=delta_x)

    @api.operation("cas_catalog_move", scope="live")
    def cas_catalog_move(sim_id: str, expected_revision: str,
            direction: Literal["left", "right", "up", "down", "home", "end", "pageup", "pagedown"]) -> dict:
        """Advance the semantic native catalog cursor without sending an OS key."""
        return cas_change("catalog-key", sim_id, expected_revision, key=direction)

    @api.operation("cas_workspace", scope="live")
    def cas_workspace(sim_id: str, expected_revision: str, x: float, y: float, scale: float,
                      locked: bool, collapsed: bool) -> dict:
        """Set CAS form strip placement, scale, lock and collapse state."""
        return cas_change("workspace", sim_id, expected_revision, x=x, y=y, scale=scale,
                          locked=locked, collapsed=collapsed)

    @api.operation("cas_outfit_panel_layout", scope="live")
    def cas_outfit_panel_layout(sim_id: str, expected_revision: str, x: float, y: float,
                                scale: float, locked: bool) -> dict:
        """Move or scale Apex's Current Outfit panel with normalized native coordinates."""
        return cas_change("panel-layout", sim_id, expected_revision, x=x, y=y, scale=scale, locked=locked)

    @api.operation("cas_body_types", scope="live")
    def cas_body_types(sim_id: str, expected_revision: str, panel: str, select: int | None = None) -> dict:
        """Read the panel's body-type groups or select an explicit group."""
        if select is None:
            return cas_change("body-types", sim_id, expected_revision, panel=panel)
        return cas_change("body-type", sim_id, expected_revision, panel=panel, body_type=select)

    @api.operation("cas_filters", scope="live")
    def cas_filters(sim_id: str, expected_revision: str, panel: str, clear: bool = False) -> dict:
        """Read or clear native filters on the selected CAS panel."""
        return cas_change("filter-clear" if _bool(clear, "Clear") else "filters", sim_id,
                          expected_revision, panel=panel)

    @api.operation("cas_layers", scope="live")
    def cas_layers(sim_id: str, expected_revision: str, panel: str, body_type: int,
                   append: bool = False) -> dict:
        """Inspect native part layers or append one layer of the requested body type."""
        return cas_change("layer-add" if _bool(append, "Append") else "layers", sim_id,
                          expected_revision, panel=panel, body_type=body_type)

    @api.operation("cas_layer_item", scope="live")
    def cas_layer_item(sim_id: str, expected_revision: str, panel: str, body_type: int,
                       layer_index: int, layer_id: int, data_id: str) -> dict:
        """Select the exact catalog item on a specific native part layer."""
        return cas_change("select-layer", sim_id, expected_revision, panel=panel, body_type=body_type,
                          layer_index=layer_index, layer_id=layer_id, data_id=data_id)

    @api.operation("cas_layer_order", scope="live")
    def cas_layer_order(sim_id: str, expected_revision: str, panel: str, body_type: int,
                        layer_index: int, layer_id: int, target_index: int | None = None) -> dict:
        """Move one exact part layer, or remove that layer when no destination is supplied."""
        fields = {} if target_index is None else {"target_index": target_index}
        return cas_change("layer-remove" if target_index is None else "layer-move",
                          sim_id, expected_revision, panel=panel, body_type=body_type,
                          layer_index=layer_index, layer_id=layer_id, **fields)

    @api.operation("cas_swatches", scope="live")
    def cas_swatches(sim_id: str, expected_revision: str, swatch_type: int, offset: int = 0,
                     limit: int = 8) -> dict:
        """Inspect a page of native swatches for the requested swatch family."""
        return cas_change("swatches", sim_id, expected_revision, swatch_type=swatch_type,
                          offset=offset, limit=limit)

    @api.operation("cas_swatch", scope="live")
    def cas_swatch(sim_id: str, expected_revision: str, swatch_type: int, data_id: str,
                    color_index: int = 0) -> dict:
        """Choose an exact native swatch and optional fur palette color index."""
        return cas_change("swatch", sim_id, expected_revision, swatch_type=swatch_type,
                          data_id=data_id, color_index=color_index)

    @api.operation("cas_hair_swatch", scope="live")
    def cas_hair_swatch(sim_id: str, expected_revision: str, data_id: str) -> dict:
        """Choose an exact native hair swatch."""
        return cas_change("hair-swatch", sim_id, expected_revision, data_id=data_id)

    @api.operation("cas_hair_match", scope="live")
    def cas_hair_match(sim_id: str, expected_revision: str, flags: int) -> dict:
        """Set the native flags for matching hair color across related parts."""
        return cas_change("hair-match", sim_id, expected_revision, flags=flags)

    @api.operation("cas_modifiers", scope="live")
    def cas_modifiers(sim_id: str, expected_revision: str, panel: str, data_id: str,
                      layer_index: int = -1, layer_id: int = 0) -> dict:
        """Inspect the modifiers on an exact native item and layer."""
        return cas_change("modifiers", sim_id, expected_revision, panel=panel, data_id=data_id,
                          layer_index=layer_index, layer_id=layer_id)

    @api.operation("cas_color_sliders", scope="live")
    def cas_color_sliders(sim_id: str, expected_revision: str, panel: str, data_id: str,
                          hue: float, opacity: float, saturation: float, brightness: float,
                          layer_index: int = -1, layer_id: int = 0) -> dict:
        """Set the exact item's native hue, opacity, saturation and brightness values."""
        return cas_change("color-sliders", sim_id, expected_revision, panel=panel, data_id=data_id,
                          layer_index=layer_index, layer_id=layer_id, hue=hue, opacity=opacity,
                          saturation=saturation, brightness=brightness)

    @api.operation("cas_physique", scope="live")
    def cas_physique(sim_id: str, expected_revision: str, physique_type: Literal[0, 1], value: float) -> dict:
        """Set the native weight (0) or muscle (1) slider to a fraction."""
        return cas_change("physique", sim_id, expected_revision, physique_type=physique_type, value=value)

    @api.operation("cas_voice_actor", scope="live")
    def cas_voice_actor(sim_id: str, expected_revision: str, actor_index: int) -> dict:
        """Select one currently eligible native voice actor by zero-based index."""
        return cas_change("voice-actor", sim_id, expected_revision, actor_index=actor_index)

    @api.operation("cas_voice_pitch", scope="live")
    def cas_voice_pitch(sim_id: str, expected_revision: str, value: float) -> dict:
        """Set pitch within the selected native voice's advertised range."""
        return cas_change("voice-pitch", sim_id, expected_revision, value=value)

    @api.operation("cas_walkstyle", scope="live")
    def cas_walkstyle(sim_id: str, expected_revision: str, data_id: str) -> dict:
        """Select an eligible native walkstyle by resource ID."""
        return cas_change("walkstyle", sim_id, expected_revision, data_id=data_id)

    @api.operation("cas_detail_mode", scope="live")
    def cas_detail_mode(sim_id: str, expected_revision: str, enabled: bool) -> dict:
        """Enter or leave native CAS detail mode."""
        return cas_change("detail-mode", sim_id, expected_revision, enabled=enabled)

    @api.operation("cas_history_step", scope="live")
    def cas_history_step(sim_id: str, expected_revision: str, direction: Literal["undo", "redo"]) -> dict:
        """Use the native CAS undo or redo control for the observed owner."""
        if direction not in ("undo", "redo"):
            raise ValueError("Choose undo or redo.")
        return cas_change(direction, sim_id, expected_revision)

    @api.operation("cas_enter", scope="live")
    def cas_enter(sim_id: str, expected_revision: str, expected_form_revision: str,
                  mode: Literal["full", "single", "native-full", "mccc-full"] = "full") -> dict:
        """Request protected CAS entry for the exact instanced disposable Sim."""
        if mode not in ("full", "single", "native-full", "mccc-full"):
            raise ValueError("Choose a supported CAS entry route.")
        session = _Session(ctx)
        live_before, target = session.live_expect(sim_id, expected_revision)
        _, appearance = session.form_status(sim_id, target["form"], target)
        if appearance is None:
            raise ValueError("The exact native appearance owner is unavailable.")
        _expect(expected_form_revision, appearance["revision"])
        from . import cas_companion_peer
        # Other supported entry routes keep their existing receiver gates.
        # This extra authority applies only to the companion's Human/full pair.
        roster = live_before.get('persistence', {}).get('household_sim_ids', [])
        eligible_pair = (mode == 'full' and isinstance(roster, list) and len(roster) == 2
                         and live_before.get('sim', {}).get('occult_flags') == 1
                         and live_before['sim'].get('current_form') == 1)
        peer_before = (cas_companion_peer.prepare(ctx, session, live_before, mode)
                       if eligible_pair and cas_companion_peer.candidate(ctx, session, live_before) else None)
        selected_before = None
        if (mode != "single" and isinstance(roster, list) and len(roster) == 2
                and live_before['sim'].get('current_form') == 1
                and len(live_before['sim'].get("membership") or []) >= 2):
            from . import cas_selected_hybrid
            selected_target = cas_selected_hybrid.current_target(ctx, session, live_before)
            if selected_target is not None:
                if peer_before is not None:
                    raise ValueError("Two possible CAS preservation owners were identified.")
                selected_before = cas_selected_hybrid.prepare(ctx, session, live_before, mode, selected_target)
        if peer_before is not None or selected_before is not None:
            _, refreshed = session.live_expect(sim_id, expected_revision)
            _, refreshed_form = session.form_status(sim_id, refreshed["form"], refreshed)
            if refreshed_form is None:
                raise ValueError('Human owner changed during the companion peer preflight.')
            _expect(expected_form_revision, refreshed_form['revision'])
        result = session.request("test_cas", sim_id, value=None if mode == "single" else mode, test=True)
        if peer_before is not None:
            result = {**result, "companion_peer_before": peer_before}
        if selected_before is not None:
            result = {**result, "companion_selected_before": selected_before}
        return session.public(result)

    def return_proof(session, sim_id, household_id, settle_ticks, prior=None, prior_sha256=None):
        if ctx.scratch is None or not ctx.scratch.is_dir() or not ctx.scratch.is_absolute():
            raise ValueError("Configure the existing Apex scratch directory for retained return receipts.")
        from cas_return import observe
        from source_manifest import sha256 as file_sha256

        proof_id = uuid4().hex
        output = ctx.scratch / ("cas-return-" + proof_id + ".json")
        session.owner_id = session.cas_id = None
        result = session.finish(lambda: observe(session.state, output, session.identity, session.owned,
            sim_id, household_id, settle_ticks=settle_ticks, transport=session.transport,
            resume_proof=prior, resume_sha256=prior_sha256))
        if output.is_file():
            result = {**result, "proof_id": proof_id, "proof_sha256": file_sha256(output)}
        return session.public(result)

    @api.operation("cas_return", scope="live")
    def cas_return(sim_id: str, expected_revision: str, settle_ticks: int = 30) -> dict:
        """Accept CAS once through Apex and verify the native return to paused Live mode."""
        _integer(settle_ticks, 1, 6000, "Settle ticks")
        session = _Session(ctx)
        _, owner = session.cas_status(sim_id)
        if owner is None:
            raise ValueError("The selected CAS Sim and independent form are not settled.")
        _expect(expected_revision, owner["revision"])
        return return_proof(session, sim_id, owner["household_id"], settle_ticks)

    @api.operation("cas_return_resume", scope="live")
    def cas_return_resume(sim_id: str, household_id: str, proof_id: str, expected_proof_sha256: str,
                          settle_ticks: int = 30) -> dict:
        """Resume observation of one retained CAS return receipt without repeating Accept."""
        _id(sim_id)
        _id(household_id, "household ID")
        _pattern(proof_id, r"[0-9a-f]{32}", "CAS return proof ID")
        _sha(expected_proof_sha256)
        _integer(settle_ticks, 1, 6000, "Settle ticks")
        if ctx.scratch is None:
            raise ValueError("Configure the existing Apex scratch directory for retained return receipts.")
        session = _Session(ctx)
        prior = ctx.scratch / ("cas-return-" + proof_id + ".json")
        return return_proof(session, sim_id, household_id, settle_ticks, prior, expected_proof_sha256)

    @api.operation("sim_roster")
    def sim_roster() -> dict:
        """List the Sims observed by the native Sim manager in the disposable session."""
        session = _Session(ctx)
        result = session.request("list_sims")
        rows = result.get("data")
        if result.get("ok") is True and isinstance(rows, list):
            result["data"] = [{**row, "id": str(row["id"])} for row in rows
                              if isinstance(row, dict) and "id" in row]
        return session.public(result)

    @api.operation("sim_status")
    def sim_status(sim_id: str) -> dict:
        """Read the exact native Live Sim, save, household, clock, outfit, and revision."""
        session = _Session(ctx)
        result, target = session.live_status(sim_id)
        return session.public({**result, "owner": target, "revision": target["revision"] if target else None})

    @api.operation("sim_native_form")
    def sim_native_form(sim_id: str, form: Form) -> dict:
        """Inspect exact native appearance and owner identity for the requested existing form."""
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        result, owner = session.form_status(sim_id, form, target)
        return session.public({**result, "owner": owner, "revision": owner["revision"] if owner else None})

    @api.operation("sim_native_record")
    def sim_native_record(sim_id: str) -> dict:
        """Inspect supported and runtime-discovered native fields for the exact loaded disposable Sim."""
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        return session.public(session.request("test_all_data", sim_id, test=True))

    @api.operation("sim_create_test", scope="live")
    def sim_create_test(sim_id: str, expected_revision: str) -> dict:
        """Create one test Sim in the exact disposable active household."""
        session = _Session(ctx)
        _, target = session.live_expect(sim_id, expected_revision)
        if len(target["roster"]) >= 8:
            raise ValueError("The selected household has no free slot.")
        return session.public(session.request("test_create_sim", sim_id, test=True))

    @api.operation("sim_outfit", scope="live")
    def sim_outfit(sim_id: str, expected_revision: str, category: int, index: int) -> dict:
        """Equip one existing outfit on the exact current Live form."""
        payload = {"category": _integer(category, 0, 1023, "Outfit category"),
                   "index": _integer(index, 0, 1023, "Outfit index")}
        session = _Session(ctx)
        session.live_expect(sim_id, expected_revision)
        return session.public(session.request("test_outfit", sim_id, value=payload, test=True))

    @api.operation("sim_clock", scope="live")
    def sim_clock(sim_id: str, expected_revision: str, speed: Literal[0, 1, 2, 3]) -> dict:
        """Set native simulation speed while bound to the exact loaded household and current clock."""
        speed = _integer(speed, 0, 3, "Clock speed")
        session = _Session(ctx)
        state, _ = session.live_expect(sim_id, expected_revision)
        if state["clock_speed"] == speed:
            return {"ok": True, "clock_speed": speed, "changed": False}
        action = ("test_pause", "test_play", "test_speed2", "test_speed3")[speed]
        return session.public(session.request(action, sim_id, test=True))

    @api.operation("sim_safety")
    def sim_safety(sim_id: str) -> dict:
        """Inspect native autonomy, death prevention, sunlight and umbrella preferences."""
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        result = session.request("qol_status", sim_id)
        if result.get("ok") is not True:
            return session.public(result)
        revision = _revision(target["revision"], result.get("qol"))
        return session.public({**result, "revision": revision})

    @api.operation("sim_safety_set", scope="live")
    def sim_safety_set(sim_id: str, expected_revision: str,
            setting: Literal["autonomy-paused", "death-prevented", "sunlight-blocked", "umbrella-blocked"],
            enabled: bool) -> dict:
        """Set an explicit Apex safety preference using its restorable native control."""
        _bool(enabled)
        routes = {"autonomy-paused": ("qol_autonomy_resume", "qol_autonomy_pause"),
                  "death-prevented": ("qol_death_restore", "qol_death_prevent"),
                  "sunlight-blocked": ("qol_sunlight_off", "qol_sunlight_on"),
                  "umbrella-blocked": ("qol_umbrella_off", "qol_umbrella_on")}
        if setting not in routes:
            raise ValueError("Choose one supported Apex safety setting.")
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        result = session.request("qol_status", sim_id)
        if result.get("ok") is not True:
            return session.public(result)
        _expect(expected_revision, _revision(target["revision"], result.get("qol")))
        return session.public(session.request(routes[setting][int(enabled)], sim_id))

    def occult_observation(session, sim_id):
        source, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        raw = session.request("health", sim_id)
        return source, target, raw

    @api.operation("occult_health")
    def occult_health(sim_id: str) -> dict:
        """Inspect current occult membership, existing forms and Apex's health report."""
        session = _Session(ctx)
        source, target, health = occult_observation(session, sim_id)
        return session.public({"ok": health.get("ok") is True, "sim": source["sim"], "health": health,
                               "owner": target, "revision": target["revision"]})

    @api.operation("occult_membership", scope="live")
    def occult_membership(sim_id: str, expected_revision: str, occult: Occult, present: bool,
                          expected_form_revision: str) -> dict:
        """Add a supported occult identity or remove one from the exact disposable Sim."""
        _bool(present, "Present")
        if occult not in _OCCULT or occult == "HUMAN":
            raise ValueError("Choose one supported non-Human occult identity.")
        session = _Session(ctx)
        state, target = session.live_expect(sim_id, expected_revision)
        observed = {row["flags"] for row in state["sim"]["membership"] if isinstance(row, dict) and "flags" in row}
        form = _OCCULT[occult]
        if (form in observed) is present:
            return {"ok": True, "present": present, "changed": False}
        if not present and target["form"] == form:
            raise ValueError("Switch to another existing form before removing the active occult identity.")
        _, appearance = session.form_status(sim_id, target["form"] if present else form, target)
        if appearance is None:
            raise ValueError("The exact native appearance owner is unavailable.")
        _expect(expected_form_revision, appearance["revision"])
        return session.public(session.request("add" if present else "remove", sim_id, occult=occult))

    @api.operation("occult_switch", scope="live")
    def occult_switch(sim_id: str, expected_revision: str, target_form: Form,
                      expected_form_revision: str) -> dict:
        """Switch to an exact existing form through Apex's preserved form-bank transaction."""
        session = _Session(ctx)
        _, target = session.live_expect(sim_id, expected_revision)
        result, form = session.form_status(sim_id, target_form, target)
        if form is None or result.get("stored_form_present") is not True:
            raise ValueError("The requested independent stored form is unavailable.")
        _expect(expected_form_revision, form["revision"])
        if target["form"] == target_form:
            return {"ok": True, "form": target_form, "changed": False}
        name = next(name for name, flag in _OCCULT.items() if flag == target_form)
        return session.public(session.request("human" if target_form == 1 else "switch", sim_id, occult=name))

    @api.operation("occult_transform", scope="live")
    def occult_transform(sim_id: str, expected_revision: str,
            transformation: Literal["fairy-reveal", "fairy-conceal", "vampire-show-dark", "vampire-hide-dark"]) -> dict:
        """Queue a reviewed native transformation with EA's interaction tests intact."""
        transforms = {"fairy-reveal": (425308, 64), "fairy-conceal": (425311, 64),
                      "vampire-show-dark": (152200, 4), "vampire-hide-dark": (152201, 4)}
        if transformation not in transforms:
            raise ValueError("Choose one reviewed native transformation.")
        session = _Session(ctx)
        state, target = session.live_expect(sim_id, expected_revision)
        affordance, flags = transforms[transformation]
        if not any(row.get("flags") == flags for row in state["sim"]["membership"]):
            raise ValueError("The selected Sim lacks the requested occult membership.")
        result = session.request("test_native_transform", sim_id, test=True,
                                 value={"affordance_id": affordance, "save_guid": target["save_guid"],
                                        "household_id": target["household_id"]})
        return session.public(result)

    @api.operation("occult_werewolf_style")
    def occult_werewolf_style(sim_id: str) -> dict:
        """Read the exact Sim's legacy native EA or Human/CC Werewolf style selection."""
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        result = session.request("werewolf_human_status", sim_id)
        if result.get("ok") is not True:
            return session.public(result)
        value = [result.get(key) for key in ("enabled", "appearance_style", "receipt_state", "visual_form")]
        return session.public({**result, "revision": _revision(target["revision"], value)})

    @api.operation("occult_werewolf_style_set", scope="live")
    def occult_werewolf_style_set(sim_id: str, expected_revision: str, expected_human_revision: str,
                                 expected_werewolf_revision: str, human_cc: bool) -> dict:
        """Switch the exact existing Werewolf style with both appearance owners verified."""
        _bool(human_cc, "Human CC")
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        result = session.request("werewolf_human_status", sim_id)
        if result.get("ok") is not True:
            return session.public(result)
        value = [result.get(key) for key in ("enabled", "appearance_style", "receipt_state", "visual_form")]
        _expect(expected_revision, _revision(target["revision"], value))
        if result.get("receipt_state") not in ("enabled", "disabled"):
            raise ValueError("Apex retained an unresolved Werewolf style receipt.")
        if result.get("enabled") is human_cc:
            return {"ok": True, "enabled": human_cc, "changed": False}
        _, human = session.form_status(sim_id, 1, target)
        _, werewolf = session.form_status(sim_id, 32, target)
        if human is None or werewolf is None:
            raise ValueError("Both existing native Human and Werewolf owners must be observed.")
        _expect(expected_human_revision, human["revision"])
        _expect(expected_werewolf_revision, werewolf["revision"])
        return session.public(session.request("werewolf_human_on" if human_cc else "werewolf_human_off", sim_id))

    @api.operation("occult_drift_status")
    def occult_drift_status(sim_id: str) -> dict:
        """Inspect recorded Drift Guard warnings, baselines and settings for a Sim."""
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        report = session.request("drift_status", sim_id)
        revision = _revision(target["revision"], report.get("data"))
        return session.public({**report, "revision": revision})

    @api.operation("occult_drift_scan", scope="live")
    def occult_drift_scan(sim_id: str, expected_revision: str, occult: Occult) -> dict:
        """Recompute Drift Guard warnings for one explicitly selected occult form."""
        if occult not in _OCCULT or occult == "HUMAN":
            raise ValueError("Choose one supported non-Human occult identity.")
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        report = session.request("drift_status", sim_id)
        if report.get("ok") is not True:
            return session.public(report)
        _expect(expected_revision, _revision(target["revision"], report.get("data")))
        return session.public(session.request("scan_occult_drift", sim_id, occult=occult))

    @api.operation("occult_drift_accept_baseline", scope="live")
    def occult_drift_accept_baseline(sim_id: str, expected_revision: str, occult: Occult,
                                     expected_form_revision: str, label: str) -> dict:
        """Record the exact stored occult appearance as a new Drift Guard baseline."""
        if occult not in _OCCULT or occult == "HUMAN":
            raise ValueError("Choose one supported non-Human occult identity.")
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        report = session.request("drift_status", sim_id)
        if report.get("ok") is not True:
            return session.public(report)
        _expect(expected_revision, _revision(target["revision"], report.get("data")))
        result, owner = session.form_status(sim_id, _OCCULT[occult], target)
        if owner is None or result.get("stored_form_present") is not True:
            raise ValueError("The independently owned target form is unavailable.")
        _expect(expected_form_revision, owner["revision"])
        return session.public(session.request("accept_occult_baseline", sim_id, occult=occult,
                                              value=_text(label, 128, "baseline label")))

    @api.operation("occult_named_forms")
    def occult_named_forms(sim_id: str, catalog: bool = False) -> dict:
        """Inspect the Sim's named appearances or the supported life-state catalog."""
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        action = "lifestate_catalog" if _bool(catalog, "Catalog") else "lifestate_form_list"
        result = session.request(action, sim_id)
        revision = _revision(target["revision"], result.get("forms"), result.get("document_sha256"))
        return session.public({**result, "revision": revision})

    @api.operation("occult_named_capture", scope="live")
    def occult_named_capture(sim_id: str, expected_revision: str, base_form: Form,
                             expected_form_revision: str, appearance_id: str, life_state: str,
                             label: str) -> dict:
        """Capture one exact native appearance as a new named independent look."""
        from lifestate_cli import argument
        action, payload = argument(SimpleNamespace(operation="capture", sim_id=_id(sim_id),
            id=appearance_id, lifestate=_text(life_state, 64, "life state"),
            label=_text(label, 128, "appearance label"), base_form=_form(base_form)))
        session = _Session(ctx)
        _, target = session.live_expect(sim_id, expected_revision)
        capture_form = 1 if (appearance_id == "werewolf_human_cc" and base_form == 32) else base_form
        _, owner = session.form_status(sim_id, capture_form, target)
        if owner is None:
            raise ValueError("The exact native appearance owner is unavailable.")
        _expect(expected_form_revision, owner["revision"])
        return session.public(session.request(action, sim_id, value=_json(payload)))

    @api.operation("occult_named_select", scope="live")
    def occult_named_select(sim_id: str, expected_revision: str, appearance_id: str,
                            expected_appearance_sha256: str,
                            action: Literal["select", "bind", "human-look"] = "select") -> dict:
        """Select or bind an existing named look by its exact observed appearance hash."""
        from lifestate_cli import argument
        if action not in ("select", "bind", "human-look"):
            raise ValueError("Choose select, bind or the supported Human look action.")
        route, payload = argument(SimpleNamespace(operation=action, sim_id=_id(sim_id), id=appearance_id,
                                  expected_sha256=_sha(expected_appearance_sha256)))
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        result = session.request("lifestate_form_list", sim_id)
        if result.get("ok") is not True:
            return session.public(result)
        _expect(expected_revision, _revision(target["revision"], result.get("forms"), result.get("document_sha256")))
        return session.public(session.request(route, sim_id, value=_json(payload)))

    def bank_status(session, sim_id):
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("Read the returned, instanced Sim in the exact disposable household first.")
        return session.request("cas_bank_status", sim_id)

    @api.operation("cas_bank_status")
    def cas_bank_status(sim_id: str) -> dict:
        """Read the exact CAS appearance transaction and preservation hashes after returning to Live."""
        session = _Session(ctx)
        return session.public(bank_status(session, sim_id))

    @api.operation("cas_bank_prepare", scope="live")
    def cas_bank_prepare(sim_id: str, expected_pending_sha256: str, expected_raw_return_sha256: str,
            native_decisions: dict[str, Literal["accept-returned", "restore-original"]],
            named_decisions: dict[str, Literal["accept-returned", "restore-original"]] | None = None,
            hair_targets: dict[str, list[dict[str, int | str]]] | None = None) -> dict:
        """Prepare a preserved post-CAS transaction from explicit native and named form decisions."""
        from cas_bank_cli import _dispositions, _hair_targets, _named_dispositions
        pending = _sha(expected_pending_sha256)
        raw = _sha(expected_raw_return_sha256)
        dispositions = _dispositions([{"lane": lane, "action": decision}
                                       for lane, decision in native_decisions.items()])
        payload = {"expected_pending_sha256": pending, "expected_raw_return_sha256": raw,
                   "dispositions": dispositions}
        if named_decisions is not None:
            payload["named_dispositions"] = _named_dispositions(
                [{"owner_id": owner, "action": decision} for owner, decision in named_decisions.items()])
        if hair_targets is not None:
            accepted = {row["lane"] for row in dispositions if row["action"] == "accept-returned"}
            payload["hair_targets"] = _hair_targets(hair_targets, accepted)
        encoded = _json(payload)
        if len(encoded) > 3500:
            raise ValueError("This disposition set exceeds the harness transport bound.")
        session = _Session(ctx)
        current = bank_status(session, sim_id)
        if (current.get("ok") is not True or current.get("current_runtime") is not True
                or current.get("expected_pending_sha256") != pending or current.get("raw_return_sha256") != raw):
            raise ValueError("CAS transaction or raw return changed before preparation.")
        return session.public(session.request("cas_bank_prepare", sim_id, value=encoded))

    @api.operation("cas_bank_commit", scope="live")
    def cas_bank_commit(sim_id: str, expected_pending_sha256: str, expected_plan_sha256: str) -> dict:
        """Commit the exact prepared post-CAS appearance plan through its preservation guard."""
        pending = _sha(expected_pending_sha256)
        plan = _sha(expected_plan_sha256)
        session = _Session(ctx)
        current = bank_status(session, sim_id)
        if (current.get("ok") is not True or current.get("current_runtime") is not True
                or current.get("expected_pending_sha256") != pending or current.get("plan_sha256") != plan):
            raise ValueError("CAS transaction or prepared plan changed before commit.")
        payload = _json({"expected_pending_sha256": pending, "expected_plan_sha256": plan})
        return session.public(session.request("cas_bank_commit", sim_id, value=payload))

    @api.operation("studio_open", scope="live")
    def studio_open(sim_id: str, expected_revision: str,
                    tab: Literal["library", "history", "parts", "cas_history", "cas_parts"]) -> dict:
        """Open a named F11 Studio tab for the observed Live or CAS Sim."""
        if tab not in ("library", "history", "parts", "cas_history", "cas_parts"):
            raise ValueError("Choose an existing Studio tab.")
        session = _Session(ctx)
        if tab.startswith("cas_"):
            _, owner = session.cas_status(sim_id)
            if owner is None:
                raise ValueError("The selected CAS Sim and independent form are not settled.")
            _expect(expected_revision, owner["revision"])
        else:
            session.live_expect(sim_id, expected_revision)
        return session.public(session.request("test_studio_ui", test=True, value={"sim_id": sim_id, "tab": tab}))

    @api.operation("studio_status")
    def studio_status(sim_id: str, form: int) -> dict:
        """Read the exact Live Studio appearance, outfit inventory, forms and history revision."""
        session = _Session(ctx)
        result, owner = session.studio_status(sim_id, _studio_form(form))
        return session.public({**result, "revision": owner["revision"] if owner else None})

    def studio_edit(action, sim_id, form, expected_revision, fields=None, *, no_pending=True):
        session = _Session(ctx)
        current, binding = session.studio_expect(sim_id, _studio_form(form), expected_revision)
        if no_pending and current.get("pending_preview") is not None:
            raise ValueError("Apply or cancel the exact retained Studio preview first.")
        value = {**binding, **fields} if isinstance(fields, dict) else fields
        return session.public(session.studio(sim_id, form, action, value))

    def part_target(outfit_index, body_type, part_index=None):
        first = _integer(outfit_index, 0, 127, "Outfit index")
        body = _integer(body_type, 0, (1 << 32) - 1, "Body type")
        base = f"{first}:{body}"
        return base if part_index is None else f"{base}:{_integer(part_index, 0, 16383, 'Part index')}"

    @api.operation("studio_items")
    def studio_items(sim_id: str, form: int, expected_revision: str, cursor: int = 0, limit: int = 8,
                     outfit_index: int | None = None) -> dict:
        """Read a bounded page of equipped Studio parts with exact resource and outfit identities."""
        session = _Session(ctx)
        _, binding = session.studio_expect(sim_id, _studio_form(form), expected_revision)
        payload = {**binding, "runtime_pid": session.identity["pid"],
                   "cursor": _integer(cursor, 0, 16384, "Page cursor"),
                   "limit": _integer(limit, 1, 8, "Page limit"),
                   "outfit_index": None if outfit_index is None else _integer(outfit_index, 0, 127, "Outfit index")}
        return session.public(session.studio(sim_id, form, "items", payload))

    @api.operation("studio_part_inspect")
    def studio_part_inspect(sim_id: str, form: int, outfit_index: int, body_type: int,
                            part_index: int | None = None, color: bool = False) -> dict:
        """Read an equipped part's exact resource and replacement or numeric color metadata."""
        target = part_target(outfit_index, body_type, part_index)
        session = _Session(ctx)
        current, owner = session.studio_status(sim_id, _studio_form(form))
        if owner is None:
            return session.public(current)
        action = "color_inspect" if _bool(color, "Color") else "part_inspect"
        result = session.studio(sim_id, form, action, target)
        return session.public({**result, "revision": owner["revision"]})

    @api.operation("studio_part_preview", scope="live")
    def studio_part_preview(sim_id: str, form: int, expected_revision: str, destination_outfit: int,
                           source_outfit: int, body_type: int, destination_part: int | None = None,
                           source_part: int | None = None) -> dict:
        """Prepare a compatible equipped-part copy within the exact Studio form."""
        payload = {"target": part_target(destination_outfit, body_type, destination_part),
                   "source": part_target(source_outfit, body_type, source_part)}
        return studio_edit("part_preview", sim_id, form, expected_revision, payload)

    @api.operation("studio_catalog_part", scope="live")
    def studio_catalog_part(sim_id: str, form: int, expected_revision: str, outfit_index: int,
                            outfit_id: str, body_type: int, cas_part_id: str, resource_tgi: str,
                            resource_sha256: str, part_index: int | None = None,
                            apply_immediately: bool = False) -> dict:
        """Preview or immediately apply one exact verified CAS resource to the selected outfit."""
        payload = {"outfit_index": _integer(outfit_index, 0, 127, "Outfit index"),
                   "outfit_id": _id(outfit_id, "outfit ID"),
                   "body_type": _integer(body_type, 0, (1 << 32) - 1, "Body type"),
                   "cas_part_id": _id(cas_part_id, "CAS part ID"),
                   "resource_tgi": _pattern(resource_tgi, r"034AEECB:[0-9A-F]{8}:[0-9A-F]{16}", "CASP TGI"),
                   "resource_sha256": _sha(resource_sha256),
                   "part_index": None if part_index is None else _integer(part_index, 0, 16383, "Part index")}
        return studio_edit("catalog_live" if _bool(apply_immediately, "Apply immediately") else "catalog_preview",
                           sim_id, form, expected_revision, payload)

    @api.operation("studio_color_set", scope="live")
    def studio_color_set(sim_id: str, form: int, expected_revision: str, outfit_index: int, body_type: int,
                         cas_part_id: str, color_hex: str, resource_sha256: str,
                         edits: dict[Literal["hue", "saturation", "brightness", "opacity"], float],
                         part_index: int | None = None, apply_immediately: bool = False) -> dict:
        """Preview or immediately apply exact Q14 color edits within the effective CASP's slider limits."""
        if (not edits or set(edits) - {"hue", "opacity", "saturation", "brightness"}
                or any(type(value) not in (int, float) or not isfinite(value) for value in edits.values())):
            raise ValueError("Supply finite values for one or more advertised color channels.")
        payload = {"target": part_target(outfit_index, body_type, part_index),
                   "cas_part_id": _id(cas_part_id, "CAS part ID"),
                   "color_hex": _pattern(color_hex, r"[0-9A-F]{16}", "native color hex"),
                   "resource_sha256": _sha(resource_sha256), "edits": edits}
        return studio_edit("color_live" if _bool(apply_immediately, "Apply immediately") else "color_edit",
                           sim_id, form, expected_revision, payload)

    @api.operation("studio_shape_inspect")
    def studio_shape_inspect(sim_id: str, form: int) -> dict:
        """Read native face and body modifier rows with their observed values and indexes."""
        session = _Session(ctx)
        current, owner = session.studio_status(sim_id, _studio_form(form))
        if owner is None:
            return session.public(current)
        return session.public({**session.studio(sim_id, form, "shape_inspect"), "revision": owner["revision"]})

    @api.operation("studio_shape_set", scope="live")
    def studio_shape_set(sim_id: str, form: int, expected_revision: str,
                         field: Literal["facial_attributes", "physique"], group: int, index: int,
                         before: float, value: float, key: str | None = None,
                         apply_immediately: bool = False) -> dict:
        """Preview or immediately edit one existing, exactly observed body or face modifier."""
        if field not in ("facial_attributes", "physique") or not isfinite(before) or not isfinite(value):
            raise ValueError("Choose a supported shape field and finite observed and requested amounts.")
        payload = {"field": field, "group": _integer(group, 0, 5, "Modifier group"),
                   "index": _integer(index, 0, 16383, "Modifier index"),
                   "key": None if key is None else _id(key, "modifier ID"), "before": before, "value": value}
        return studio_edit("shape_live" if _bool(apply_immediately, "Apply immediately") else "shape_preview",
                           sim_id, form, expected_revision, payload)

    @api.operation("studio_shape_add", scope="live")
    def studio_shape_add(sim_id: str, form: int, expected_revision: str, group: int, value: float,
                         resource_tgi: str, resource_sha256: str, apply_immediately: bool = False) -> dict:
        """Preview or immediately apply a new slider from one exact verified SimModifier resource."""
        if not isfinite(value):
            raise ValueError("Use a finite modifier amount.")
        payload = {"group": _integer(group, 2, 5, "Modifier group"), "value": value,
                   "resource_tgi": _pattern(resource_tgi, r"C5F6763E:[0-9A-F]{8}:[0-9A-F]{16}", "SimModifier TGI"),
                   "resource_sha256": _sha(resource_sha256)}
        return studio_edit("shape_add_live" if _bool(apply_immediately, "Apply immediately") else "shape_add_preview",
                           sim_id, form, expected_revision, payload)

    @api.operation("studio_outfit_duplicate", scope="live")
    def studio_outfit_duplicate(sim_id: str, form: int, expected_revision: str,
                                source: int, category: int) -> dict:
        """Prepare a complete copy of one outfit into an existing destination category."""
        payload = {"source": _integer(source, 0, 127, "Source outfit index"),
                   "category": _integer(category, 0, (1 << 32) - 1, "Destination category")}
        return studio_edit("outfit_duplicate", sim_id, form, expected_revision, payload)

    @api.operation("studio_appearance_copy", scope="live")
    def studio_appearance_copy(sim_id: str, form: int, expected_revision: str) -> dict:
        """Copy the exact existing Sim/form into an identified Apex appearance clipboard entry."""
        session = _Session(ctx)
        current, binding = session.studio_expect(sim_id, _studio_form(form), expected_revision)
        raw_revision = current.get("transfer_revision")
        payload = None if raw_revision is None else {**binding, "transfer_revision": _sha(raw_revision)}
        return session.public(session.studio(sim_id, form, "copy_appearance", payload))

    @api.operation("studio_appearance_transfer", scope="live")
    def studio_appearance_transfer(sim_id: str, form: int, expected_revision: str, clipboard_id: str,
                                   clipboard_sha256: str, mode: TransferMode,
                                   pairs: list[TransferOutfit] | None = None,
                                   fields: list[str] | None = None, apply_immediately: bool = False) -> dict:
        """Transfer exact selected parts, categories or outfits, or compose compatible wardrobe and appearance."""
        from apex_core.appearance_transfer import TRANSFER_VERSION, validate_selection
        selection = validate_selection({"version": TRANSFER_VERSION, "mode": mode,
                                       "fields": [] if fields is None else fields,
                                       "pairs": [] if pairs is None else pairs})
        clip_id = _pattern(clipboard_id, r"[0-9a-f]{32}", "appearance clipboard ID")
        clip_sha = _sha(clipboard_sha256)
        action = "paste_live" if _bool(apply_immediately, "Apply immediately") else "paste_preview"
        session = _Session(ctx)
        current, binding = session.studio_expect(sim_id, _studio_form(form), expected_revision)
        if current.get("pending_preview") is not None:
            raise ValueError("Apply or cancel the exact retained Studio preview first.")
        payload = {**binding, "clipboard_id": clip_id, "clipboard_sha256": clip_sha,
                   "transfer_revision": _sha(current.get("transfer_revision"), "native transfer revision"),
                   "selection": selection}
        return session.public(session.studio(sim_id, form, action, payload))

    @api.operation("studio_appearance_paste", scope="live")
    def studio_appearance_paste(sim_id: str, form: int, expected_revision: str, clipboard_id: str,
            clipboard_sha256: str, fields: list[str], outfits: Literal["none", "one", "all"] = "none",
            source_outfit: int | None = None, target_outfit: int | None = None,
            body_types: list[int] | None = None, apply_immediately: bool = False) -> dict:
        """Preview or apply explicit appearance fields and outfits from an exact identified clipboard entry."""
        from apex_core.form_appearance import FIELDS
        if (len(fields) > len(FIELDS) or len(set(fields)) != len(fields) or set(fields) - set(FIELDS)
                or outfits not in ("none", "one", "all") or not fields and outfits == "none"):
            raise ValueError("Choose exact supported appearance fields and an outfit scope.")
        bodies = [] if body_types is None else body_types
        if outfits == "one":
            _integer(source_outfit, 0, 127, "Source outfit index")
            _integer(target_outfit, 0, 127, "Target outfit index")
        elif source_outfit is not None or target_outfit is not None or bodies:
            raise ValueError("Outfit indices and body types require the one-outfit scope.")
        if len(bodies) > 256 or len(set(bodies)) != len(bodies):
            raise ValueError("Use a bounded set of exact body types.")
        for body in bodies:
            _integer(body, 0, (1 << 32) - 1, "Body type")
        payload = {"clipboard_id": _pattern(clipboard_id, r"[0-9a-f]{32}", "appearance clipboard ID"),
                   "clipboard_sha256": _sha(clipboard_sha256),
                   "selection": {"fields": fields, "outfits": outfits, "source_outfit": source_outfit,
                                 "target_outfit": target_outfit, "body_types": bodies}}
        return studio_edit("paste_live" if _bool(apply_immediately, "Apply immediately") else "paste_preview",
                           sim_id, form, expected_revision, payload)

    @api.operation("studio_hair_policy", scope="live")
    def studio_hair_policy(sim_id: str, form: int, expected_revision: str, enabled: bool) -> dict:
        """Set the exact Sim's independent outfit hair and color preservation policy."""
        return studio_edit("hair_enable" if _bool(enabled) else "hair_disable",
                           sim_id, form, expected_revision)

    @api.operation("studio_werewolf_preview", scope="live")
    def studio_werewolf_preview(sim_id: str, expected_revision: str) -> dict:
        """Prepare an EA-default Werewolf appearance try-on while retaining the previous look."""
        return studio_edit("werewolf_ea_preview", sim_id, 32, expected_revision)

    @api.operation("history_checkpoint", scope="live")
    def history_checkpoint(sim_id: str, form: int, expected_revision: str, label: str) -> dict:
        """Record a named checkpoint of the exact Studio appearance and native Sim observation."""
        return studio_edit("checkpoint", sim_id, form, expected_revision, _text(label, 128, "history label"))

    @api.operation("history_record")
    def history_record(sim_id: str, form: int, expected_revision: str, node_id: str) -> dict:
        """Read a retained native record from one exact Studio history node."""
        _pattern(node_id, r"[0-9a-f]{32}", "history node ID")
        session = _Session(ctx)
        live, owner = session.studio_expect(sim_id, _studio_form(form), expected_revision)
        saved = session.studio(sim_id, form, "record", node_id)
        if (saved.get("ok") is True or saved.get("request_state") != "failed"
                or saved.get("message") != "This older checkpoint contains no full native record."
                or live.get("history_cursor") != node_id or live.get("current_form_flags") != form
                or live.get("pending_preview") is not None or live.get("appearance_source") != "Current live form"):
            return session.public(saved)
        # Compatibility with earlier publishers which attached the native
        # payload to an observation instead of embedding it inside the node.
        # Only the current cursor can be serialized this way. Never attach
        # today's SimData to an older appearance.
        current = session.request("test_all_data",sim_id,test=True)
        if current.get("ok") is not True:
            return session.public(current)
        again, bound = session.studio_expect(sim_id, form, expected_revision)
        if (owner != bound or again.get("history_cursor") != node_id or
                current.get("sim_id") != sim_id or current.get("save_guid") != owner["lane"].split(":")[0]
                or current.get("native_message_type") != "EA.Sims4.Persistence.SimData"
                or current.get("save_file_written") is not False or current.get("native_serializer_called") is not True
                or current.get("unknown_fields_retained_in_native_bytes") is not True):
            raise ValueError("The current Sim or native history changed. No record was attached.")
        return session.public(dict(current,history_node=node_id, history_lane=owner["lane"],
                                   record_source="current-owner-readback",evidence_only=True))

    @api.operation("history_preview", scope="live")
    def history_preview(sim_id: str, form: int, expected_revision: str,
                        direction: Literal["undo", "redo", "jump"],
                        node_id: str | None = None) -> dict:
        """Prepare an undo, redo or exact history-node restore for explicit review."""
        if direction not in ("undo", "redo", "jump"):
            raise ValueError("Choose undo, redo or jump.")
        if direction == "undo" and node_id is not None or direction == "jump" and node_id is None:
            raise ValueError("Jump requires one exact history node. Undo follows the selected parent.")
        if node_id is not None:
            _pattern(node_id, r"[0-9a-f]{32}", "history node ID")
        return studio_edit(direction, sim_id, form, expected_revision, node_id)

    @api.operation("history_resolve_preview", scope="live")
    def history_resolve_preview(sim_id: str, form: int, expected_revision: str,
                                preview_id: str, apply: bool) -> dict:
        """Apply or cancel the exact outstanding Studio appearance preview."""
        _pattern(preview_id, r"[0-9a-f]{32}", "Studio preview ID")
        action = "apply" if _bool(apply, "Apply") else "cancel"
        session = _Session(ctx)
        current, _ = session.studio_expect(sim_id, _studio_form(form), expected_revision)
        if current.get("pending_preview") != preview_id:
            raise ValueError("The retained preview identity changed.")
        return session.public(session.studio(sim_id, form, action, preview_id))

    @api.operation("history_recovery")
    def history_recovery(sim_id: str, form: int) -> dict:
        """Inspect retained interrupted Studio records and legacy recovery evidence."""
        session = _Session(ctx)
        _, target = session.live_status(sim_id)
        if target is None:
            raise ValueError("An instanced Sim in the disposable household is required.")
        return session.public(session.studio(sim_id, _studio_form(form), "recovery_inspect"))
