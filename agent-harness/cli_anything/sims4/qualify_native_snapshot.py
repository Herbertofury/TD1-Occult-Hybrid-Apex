"""Decode a completed one-action owner capture into the forms qualification view."""
from __future__ import annotations

from hashlib import sha256 as _hash
from pathlib import Path
import re

from . import qualify as q, qualify_forms as forms
from .core import occult_owners
from .core.live import _Session, _revision
from .utils.sims4_backend import plain, strict_json


_MAX_CAPTURE = 16 * 1024 * 1024
_INVARIANTS = {
    "identity_equal", "selected_sim_reference_equal", "target_identifiers_equal",
    "tracker_reference_equal", "stored_owner_references_equal", "live_context_equal",
    "direct_membership_equal", "direct_membership_complete", "active_appearance_equal",
    "stored_appearances_equal", "native_owner_context_equal",
}


def _require(condition, message):
    q.require(condition, "forms_native_capture_unverified", message)


class _OfflineBinding:
    # Both methods are pure projections. No _Session is opened by the decoder.
    live_binding = _Session.live_binding
    public = _Session.public

    def __init__(self, generation, identity):
        self.generation = generation
        self.private = tuple(value for key in ("test_token", "profile")
                             if isinstance(value := identity.get(key), str) and value)


def _load(receipt, directory, logical, runtime):
    _require(receipt.get("protocol") == "sims4/1"
             and receipt.get("operation") == "occult_owners_native"
             and receipt.get("ok") is True and receipt.get("state") == "completed",
             "A completed native owner inventory receipt is required.")
    result = receipt["result"]
    ident, digest = result["capture_id"], result["capture_sha256"]
    _require(isinstance(ident, str) and re.fullmatch(r"[a-f0-9]{32}", ident)
             and forms.sha256(digest) and result.get("local_capture_written") is True,
             "The one-action receipt has no exact retained capture pin.")
    path = plain(plain(Path(directory), directory=True) / (ident + ".json"))
    with path.open("rb") as stream:
        raw = stream.read(_MAX_CAPTURE + 1)
    _require(len(raw) <= _MAX_CAPTURE and _hash(raw).hexdigest() == digest,
             "The bounded retained native capture differs from its receipt.")
    capture = strict_json(raw)
    _require(capture.get("schema") == "sims4/occult-owners-1"
             and capture.get("capture_id") == ident and capture.get("ok") is True
             and capture.get("target") == logical and capture.get("runtime") == runtime
             and type(runtime.get("pid")) is int and runtime["pid"] > 0
             and forms.sha256(runtime.get("script_sha256")) and forms.sha256(runtime.get("generation"))
             and capture.get("capture_mode") == "native-one-request"
             and capture.get("fallback_used") is False and type(capture.get("read_count")) is int
             and capture["read_count"] == 1 and capture.get("game_mutations_submitted") is False
             and capture.get("errors") == [] and capture.get("unsupported_form_flags") == []
             and capture.get("shared_wrapper_ids") == {},
             "The retained capture is incomplete, aliased, or belongs to a different runtime or Sim.")
    _require(all(result.get(key) == value for key, value in occult_owners._summary(capture).items())
             and result.get("game_mutations_submitted") is False,
             "The native inventory summary contradicts the exact retained capture.")
    return capture


def _binding(capture, logical):
    stability, native = capture["stability"], capture["native_evidence"]
    _require(stability.get("observed_boundaries_equal") is True
             and stability.get("ending_runtime_identity_verified") is True
             and stability.get("require_paused") is True and stability.get("atomic") is False
             and stability.get("single_game_thread_action") is True
             and stability.get("event_loop_yielded") is False,
             "The capture lacks completed, paused, one-action boundary proof.")
    identity = native["identity_before"]
    native_id = native.get("request_id")
    _require(native.get("protocol") == "apex/native-owner-inventory-1"
             and native.get("target") == logical and native.get("ok") is True
             and native.get("request_state") == "completed" and isinstance(native_id, str)
             and re.fullmatch(r"[a-f0-9]{32}", native_id) and native_id == capture["native_request_id"]
             and native.get("game_thread_verified") is True and native.get("single_game_thread_action") is True
             and native.get("event_loop_yielded") is False and native.get("atomic") is False
             and re.fullmatch(r"[1-9][0-9]{0,19}", str(native.get("game_thread_ident_before", "")))
             and native.get("game_thread_ident_before") == native.get("game_thread_ident_after")
             and identity == native.get("identity_after")
             and all(identity.get(key) == capture["runtime"][key] for key in ("pid", "script_sha256"))
             and all(native.get(key) is False for key in (
                 "bank_read", "form_created", "appearance_mutated", "save_requested", "game_mutations_submitted"))
             and set(native["invariants"]) == _INVARIANTS
             and all(value is True for value in native["invariants"].values()),
             "The original game-thread receipt omitted an identity, invariant, or no-write check.")
    packet = dict(native, before=capture["raw_before"], after=capture["raw_after"], forms=capture["raw_forms"])
    _require(_revision(packet) == capture["native_result_sha256"],
             "The retained game-thread response does not match its recorded content revision.")
    return _OfflineBinding(capture["runtime"]["generation"], identity)


