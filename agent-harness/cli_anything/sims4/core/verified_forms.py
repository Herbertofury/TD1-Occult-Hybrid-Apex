"""Read-only canonical appearance exports from admitted private checkpoint copies.

Never invokes a game receiver, repairs a bank, synthesizes SimData, or imports
an older checkpoint into an active owner/draft. The host serializes file output
with canonical_export; transport JSON formatting is not a source authority.
"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from .mods import _binary
from .live import _revision
from .occult_owners import _summary
from ..utils.sims4_backend import Context, plain, strict_json

SCHEMA = "apex-verified-forms/1"
FORMS = {"1": "Human", "2": "Alien", "4": "Vampire", "8": "Mermaid",
         "16": "Spellcaster", "32": "Werewolf", "64": "Fairy"}
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[1-9][0-9]{0,19}\Z")
_SOURCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
_INPUTS = {"bank", "seals", "marker", "slot", "owners", "owner_capture"}
_INVARIANTS = {"identity_equal", "target_identifiers_equal", "selected_sim_reference_equal",
               "tracker_reference_equal", "stored_owner_references_equal", "live_context_equal",
               "direct_membership_complete", "direct_membership_equal", "stored_appearances_equal",
               "active_appearance_equal", "native_owner_context_equal"}


def canonical_export(value: dict) -> bytes:
    """Exact UTF-8/ASCII bytes for Rust RawValue hashing; no trailing newline."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("ascii")


def _hash(value) -> str:
    return hashlib.sha256(canonical_export(value)).hexdigest()


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _id(value):
    _need(type(value) is str and _ID.fullmatch(value) and int(value) < 1 << 64, "Use exact canonical target IDs.")
    return value


def _native_id(value):
    _need(type(value) is str, "Native index omitted an exact ID.")
    try:
        if value.startswith("0x"):
            _need(re.fullmatch(r"0x[0-9a-f]{16}", value), "Native ID has an unknown encoding.")
            number = int(value, 16)
        else:
            return _id(value)
    except ValueError as error:
        raise ValueError("Native index returned an invalid ID.") from error
    return _id(str(number))


def _input(root: Path, spec: dict, maximum: int, body=True):
    _need(type(spec) is dict and set(spec) == {"path", "sha256"}
          and type(spec["path"]) is str and type(spec["sha256"]) is str
          and _SHA.fullmatch(spec["sha256"]), "Each offline source needs a trusted relative path and SHA-256.")
    relative = PurePosixPath(spec["path"])
    _need(relative.parts and not relative.is_absolute() and all(p not in (".", "..") for p in relative.parts)
          and "\\" not in spec["path"] and ":" not in spec["path"], "Offline source escapes the approved evidence tree.")
    path = root.joinpath(*relative.parts)
    raw = bytearray() if body else None
    digest = hashlib.sha256()
    with _binary(path) as (stream, identity):
        _need(0 < identity[2] <= maximum, "Offline source exceeds its admitted byte bound.")
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
            if raw is not None:
                raw.extend(block)
    _need(digest.hexdigest() == spec["sha256"], "An admitted checkpoint source changed.")
    return path, bytes(raw) if raw is not None else None


def _json(raw):
    result = strict_json(raw)
    _need(type(result) is dict, "Offline evidence must be an object.")
    return result


