"""Shared parameter semantics for the SDK, CLI, MCP and OpenAPI descriptions."""
from __future__ import annotations

from typing import Any, Literal, get_args, get_origin

FIELDS = {
    "confirm_ea": "Acknowledge only the exact pending EA Sims launch notice. Never automate Windows approval.",
    "jobs": "Ordered jobs with unique id, seat, operation, arguments, optional after IDs and explicit execute_write for changes.",
    "parallelism": "Maximum independent tasks. Seatweave also enforces available local capacity.",
    "expect": "Exact new label to verify after input. Empty reports delivery only.",
    "button": "Game-window button for this action. No host cursor movement.",
    "duration_ms": "Length of the gesture in milliseconds, from 40 through 500.",
    "to_x": "Destination horizontal pixel within the verified game viewport.",
    "to_y": "Destination vertical pixel within the verified game viewport.",
    "world_revision": "Current save, household and zone revision from world_status.",
    "target_kind": "A Sim, an object on the active lot or an owned inventory item.",
    "affordance_id": "Exact interaction ID returned for the selected actor and target.",
    "object_id": "Full native object ID from the loaded zone.",
    "interaction_id": "Pending native interaction ID on the selected actor.",
    "target_id": "Native ID of the observed Sim, object or inventory item.",
    "dispatch_id": "Unique 8–96 character request ID. Reuse only with identical arguments.",
    "execute_write": "False validates only. True submits once under the bound grant.",
    "id": "The dispatch ID returned by a previous operation.",
    "project": "One native project folder name in the configured workspace.",
    "seat": "Independent project selection name. The default seat is 'default'.",
    "branch": "Exact child project name from project_history.",
    "generation": "Current project_history generation. A new seat starts at zero.",
    "group_key": "SHA-256 group key returned for a complete household.",
    "output": "New, unused workspace name. Save outputs end in .save.",
    "profile": "Profile binding: disposable test layout or protected original.",
    "right_profile": "Second bound profile. Empty uses the first profile.",
    "query": "Name or identifier to match. Empty lists all available matches.",
    "path": "Relative path within the selected, configured input folder.",
    "save": "Save filename, including the .save or backup suffix.",
    "sim_id": "Exact Sim ID from the selected context. Preserve all digits.",
    "target_sim_id": "Destination Sim's full decimal identifier.",
    "household_id": "Current household ID as an unsigned decimal string.",
    "save_guid": "Native save lineage identifier, as decimal text.",
    "slot_name": "Exact in-game name of the existing test save.",
    "slot_id": "Existing normal save slot number. Excludes autosave.",
    "pid": "Process ID from the current verified game_status result.",
    "proof_id": "32-character evidence ID from the preceding operation.",
    "sim_revision": "SHA-256 of this Sim's original serialized message.",
    "revision": "Exact revision from the matching native read.",
    "expected_revision": "Revision returned for this target immediately before the change.",
    "request_id": "Native request UUID from a prior action. Do not submit again.",
    "review": "Digest of the exact reviewed Live tone trial.",
    "after": "New 16-digit hexadecimal packed shift.",
    "before": "Prior 16-digit hexadecimal shift or the explicit absent marker.",
    "materialize_missing": "Allow creation of a missing shift array with neutral values for other slots.",
    "source_slot": "Origin slot key from project_slots.",
    "target_slot": "Destination slot key with matching body type.",
    "slot": "Immutable slot key, including Sim, form, outfit and part identity.",
    "replacement": "New native identifier or packed value as full hexadecimal text.",
    "expected_part": "Existing CAS part ID in the exact target slot.",
    "expected_value": "Current wire value. Null denotes an absent optional field.",
    "outfit_id": "Native outfit identifier from the chosen form. Preserve all digits.",
    "form_index": "Stored occult lane index, or -1 for base. Project listings also accept -2 for all.",
    "form": "Native form bit from the chosen Sim's observation.",
    "occult_type": "Observed native occult type for the selected lane.",
    "outfit_index": "Zero-based outfit index within the selected context.",
    "part_index": "Zero-based position of the part in the native outfit.",
    "body_type": "Native part category number. Use the observed value.",
    "body_types": "Native part category numbers to include.",
    "image": "Bound native capture path, paired with its original report.",
    "report": "Private source report for the supplied native capture.",
    "recipe": "Name returned by preview_recipes.",
    "evidence": "Relative path to matching Sim, camera and render-state evidence.",
    "baseline": "Earlier preview bundle ID for this project.",
    "candidate": "Newer preview bundle ID for this project.",
    "profile_frames": "Number of native frames to record during profiling.",
    "include_profile_mods": "Include the selected local Mods source during preview.",
    "threshold": "Per-channel pixel tolerance, from 0 through 255.",
    "timeout": "Maximum wait in seconds. Timeout does not authorize replay.",
    "offset": "Zero-based position of the first row to return.",
    "count": "Maximum number of rows in this page.",
    "cursor": "Continuation position from the previous result.",
    "limit": "Maximum records to return for this request.",
    "per_family": "Maximum matches returned per creator or mod family.",
    "file_limit": "Number of package identities to inspect in this window.",
    "file_offset": "Zero-based package offset, or the previous continuation.",
    "discard_unsaved": "True explicitly discards unsaved changes in the matched test household.",
    "panel": "Exact native CAS panel identifier from cas_panels.",
    "owner_id": "Stable form owner from the current CAS observation.",
    "data_id": "Exact current catalog data identifier, preserved as text.",
    "tgi": "Native hexadecimal resource type, group and instance key.",
    "resource_tgi": "Exact type, group and instance of the native resource.",
    "settle_ticks": "Number of simulation ticks for return observation.",
    "world": "World name exactly as shown on the map.",
    "direction": "Which way to apply the requested change.",
    "action": "Action identifier from the preceding observation.",
    "overlay": "Include F11 in the captured frame.",
    "visible": "True shows F11. False hides it.",
    "columns": "Requested number of catalog columns.",
    "x": "Horizontal position in the operation's coordinate space.",
    "y": "Vertical position in the operation's coordinate space.",
    "expected_save_sha256": "Digest of the current slot file, from save_browse.",
}


def describe(op: str, name: str, annotation: Any) -> str:
    if op == "save_compare" and name in ("before", "after"):
        return "Source save filename." if name == "before" else "Second save filename."
    if name in FIELDS:
        return FIELDS[name]
    if name.endswith("sha256"):
        return "Exact SHA-256 hex digest of " + name.removesuffix("_sha256").replace("_", " ") + "."
    if get_origin(annotation) is Literal:
        return "Choose one of " + ", ".join(map(str, get_args(annotation))) + "."
    if name.endswith("_id"):
        return "Exact " + name.replace("_", " ") + " from the current selection."
    if name.endswith("_index") or name == "index":
        return "Zero-based " + name.replace("_", " ") + " in the current result."
    if name.startswith("expected_"):
        return "Current " + name[9:].replace("_", " ") + " from the preceding inspection."
    if annotation is bool:
        return "Set to true to enable " + name.replace("_", " ") + " for this operation."
    return name.replace("_", " ").capitalize() + " for " + op.replace("_", " ") + "."