def _decode(receipt, capture_directory, target, sim_id, runtime):
    logical = dict(sim_id=sim_id, household_id=target["household_id"], save_guid=target["save_guid"])
    capture = _load(receipt, capture_directory, logical, runtime)
    session = _binding(capture, logical)
    before, after, native = capture["raw_before"], capture["raw_after"], capture["native_evidence"]
    owner, first = occult_owners._boundary(session, before, sim_id, True)
    last_owner, last = occult_owners._boundary(session, after, sim_id, True)
    _require(first == capture["before_boundary"] and first == last == capture["after_boundary"]
             and owner == last_owner and owner["revision"] == capture["stability"]["begin_owner_revision"]
             == capture["stability"]["end_owner_revision"],
             "Native capture boundaries or their Live status revisions differ.")

    sim = dict(before["sim"])
    active = sim.pop("full_appearance")
    stored = {str(row["flags"]): row for row in sim.pop("form_appearances")}
    status = session.public(dict(before, sim=sim, owner=owner, revision=owner["revision"],
                                 request_id=native["request_id"], request_state=native["request_state"]))
    forms.check_context(status, target, sim_id=sim_id)
    current = sim["current_form"]
    members = {row["flags"] for row in sim["membership"]}
    support = set(forms.KINDS.values())
    direct = occult_owners._membership(native["direct_membership"])
    _require(direct == occult_owners._membership(native["direct_membership_after"])
             == capture["membership"]["direct"] and direct["complete"] is True
             and capture["membership"].get("consistent_across_reads") is True
             and set(direct["present_flags"]) == members and current in support
             and set(capture["forms"]) == set(capture["raw_forms"]) == set(map(str, support)),
             "The active form or the direct and projected form memberships differ.")

    descriptors = {}
    for flag in forms.KINDS.values():
        key = str(flag)
        row = dict(capture["raw_forms"][key])
        reference, active_ref = row.pop("appearance_ref", None), row.pop("active_live_ref", None)
        is_current = flag == current
        _require(active_ref == ("active-live" if is_current else None),
                 "The native form refers to a different active appearance.")
        if key in stored:
            _require(reference == "stored/" + key and row.get("stored_form_present") is True
                     and row.get("native_wrapper_id") == stored[key]["sim_id"],
                     "The native form refers to a different stored appearance.")
            appearance = stored[key]["appearance"]
        elif is_current:
            _require(reference == "active-live" and row.get("stored_form_present") is False
                     and row.get("native_wrapper_id") == sim_id,
                     "A Live-only form does not identify the exact active Sim.")
            appearance = active
        else:
            _require(reference is None and row.get("stored_form_present") is False,
                     "A missing native form unexpectedly refers to appearance data.")
            appearance = None
        row.update(appearance=appearance, active_live_appearance=active if is_current else None,
                   live_context=before, native_membership=native["direct_membership"])
        form_owner = None
        if row.get("ok") is True:
            fields = dict(native_wrapper_id=row["native_wrapper_id"], appearance_sha256=appearance["appearance_sha256"],
                          form=flag)
            if is_current:
                fields["active_appearance_sha256"] = active["appearance_sha256"]
            form_owner = dict(fields, revision=_revision(owner["revision"], fields))
        summary = occult_owners._form(session, row, form_owner, flag, sim_id, first, logical)
        _require(all(capture["forms"][key].get(name) == summary.get(name)
                     for name in ("flags", "source", "stored_form_present", "query", "native_wrapper_id",
                                  "appearance", "revision", "content_revision")),
                 "The native form identity, appearance, or sim_native_form revision contradicts its summary.")
        # native_descriptor performs the legacy view validation without requiring
        # the native backend to submit a separate per-form request.
        row["owner"] = form_owner
        descriptors[flag] = forms.native_descriptor(
            dict(ok=row["ok"], state=native["request_state"], result=session.public(row)),
            target, sim_id, flag, current, members,
        )
    return status, descriptors, members


def decode_snapshots(receipt, capture_directory, target, sim_id, *, expected_runtime):
    """Return the existing (status, form descriptors, memberships) snapshot.

    Pass the inner verified occult_owners_native receipt, the absolute retained
    occult-owners directory, and the independently admitted runtime identity
    (pid, script_sha256, generation). The returned request UUID belongs to the
    native census. No per-form or sim_status requests are issued.
    """
    try:
        return _decode(receipt, capture_directory, target, sim_id, expected_runtime)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as error:
        raise q.Blocked("forms_native_capture_unverified",
                        "Retained native snapshot bytes or required fields are unavailable.") from error