def _blob(typed, appearance) -> dict:
    _need(type(typed) is dict and typed.get("kind") in ("bytes", "protobuf"), "A complete raw outfit/genetics payload is required.")
    value = appearance.decode(typed)
    raw = value[1] if typed["kind"] == "protobuf" else value
    _need(type(raw) is bytes and base64.b64encode(raw).decode("ascii") == typed["value"], "Raw appearance bytes are not canonically encoded.")
    return {"base64": typed["value"], "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw), "kind": typed["kind"]}


def _offline_types(value, depth=0):
    _need(depth <= 32, "Offline typed data exceeds its nesting bound.")
    if isinstance(value, dict):
        # Original decode uses sims4.resources.Key for this runtime object.
        # Fail closed rather than loading game code or fabricating that class.
        _need(value.get("kind") != "resourcekey", "Runtime resource objects need separate offline qualification.")
        for child in value.values():
            _offline_types(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _offline_types(child, depth + 1)


def _wrapper_values(fields):
    for name in ("current_occult_types", "occult_types", "flags", "gender", "age", "species"):
        item = fields[name]
        value = item.get("value")
        _need(set(item) == {"query", "value"} and type(value) is str
              and re.fullmatch(r"0|[1-9][0-9]{0,19}", value) and int(value) < 1 << 64,
              "Native wrapper context omitted an exact unsigned flag value.")
    traits = fields["base_trait_ids"]
    _need(set(traits) == {"query", "values"} and type(traits.get("values")) is list
          and len(traits["values"]) <= 16384, "Native wrapper trait context is incomplete.")
    for value in traits["values"]:
        _id(value)


def _export(ctx: Context, source_id: str, sim_id: str, household_id: str, save_guid: str, slot_id: int) -> dict:
    from apex_core import form_bank_seal as seal, form_appearance as appearance
    import save_household

    ctx.revalidate()
    _need(all(getattr(ctx, key, None) is None for key in ("state", "profile", "original", "game", "tray", "pairing")),
          "Use a dedicated offline binding without active game/profile authority.")
    _need(type(source_id) is str and _SOURCE.fullmatch(source_id), "Select one admitted offline source ID.")
    for value in (sim_id, household_id, save_guid):
        _id(value)
    _need(type(slot_id) is int and 0 < slot_id < 0xffffffff, "Use an exact native slot ID.")
    policy = ctx.pins.get("verified_forms")
    _need(type(policy) is dict and type(policy.get("schema")) is int and policy["schema"] == 1
          and type(policy.get("sources")) is dict and source_id in policy["sources"], "The offline source is not approved in this binding.")
    spec = policy["sources"][source_id]
    _need(type(spec) is dict and set(spec) == _INPUTS | {"profile_identity_sha256"}
          and type(spec["profile_identity_sha256"]) is str and _SHA.fullmatch(spec["profile_identity_sha256"]),
          "Incomplete marker-bound offline source pins.")
    root = plain(ctx.apex / ".local/evidence", directory=True)
    snapshots, paths = {}, {}
    for role in sorted(_INPUTS):
        path, raw = _input(root, spec[role], 256 * 1024 * 1024 if role == "slot" else seal.MAX_BYTES, role != "slot")
        paths[role] = path
        if raw is not None:
            snapshots[role] = _json(raw)
    key = save_guid + ":" + sim_id
    store = seal._store(paths["seals"])
    _need(store == snapshots["seals"], "Seal source changed during original-loader verification.")
    row = store["records"].get(key)
    _need(type(row) is dict and row.get("state") == "sealed" and row.get("sealed") is True,
          "Only an exact completed native save seal can supply this source.")
    marker = snapshots["marker"]
    identity = row.get("identity")
    _need(type(identity) is dict and type(identity.get("profile")) is str
          and hashlib.sha256(identity["profile"].encode("utf-8")).hexdigest() == spec["profile_identity_sha256"]
          and marker.get("disposable") is True and marker.get("validation_safety") is True
          and seal._uuid(marker.get("token")) and marker["token"] == identity.get("test_token"),
          "The retained marker is not the sealed source identity.")
    seal._seal_owner_authority(identity, key, paths["seals"], row)
    target = row.get("target")
    expected = dict(sim_id=sim_id, household_id=household_id, save_guid=save_guid, slot_id=slot_id)
    _need(type(target) is dict and all(target.get(k) == v for k, v in expected.items())
          and row.get("file_sha256") == spec["slot"]["sha256"]
          and row.get("after_file", {}).get("sha256") == spec["slot"]["sha256"],
          "The seal does not bind this exact native slot and selected owner.")
    _offline_types(row.get("appearances"))
    _offline_types(snapshots["bank"].get("records", {}).get(key, {}).get("bank"))
    bank = seal._record(paths["bank"], key)
    _need(snapshots["bank"].get("records", {}).get(key) == bank
          and seal._hash(bank) == row.get("bank_record_sha256")
          and bank.get("bank") == row.get("appearances") and set(row["appearances"]) == set(FORMS),
          "The bank has newer, missing or different data; no older seal fallback is permitted.")
    _need(set(row.get("native_before", {}).get("stored", {})) == set(FORMS), "Seal omitted a native owner preimage.")

    paired = snapshots["owners"]
    capture = snapshots["owner_capture"]
    _need(paired.get("ok") is True and paired.get("state") == "completed"
          and paired.get("operation") == "occult_owners_native" and type(paired.get("result")) is dict,
          "A completed native owner capture envelope is required.")
    summary = paired["result"]
    _need(capture.get("schema") == "sims4/occult-owners-1" and capture.get("ok") is True
          and capture.get("capture_mode") == "native-one-request" and capture.get("fallback_used") is False
          and capture.get("game_mutations_submitted") is False and not capture.get("errors")
          and summary.get("capture_sha256") == spec["owner_capture"]["sha256"]
          and all(summary.get(k) == v for k, v in _summary(capture).items())
          and capture.get("target") == {k: expected[k] for k in ("sim_id", "household_id", "save_guid")},
          "The supplemental capture is not bound to the exact retained target.")
    stability = capture.get("stability", {})
    packet = dict(capture.get("native_evidence", {}), before=capture.get("raw_before"),
                  after=capture.get("raw_after"), forms=capture.get("raw_forms"))
    _need(all(stability.get(k) is True for k in ("observed_boundaries_equal", "ending_runtime_identity_verified", "single_game_thread_action", "require_paused"))
          and stability.get("event_loop_yielded") is False and stability.get("atomic") is False
          and not capture.get("shared_wrapper_ids") and not capture.get("unsupported_form_flags")
          and _revision(packet) == capture.get("native_result_sha256"),
          "Complete stable native owner evidence is unavailable.")
    _need(packet.get("protocol") == "apex/native-owner-inventory-1" and packet.get("ok") is True
          and packet.get("identity_before") == packet.get("identity_after")
          and packet.get("identity_before", {}).get("test_token") == marker["token"]
          and all(packet.get(k) is False for k in ("appearance_mutated", "bank_read", "form_created", "save_requested", "game_mutations_submitted", "event_loop_yielded", "atomic"))
          and packet.get("single_game_thread_action") is True and packet.get("game_thread_verified") is True
          and type(packet.get("invariants")) is dict and _INVARIANTS <= set(packet["invariants"])
          and all(v is True for v in packet["invariants"].values()),
          "Native owner observation has missing identity or read-only invariants.")
    _need(all(type(packet.get(k)) is dict and packet[k].get("save_slot") == slot_id
              and packet[k].get("save_guid") == save_guid and packet[k].get("household_id") == household_id
              and type(packet[k].get("clock_speed")) is int and packet[k]["clock_speed"] == 0 for k in ("before", "after")),
          "Native owner observation belongs to another slot or unpaused capture.")

    # Only fixed read operations on the pinned first-party offline save parser.
    native = ctx.native("save_editor", "inspect", paths["slot"])
    _need(native.get("revision") == spec["slot"]["sha256"] and _native_id(native.get("slot", {}).get("id")) == str(slot_id),
          "Native slot index disagrees with the sealed file.")
    households = [h for h in native.get("households", []) if _native_id(h.get("id")) == household_id]
    sims = [s for s in native.get("sims", []) if _native_id(s.get("id")) == sim_id]
    _need(len(households) == len(sims) == 1 and _native_id(sims[0].get("household_id")) == household_id
          and sim_id in {_native_id(s) for s in households[0].get("sim_ids", [])}, "Native household/Sim selection differs from the seal.")
    independent = save_household.read(paths["slot"], spec["slot"]["sha256"], household_id, sim_id)
    _need(independent.get("file_sha256") == spec["slot"]["sha256"]
          and independent.get("save_guid") == save_guid and independent.get("slot_id") == slot_id
          and independent.get("household", {}).get("id") == household_id
          and independent.get("sim", {}).get("id") == sim_id
          and independent.get("selected_membership_verified") is True
          and independent.get("sim_record_sha256") == sims[0].get("revision")
          and independent.get("save_file_written") is False and independent.get("game_modules_executed") is False,
          "Independent native DBPF identity or selected Sim bytes disagree with the sealed source.")
    disk = ctx.native("save_editor", "sim", paths["slot"], sim_id)
    _need(_native_id(disk.get("sim", {}).get("id")) == sim_id
          and disk["sim"].get("revision") == sims[0].get("revision"), "Native appearance inspection changed the selected record.")
    disk_flags = []
    for form in disk.get("occult_forms", []):
        selector = form.get("selector", {})
        _need(selector.get("kind") == "occult" and type(selector.get("occult_type")) is int,
              "Native stored form selector is incomplete.")
        disk_flags.append(str(selector["occult_type"]))
    _need(len(disk_flags) == len(set(disk_flags)) and set(disk_flags) <= set(FORMS),
          "Native slot has ambiguous or unmodeled wrappers; no canonical owner is substituted.")

    forms = {}
    for flag, name in FORMS.items():
        typed = row["appearances"][flag]
        _need(set(typed) == set((*appearance.FIELDS, "__outfits__")), "Canonical source omitted a declared native appearance field.")
        fingerprint = appearance.fingerprint(typed)
        original = row["native_before"]["stored"][flag]["fields"]
        _offline_types(original)
        observed = capture.get("forms", {}).get(flag, {})
        _need(appearance.fingerprint(original) == fingerprint and observed.get("stored_form_present") is True
              and observed.get("query") == "returned-value"
              and all(observed.get("appearance", {}).get(k) == fingerprint[k] for k in ("appearance_sha256", "field_sha256", "readable_fields")),
              "Canonical forms differ from their sealed or paired native preimages.")
        context = observed.get("native_owner_context", {})
        fields = context.get("fields", {})
        raw_form = packet.get("forms", {}).get(flag, {})
        _need(context.get("ending_boundary_rechecked") is True and context.get("ending_context_equal") is True
              and set(fields) == {"current_occult_types", "occult_types", "flags", "gender", "age", "species", "base_trait_ids"}
              and context.get("field_sha256") == {k: _revision(v) for k, v in fields.items()}
              and all(fields[k].get("query") == "returned-value" for k in fields)
              and fields["current_occult_types"].get("value") == flag
              and raw_form.get("native_owner_context") == fields
              and packet.get("native_owner_context_after", {}).get(flag) == fields
              and raw_form.get("native_owner_context_write_authority") is False,
              "Complete directly observed wrapper flags are unavailable or changed.")
        _wrapper_values(fields)
        for boundary in ("before", "after"):
            owners = packet[boundary].get("sim", {}).get("form_appearances")
            _need(type(owners) is list and len(owners) == len(FORMS), "Native boundary omitted a canonical owner.")
            selected = [item for item in owners if type(item) is dict and item.get("flags") == int(flag)]
            _need(len(selected) == 1, "Native boundary owner flags are ambiguous.")
            raw_appearance = selected[0].get("appearance", {})
            _offline_types(raw_appearance.get("typed_payload"))
            raw_fingerprint = appearance.fingerprint(raw_appearance.get("typed_payload"))
            _need(raw_fingerprint == fingerprint
                  and all(raw_appearance.get(k) == fingerprint[k] for k in ("appearance_sha256", "field_sha256", "readable_fields")),
                  "Native boundary bytes do not match the canonical appearance fingerprints.")
        forms[flag] = dict(name=name, typed_payload=typed, raw_payload_sha256=_hash(typed),
            raw_typed_sha256={k: _hash(v) for k, v in typed.items()},
            appearance_sha256=fingerprint["appearance_sha256"], field_sha256=fingerprint["field_sha256"],
            raw_outfits=_blob(typed["__outfits__"], appearance), raw_genetics=_blob(typed["genetic_data"], appearance),
            wrapper_flags=context, native_saved_wrapper_present=flag in disk_flags)
    # Every source is independently rehashed after the native reads/CPU work.
    for role in sorted(_INPUTS):
        _input(root, spec[role], 256 * 1024 * 1024 if role == "slot" else seal.MAX_BYTES, False)
    ctx.revalidate()
    proof = dict(expected, save_sha256=spec["slot"]["sha256"], save_guid_source="native_dbpf_and_sealed_target",
        native_save_guid_verified=True, marker_bound=True, seal_digest_verified=True,
        save_resource_sha256=independent.get("resource_sha256"), disk_sim_record_sha256=independent["sim_record_sha256"],
        native_selected_household_is_active=independent.get("selected_household_is_active"),
        seal_sha256=row["seal_sha256"], bank_record_sha256=row["bank_record_sha256"], contract_sha256=seal.CONTRACT,
        input_sha256={k: spec[k]["sha256"] for k in sorted(_INPUTS)},
        disk_stored_form_flags=sorted(disk_flags, key=int),
        disk_missing_canonical_flags=sorted(set(FORMS)-set(disk_flags), key=int),
        native_parser_sha256=ctx.pins.get("save_editor"))
    result = dict(schema=SCHEMA, source_proof=proof, forms=forms, form_count=len(forms),
        active_canonical_form=str(row["native_before"]["active_form"]),
        restore_authority=False, edit_authority=False, active_override_authority=False,
        native_simdata_synthesized=False, current_runtime_verified=False,
        serialization="canonical ASCII JSON, sorted keys, separators comma/colon, finite numbers, no trailing newline",
        known_omissions=["Canonical readable appearance data is not complete standalone SimData or gameplay state.",
            "Unknown outfit/genetic wire bytes are retained verbatim; unexposed native fields are not invented.",
            "Supplemental wrapper flags bind stable captured appearance fingerprints, not current runtime ownership.",
            "Native save GUID and selection use independent DBPF metadata; this does not verify a current runtime.",
            "This offline source may never replace a newer active owner or draft. No restore/edit/game action is granted."])
    result["revision"] = _hash(result)
    return result


def register(api, ctx: Context):
    @api.operation("verified_forms_export")
    def verified_forms_export(source_id: str, sim_id: str, household_id: str, save_guid: str, slot_id: int) -> dict:
        """Verify/export seven sealed canonical appearances from pinned offline copies, with no runtime/write authority."""
        try:
            return _export(ctx, source_id, sim_id, household_id, save_guid, slot_id)
        except (KeyError, TypeError, IndexError, AttributeError, RecursionError) as error:
            raise ValueError("Offline checkpoint schema is incomplete or inconsistent.") from error
        except OSError as error:
            raise ValueError("An admitted offline checkpoint source is unavailable.") from error
