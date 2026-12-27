"""Read-only direct native owner census and retained, cross-runtime comparisons."""
from __future__ import annotations

import json
from pathlib import Path
import re
from datetime import datetime, timezone
from uuid import uuid4

from .live import _Session, _id, _pattern, _revision
from ..utils.sims4_backend import plain, checksum, strict_json

FORMS={1:"Human",2:"Alien",4:"Vampire",8:"Mermaid",16:"Spellcaster",32:"Werewolf",64:"Fairy"}
OMISSIONS=[
    "This sequential multi-request scan is not atomic and cannot exclude an unobserved change-and-return.",
    "Digests cover the backend's readable appearance fields and normalized outfit/genetics bytes; gameplay, raw native memory and unknown unexposed fields are excluded.",
    "No bank/history fallback, form creation, form selection, repair, save or background polling is submitted.",
    "Named/virtual Studio appearances, CAS portraits, rendered pixels and save/reload persistence are not certified.",
    "Per-owner native context diagnostics are captured once per form, not independently repeated at the ending boundary; failed fields remain explicitly failed.",
]


def _root(ctx) -> Path:
    root=plain(Path(ctx.scratch),directory=True)
    for name in ("profile","original","game"):
        protected=getattr(ctx,name,None)
        if protected and (root==Path(protected) or Path(protected) in root.parents):
            raise ValueError("Owner captures must remain outside game/profile roots")
    target=root/"occult-owners"
    target.mkdir(exist_ok=True)
    return plain(target,directory=True)


def _appearance(value: dict) -> dict:
    from apex_core.form_appearance import fingerprint,FIELDS
    if not isinstance(value,dict) or not isinstance(value.get("typed_payload"),dict) or "__outfits__" not in value["typed_payload"]:
        raise ValueError("A complete returned native appearance/outfit payload is required")
    actual=fingerprint(value["typed_payload"])
    if any(actual[key]!=value.get(key) for key in ("appearance_sha256","field_sha256","readable_fields")):
        raise ValueError("Native appearance fields differ from their declared digests")
    return {**actual,"unexposed_known_fields":sorted(set((*FIELDS,"__outfits__"))-set(value["typed_payload"]))}


def _context(value: dict) -> dict:
    sim=value["sim"]
    return {"save_guid":value["save_guid"],"household_id":value["household_id"],"save_slot":value.get("save_slot"),
            "zone_id":value["zone_id"],"client_id":value["client_id"],"clock_speed":value["clock_speed"],
            "sim_id":sim["id"],"current_form":sim["current_form"],"projected_occult_flags":sim.get("occult_flags"),
            "snapshot_membership":sorted(sim.get("membership",[]),key=lambda row:row["flags"]),
            "linked_forms":sorted(sim.get("linked_forms",[]),key=lambda row:row["flags"]),
            "current_outfit":sim.get("current_outfit"),"outfit_sha256":sim.get("outfit_sha256"),
            "household_roster":sorted(value["persistence"]["household_sim_ids"])}


def _boundary(session, value: dict, sid: str, require_paused: bool) -> tuple[dict,dict]:
    owner=session.live_binding(value,sid)
    if owner is None or type(value.get("clock_speed")) is not int:
        raise ValueError("Exact instanced Live owner is unavailable")
    if require_paused and value["clock_speed"]!=0:
        raise ValueError("Pause the selected disposable Sim before a strict owner scan")
    sim=value["sim"]
    active=_appearance(sim.get("full_appearance"))
    rows=sim.get("form_appearances")
    if not isinstance(rows,list) or len(rows)>64:
        raise ValueError("Full native form-map boundary was not returned")
    forms={}
    for row in rows:
        flag=row.get("flags")
        if type(flag) is not int or not 0<flag<2**32 or str(flag) in forms:
            raise ValueError("Native form-map flags are invalid or duplicated")
        forms[str(flag)]={"native_wrapper_id":_id(row.get("sim_id")),"appearance":_appearance(row.get("appearance"))}
    return owner,{"context":_context(value),"active_live":active,"forms":forms,"sim_now_ticks":value.get("sim_now_ticks")}


def _membership(rows) -> dict:
    if not isinstance(rows,list) or len(rows)>64:
        raise ValueError("Direct native membership queries were not returned")
    normalized={}
    for row in rows:
        flag=row.get("flags")
        if type(flag) is not int or flag<=0 or str(flag) in normalized:
            raise ValueError("Direct native membership flags are invalid or duplicated")
        valid=row.get("query")=="returned-value" and type(row.get("has_occult")) is bool
        normalized[str(flag)]={"flags":flag,"occult":str(row.get("occult",""))[:128],
                               "query":row.get("query"),"has_occult":row["has_occult"] if valid else None}
        if not valid:
            normalized[str(flag)]["error"]=str(row.get("error","Native membership query unavailable"))[:1024]
    missing=sorted(set(FORMS)-{1}-{int(flag) for flag in normalized})
    unsupported=sorted(int(flag) for flag in normalized if int(flag) not in set(FORMS)-{1})
    complete=not missing and not unsupported and all(row["has_occult"] is not None for row in normalized.values())
    mask=0
    for row in normalized.values():
        if row["has_occult"] is True:
            mask|=row["flags"]
    return {"queries":normalized,"complete":complete,"missing_query_flags":missing,
            "unsupported_query_flags":unsupported,
            "present_flags":sorted(row["flags"] for row in normalized.values() if row["has_occult"] is True),
            "known_present_mask":mask,
            "human_membership_inferred":False}


def _form(session, raw: dict, owner, flag: int, sid: str, boundary: dict, target: dict) -> dict:
    if (raw.get("sim_id")!=sid or raw.get("form_flags")!=flag
            or raw.get("bank_read") is not False or raw.get("form_created") is not False
            or raw.get("appearance_mutated") is not False):
        raise ValueError("Native form read changed identity or omitted its no-write/no-fallback evidence")
    if session.live_binding(raw.get("live_context",{}),sid) is None or _context(raw["live_context"])!=boundary["context"]:
        raise ValueError("Live context changed during a native owner read")
    if raw.get("current_form_flags")!=boundary["context"]["current_form"]:
        raise ValueError("Active form changed during the owner scan")
    result={"flags":flag,"name":FORMS[flag],"source":raw.get("source"),"stored_form_present":raw.get("stored_form_present")}
    if raw.get("ok") is not True:
        if (raw.get("outcome")!="missing-native-form" or raw.get("stored_form_present") is not False
                or raw.get("native_wrapper_id") is not None or raw.get("appearance") is not None
                or str(flag) in boundary["forms"] or flag==boundary["context"]["current_form"]):
            raise ValueError("Native owner query failed without a verified missing-form result")
        return {**result,"query":"absent","revision":None,"content_revision":_revision(target,flag,"absent")}
    if not isinstance(owner,dict) or not isinstance(owner.get("revision"),str):
        raise ValueError("Native form has no authenticated per-form revision")
    wrapper=_id(raw.get("native_wrapper_id"))
    appearance=_appearance(raw.get("appearance"))
    if raw.get("source")=="native-form-map" and raw.get("stored_form_present") is True:
        expected=boundary["forms"].get(str(flag))
    elif raw.get("source")=="current-live-only" and raw.get("stored_form_present") is False and flag==boundary["context"]["current_form"]:
        expected={"native_wrapper_id":sid,"appearance":boundary["active_live"]}
    else:
        raise ValueError("Unknown native owner source; no fallback or synthetic form is permitted")
    if expected!={"native_wrapper_id":wrapper,"appearance":appearance}:
        raise ValueError("Native form differs from the beginning full owner boundary")
    if flag==boundary["context"]["current_form"] and _appearance(raw.get("active_live_appearance"))!=boundary["active_live"]:
        raise ValueError("Active Live appearance changed during a native owner read")
    return {**result,"query":"returned-value","native_wrapper_id":wrapper,"appearance":appearance,
            "revision":owner["revision"],"content_revision":_revision(target,flag,appearance["appearance_sha256"]),
            "native_owner_context":{"fields":raw.get("native_owner_context") if isinstance(raw.get("native_owner_context"),dict) else {},
                "field_sha256":{key:_revision(value) for key,value in raw.get("native_owner_context",{}).items()}
                    if isinstance(raw.get("native_owner_context"),dict) else {},
                "ending_boundary_rechecked":False,"scope":"single native diagnostic read; not appearance ownership"}}


def _summary(capture: dict) -> dict:
    result={key:capture[key] for key in ("ok","capture_id","target","runtime","stability","membership",
            "active_live","forms","unsupported_form_flags","shared_wrapper_ids","errors","omissions","read_count",
            "preservation_or_persistence_certified")}
    result.update({key:capture[key] for key in ("capture_mode","native_request_id","fallback_used") if key in capture})
    return result


def _receipt(raw: dict, seen: list, missing=False) -> None:
    uid=raw.get("request_id")
    if (re.fullmatch(r"[a-f0-9]{32}",str(uid)) is None or uid in seen
            or raw.get("request_state") not in (("completed","failed") if missing else ("completed",))):
        raise ValueError("Read lacks a distinct retained completed request UUID")
    seen.append(uid)


def _scan(ctx, sid: str, require_paused: bool=True, expected_revision: str="", native_capability_attempt=None,
          fallback_expected=None) -> dict:
    _id(sid)
    if expected_revision:
        _pattern(expected_revision,r"[a-f0-9]{64}","beginning Live revision")
    root=_root(ctx)
    session=_Session(ctx)
    if fallback_expected and (session.generation!=fallback_expected["generation"]
            or any(session.identity.get(key)!=fallback_expected["identity"].get(key) for key in ("pid","test_token","script_sha256","profile"))):
        raise ValueError("Legacy fallback refused because the authenticated runtime changed")
    raw_before=session.request("test_snapshot",sid,value="forms",test=True)
    request_ids=[]
    _receipt(raw_before,request_ids)
    target,before=_boundary(session,raw_before,sid,require_paused)
    if expected_revision and expected_revision!=target["revision"]:
        raise ValueError("The exact beginning Live owner revision changed")
    logical={key:target[key] for key in ("save_guid","household_id","sim_id")}
    if fallback_expected and logical!=fallback_expected["target"]:
        raise ValueError("Legacy fallback refused because the exact requested save/household/Sim changed")
    capture={"schema":"sims4/occult-owners-1","ok":False,"capture_id":uuid4().hex,
             "created_utc":datetime.now(timezone.utc).isoformat(),"target":logical,
             "runtime":{"pid":session.identity["pid"],"script_sha256":session.identity["script_sha256"],
                        "generation":session.generation},"require_paused":require_paused,
             "forms":{},"errors":[],"membership":None,"raw_before":raw_before,"raw_forms":{},
             "before_boundary":before,"omissions":list(OMISSIONS),"read_count":1,
             "game_mutations_submitted":False,"local_capture_written":True,"preservation_or_persistence_certified":False,
             "capture_mode":"legacy-capability-fallback" if native_capability_attempt else "legacy-sequential",
             "fallback_used":native_capability_attempt is not None}
    if native_capability_attempt:
        capture["native_capability_attempt"]=native_capability_attempt
        capture["read_count"]+=1
    memberships=[]
    failed=False
    for flag in FORMS:
        if failed:
            capture["forms"][str(flag)]={"flags":flag,"name":FORMS[flag],"query":"not-read-after-error"}
            continue
        try:
            capture["read_count"]+=1
            raw,owner=session.form_status(sid,flag,target)
            capture["raw_forms"][str(flag)]=raw
            _receipt(raw,request_ids,raw.get("ok") is False and raw.get("outcome")=="missing-native-form")
            capture["forms"][str(flag)]=_form(session,raw,owner,flag,sid,before,logical)
            memberships.append(_membership(raw.get("native_membership")))
        except (OSError,ValueError,RuntimeError,KeyError,TypeError) as error:
            capture["forms"][str(flag)]={"flags":flag,"name":FORMS[flag],"query":"failed","error":str(error)[:1024],
                                          "request_id":getattr(session,"owner_id",None)}
            capture["errors"].append("Form "+str(flag)+": "+str(error)[:1024])
            failed=True  # No retries or further probes after an uncertain owner read.
    after=None
    end_identity=False
    try:
        capture["read_count"]+=1
        raw_after=session.request("test_snapshot",sid,value="forms",test=True)
        capture["raw_after"]=raw_after
        _receipt(raw_after,request_ids)
        end_target,after=_boundary(session,raw_after,sid,require_paused)
        capture["after_boundary"]=after
        session.verify_reply_identity(session.transport("/api/bridge",timeout=5))
        end_identity=True
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as error:
        capture["errors"].append("Ending boundary: "+str(error)[:1024])
    return _finish(ctx,capture,before,target,after,end_target if after else None,memberships,end_identity,require_paused)


def _finish(ctx, capture, before, target, after, end_target, memberships, end_identity, require_paused):
    root=_root(ctx)
    same=bool(after and before==after)
    if after and not require_paused:
        same=all(before[key]==after[key] for key in ("context","active_live","forms"))
    member=memberships[0] if memberships else {"complete":False,"queries":{},"present_flags":[],"known_present_mask":None}
    consistent=bool(memberships and all(value==member for value in memberships))
    capture["membership"]={"direct":member,"consistent_across_reads":consistent,
                           "projected_occult_flags":before["context"]["projected_occult_flags"],
                           "snapshot_membership":before["context"]["snapshot_membership"],
                           "projection_matches_direct":(before["context"]["projected_occult_flags"] & ~1)==member["known_present_mask"]
                               if member["complete"] and type(before["context"]["projected_occult_flags"]) is int else None,
                           "source":"native tracker.has_occult_type; never filled from a mask"}
    capture["membership"]["present_without_stored_owner"]=[flag for flag in member["present_flags"]
        if not capture["forms"].get(str(flag),{}).get("stored_form_present")]
    capture["membership"]["stored_owner_without_direct_membership"]=[int(key) for key,row in capture["forms"].items()
        if key!="1" and row.get("stored_form_present") and member["queries"].get(key,{}).get("has_occult") is False]
    capture["active_live"]={"reported_current_form":before["context"]["current_form"],"appearance":before["active_live"],
                            "matches_captured_owner":{key:row.get("appearance",{}).get("appearance_sha256")==before["active_live"]["appearance_sha256"]
                                                      for key,row in capture["forms"].items() if row["query"]=="returned-value"},
                            "rendered_pixels_verified":False}
    capture["unsupported_form_flags"]=sorted(int(flag) for flag in before["forms"] if int(flag) not in FORMS)
    for flag in capture["unsupported_form_flags"]:
        row=before["forms"][str(flag)]
        capture["forms"][str(flag)]={"flags":flag,"name":"Unrecognized native form "+str(flag),
            "query":"inline-boundary-only","native_wrapper_id":row["native_wrapper_id"],
            "appearance":row["appearance"],"revision":None,
            "content_revision":_revision(logical,flag,row["appearance"]["appearance_sha256"])}
    aliases={}
    for key,row in capture["forms"].items():
        if row.get("stored_form_present") and row.get("native_wrapper_id"):
            aliases.setdefault(row["native_wrapper_id"],[]).append(int(key))
    capture["shared_wrapper_ids"]={key:value for key,value in aliases.items() if len(value)>1}
    capture["stability"]={"observed_boundaries_equal":same,"ending_runtime_identity_verified":end_identity,
                           "require_paused":require_paused,"begin_owner_revision":target["revision"],
                           "end_owner_revision":end_target["revision"] if after else None,
                           "atomic":False,"observation_scope":"sequential reads with full begin/end owner boundaries"}
    if capture.get("capture_mode")=="native-one-request":
        capture["stability"].update(single_game_thread_action=True,event_loop_yielded=False,
            observation_scope="one native game-thread action with before/after invariants; not global atomicity")
    capture["stability"]["simulation_ticks"]={"before":before["sim_now_ticks"],
        "after":after["sim_now_ticks"] if after else None,"wall_clock_ticks_used_for_stability":False}
    if after and not same:
        capture["errors"].append("The full owner state changed across this sequential scan")
    if not member["complete"] or not consistent:
        capture["errors"].append("Direct membership queries were incomplete or inconsistent")
    if capture["unsupported_form_flags"]:
        capture["errors"].append("Additional native form flags have no independent read in this installed operation contract")
    capture["ok"]=same and end_identity and not capture["errors"]
    path=root/(capture["capture_id"]+".json")
    with path.open("x",encoding="utf-8") as stream:
        json.dump(capture,stream,ensure_ascii=True,allow_nan=False,sort_keys=True,separators=(",",":"))
    return {**_summary(capture),"capture_sha256":checksum(path),"game_mutations_submitted":False,"local_capture_written":True}


def _legacy_native_unsupported(raw: dict) -> bool:
    return (raw.get("ok") is False and raw.get("protocol") is None
            and raw.get("message")=="Unknown typed test operation."
            and raw.get("request_state") in ("completed","failed")
            and re.fullmatch(r"[a-f0-9]{32}",str(raw.get("request_id",""))) is not None)


def _native_failure(ctx, session, logical: dict, raw: dict, message: str, unsupported=False, fallback_attempted=False) -> dict:
    ident=uuid4().hex
    record={"schema":"sims4/native-owner-attempt-1","capture_id":ident,"ok":False,"target":logical,
            "runtime":{"pid":session.identity["pid"],"script_sha256":session.identity["script_sha256"],"generation":session.generation},
            "raw_native_inventory":raw,"errors":[message],
            "capture_mode":"legacy-fallback-unverified" if fallback_attempted else "native-one-request",
            "read_count":None if fallback_attempted else 1,"fallback_used":fallback_attempted,
            "game_mutations_submitted":False,"atomic":False,
            "native_request_id":raw.get("request_id"),"request_state":raw.get("request_state"),
            "outcome":"legacy-native-inventory-unavailable" if unsupported else "native-inventory-unverified"}
    path=_root(ctx)/(ident+".json")
    with path.open("x",encoding="utf-8") as stream:
        json.dump(record,stream,ensure_ascii=True,allow_nan=False,sort_keys=True,separators=(",",":"))
    return {key:record[key] for key in ("ok","capture_id","target","runtime","errors","capture_mode","read_count",
                                       "fallback_used","game_mutations_submitted","atomic","outcome","native_request_id","request_state")} | {"capture_sha256":checksum(path)}


def _native_capture(ctx, session, packet: dict, logical: dict, require_paused: bool, expected_revision: str) -> dict:
    _receipt(packet,[],True)
    if (packet.get("protocol")!="apex/native-owner-inventory-1" or packet.get("target")!=logical
            or packet.get("single_game_thread_action") is not True or packet.get("game_thread_verified") is not True
            or packet.get("event_loop_yielded") is not False or packet.get("atomic") is not False
            or any(packet.get(key) is not False for key in ("bank_read","form_created","appearance_mutated","save_requested","game_mutations_submitted"))):
        raise ValueError("The bounded read-only one-action native inventory contract is not present")
    for name in ("identity_before","identity_after"):
        session.verify_reply_identity(packet[name])
    if (packet["identity_before"]!=packet["identity_after"]
            or packet.get("game_thread_ident_before")!=packet.get("game_thread_ident_after")
            or re.fullmatch(r"[1-9][0-9]{0,19}",str(packet.get("game_thread_ident_before",""))) is None):
        raise ValueError("Native action changed runtime identity or canonical thread")
    expected_checks={"identity_equal","selected_sim_reference_equal","target_identifiers_equal","tracker_reference_equal","stored_owner_references_equal",
                     "live_context_equal","direct_membership_equal","direct_membership_complete","active_appearance_equal",
                     "stored_appearances_equal","native_owner_context_equal"}
    checks=packet.get("invariants")
    if not isinstance(checks,dict) or set(checks)!=expected_checks or any(type(value) is not bool for value in checks.values()):
        raise ValueError("Native inventory omitted a typed invariant")
    if packet.get("ok") is True and not all(checks.values()):
        raise ValueError("Native inventory claimed success with a failed invariant")
    sid=logical["sim_id"]
    target,before=_boundary(session,packet["before"],sid,require_paused)
    end_target,after=_boundary(session,packet["after"],sid,require_paused)
    if {key:target[key] for key in logical}!=logical:
        raise ValueError("Native returned owner differs from the exact requested target")
    if expected_revision and target["revision"]!=expected_revision:
        raise ValueError("The exact beginning Live owner revision changed")
    rows=packet.get("forms")
    if not isinstance(rows,dict) or set(rows)!=set(map(str,FORMS)):
        raise ValueError("Native inventory has missing or unexpected form records")
    raw_map={str(row["flags"]):row for row in packet["before"]["sim"]["form_appearances"]}
    active=packet["before"]["sim"]["full_appearance"]
    capture={"schema":"sims4/occult-owners-1","ok":False,"capture_id":uuid4().hex,
        "created_utc":datetime.now(timezone.utc).isoformat(),"target":logical,
        "runtime":{"pid":session.identity["pid"],"script_sha256":session.identity["script_sha256"],"generation":session.generation},
        "forms":{},"errors":list(packet.get("errors",[])),"raw_before":packet["before"],"raw_after":packet["after"],
        "raw_forms":rows,"before_boundary":before,"after_boundary":after,"read_count":1,
        "capture_mode":"native-one-request","native_request_id":packet["request_id"],"fallback_used":False,
        "native_evidence":{key:value for key,value in packet.items() if key not in ("before","after","forms")},
        "native_result_sha256":_revision(packet),"game_mutations_submitted":False,"preservation_or_persistence_certified":False,
        "omissions":["One canonical game-thread action with real beginning/ending guards; not global atomicity against native callbacks or other threads.",
                     *OMISSIONS[1:4],"Native owner diagnostics were read at both boundaries; failed getters remain explicitly failed.",
                     "Raw persistence catalogs, capability-name reflection and restore trace logs are not requested by native mode."]}
    if packet.get("ok") is not True and not capture["errors"]:
        capture["errors"].append("Native inventory did not report successful invariants")
    members=_membership(packet.get("direct_membership"))
    end_members=_membership(packet.get("direct_membership_after"))
    for flag in FORMS:
        row=dict(rows[str(flag)])
        ref=row.pop("appearance_ref",None)
        active_ref=row.pop("active_live_ref",None)
        if row.get("stored_form_present") is True:
            if ref!="stored/"+str(flag) or str(flag) not in raw_map:
                raise ValueError("Native form appearance reference is not its exact stored owner")
            appearance=raw_map[str(flag)]["appearance"]
        elif row.get("source")=="current-live-only":
            if ref!="active-live":
                raise ValueError("Native Live-only form has a foreign appearance reference")
            appearance=active
        else:
            if ref is not None:
                raise ValueError("Missing native form referenced appearance data")
            appearance=None
        if active_ref not in (None,"active-live") or (active_ref=="active-live")!=(flag==before["context"]["current_form"]):
            raise ValueError("Active Live reference differs from the reported native current form")
        derived={**row,"appearance":appearance,"active_live_appearance":active if active_ref else None,
                 "live_context":packet["before"],"native_membership":packet["direct_membership"],
                 "derived_within_native_inventory":True,"shared_native_request_id":packet["request_id"]}
        owner=None
        if row.get("ok") is True:
            binding={"native_wrapper_id":row["native_wrapper_id"],"appearance_sha256":appearance["appearance_sha256"],"form":flag}
            if flag==target["form"]:
                binding["active_appearance_sha256"]=active["appearance_sha256"]
            owner={**binding,"revision":_revision(target["revision"],binding)}
        normalized=_form(session,derived,owner,flag,sid,before,logical)
        normalized.update(per_form_request_submitted=False,native_request_id=packet["request_id"])
        if normalized.get("native_owner_context"):
            normalized["native_owner_context"].update(ending_boundary_rechecked=True,
                ending_context_equal=row.get("native_owner_context")==packet.get("native_owner_context_after",{}).get(str(flag)),
                scope="native diagnostic reads at both boundaries of one game-thread action")
        capture["forms"][str(flag)]=normalized
    return _finish(ctx,capture,before,target,after,end_target,[members,end_members],True,require_paused)


def _native_scan(ctx, sid: str, household_id: str, save_guid: str, require_paused: bool=True,
                 expected_revision: str="", fallback_legacy: bool=False) -> dict:
    logical={"sim_id":_id(sid),"household_id":_id(household_id),"save_guid":_id(save_guid)}
    if expected_revision:
        _pattern(expected_revision,r"[a-f0-9]{64}","beginning Live revision")
    _root(ctx)
    session=_Session(ctx)
    raw=session.request("test_owner_inventory",sid,value={"household_id":household_id,"save_guid":save_guid,
                        "require_paused":require_paused},test=True)
    legacy=_legacy_native_unsupported(raw)
    if legacy and fallback_legacy:
        try:
            return _scan(ctx,sid,require_paused,expected_revision,native_capability_attempt=raw,
                         fallback_expected={"target":logical,"identity":dict(session.identity),"generation":session.generation})
        except (OSError,ValueError,RuntimeError,KeyError,TypeError) as error:
            return _native_failure(ctx,session,logical,raw,str(error)[:1024],fallback_attempted=True)
    try:
        if legacy:
            raise ValueError("Loaded legacy script does not expose test_owner_inventory; no native capture was claimed")
        return _native_capture(ctx,session,raw,logical,require_paused,expected_revision)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as error:
        return _native_failure(ctx,session,logical,raw,str(error)[:1024],legacy)


def _capture(ctx, ident: str, digest: str) -> dict:
    _pattern(ident,r"[a-f0-9]{32}","owner capture ID")
    _pattern(digest,r"[a-f0-9]{64}","owner capture SHA-256")
    path=plain(_root(ctx)/(ident+".json"))
    if path.stat().st_size>16*1024*1024 or checksum(path)!=digest:
        raise ValueError("The exact bounded retained owner capture changed")
    value=strict_json(path.read_bytes())
    if value.get("schema")!="sims4/occult-owners-1" or value.get("capture_id")!=ident:
        raise ValueError("Not the requested native owner capture")
    if (value.get("ok") is not True or value.get("stability",{}).get("observed_boundaries_equal") is not True
            or value["stability"].get("ending_runtime_identity_verified") is not True):
        raise ValueError("Only completed stable-boundary owner captures can be compared; inspect the retained partial report")
    return value


def _compare(ctx, before_id: str, before_sha256: str, after_id: str, after_sha256: str) -> dict:
    before=_capture(ctx,before_id,before_sha256)
    after=_capture(ctx,after_id,after_sha256)
    if before_id==after_id:
        raise ValueError("Use two separately retained owner captures, not the same observation twice")
    def requests(value):
        if value.get("capture_mode")=="native-one-request":
            return {value["native_request_id"]}
        rows=[value["raw_before"],*value["raw_forms"].values(),value["raw_after"]]
        return {row["request_id"] for row in rows}
    if requests(before)&requests(after):
        raise ValueError("The two captures share native read UUIDs; independent observations were not established")
    if before["target"]!=after["target"]:
        raise ValueError("Compare the same exact logical save GUID, household and Sim; never substitute another owner")
    forms={}
    references=[];sources=[];native_context_changes={}
    for key in sorted(set(before["forms"])|set(after["forms"]),key=int):
        first=before["forms"].get(key,{"query":"not-captured"})
        last=after["forms"].get(key,{"query":"not-captured"})
        a=first.get("appearance",{});b=last.get("appearance",{})
        fields_a=a.get("field_sha256",{});fields_b=b.get("field_sha256",{})
        changed=[name for name in sorted(set(fields_a)|set(fields_b)) if fields_a.get(name)!=fields_b.get(name)]
        equal=first["query"]==last["query"] and a.get("appearance_sha256")==b.get("appearance_sha256") and not changed
        if first.get("native_wrapper_id")!=last.get("native_wrapper_id"):
            references.append(int(key))
        if (first.get("source"),first.get("stored_form_present"))!=(last.get("source"),last.get("stored_form_present")):
            sources.append(int(key))
        context_a=first.get("native_owner_context",{}).get("fields",{})
        context_b=last.get("native_owner_context",{}).get("fields",{})
        context_changed=[name for name in sorted(set(context_a)|set(context_b)) if context_a.get(name)!=context_b.get(name)]
        if context_changed:
            native_context_changes[key]={name:{"before":context_a.get(name),"after":context_b.get(name)} for name in context_changed}
        forms[key]={"name":first.get("name",last.get("name")),"equal_captured_content":equal,"changed_fields":changed,
                    "before_query":first["query"],"after_query":last["query"],
                    "before_sha256":a.get("appearance_sha256"),"after_sha256":b.get("appearance_sha256"),
                    "field_changes":{name:{"before":fields_a.get(name),"after":fields_b.get(name)} for name in changed}}
    direct_a=before["membership"]["direct"];direct_b=after["membership"]["direct"]
    membership_changes={key:{"before":direct_a["queries"].get(key),"after":direct_b["queries"].get(key)}
                        for key in set(direct_a["queries"])|set(direct_b["queries"])
                        if direct_a["queries"].get(key)!=direct_b["queries"].get(key)}
    active_a=before["active_live"];active_b=after["active_live"]
    active_fields_a=active_a["appearance"]["field_sha256"]
    active_fields_b=active_b["appearance"]["field_sha256"]
    active_changes=[key for key in sorted(set(active_fields_a)|set(active_fields_b)) if active_fields_a.get(key)!=active_fields_b.get(key)]
    result={"ok":True,"target":before["target"],"before_id":before_id,"after_id":after_id,
            "runtime_changed":before["runtime"]!=after["runtime"],"before_runtime":before["runtime"],"after_runtime":after["runtime"],
            "all_captured_form_appearances_equal":all(row["equal_captured_content"] for row in forms.values()),
            "changed_forms":[int(key) for key,row in forms.items() if not row["equal_captured_content"]],"forms":forms,
            "owner_reference_changes":references,"owner_source_changes":sources,
            "native_owner_context_changes":native_context_changes,
            "shared_wrapper_ids":{"before":before["shared_wrapper_ids"],"after":after["shared_wrapper_ids"]},
            "direct_membership_equal":not membership_changes,"membership_changes":membership_changes,
            "projected_flags":{"before":before["membership"]["projected_occult_flags"],"after":after["membership"]["projected_occult_flags"]},
            "active_live":{"before_reported_form":active_a["reported_current_form"],"after_reported_form":active_b["reported_current_form"],
                "appearance_equal":active_a["appearance"]["appearance_sha256"]==active_b["appearance"]["appearance_sha256"],
                "before_sha256":active_a["appearance"]["appearance_sha256"],"after_sha256":active_b["appearance"]["appearance_sha256"],
                "changed_fields":active_changes,"field_changes":{key:{"before":active_fields_a.get(key),"after":active_fields_b.get(key)} for key in active_changes}},
            "atomic":False,"preservation_or_persistence_certified":False,"omissions":list(OMISSIONS)}
    return result


def register(api, ctx):
    @api.operation("occult_owners")
    def occult_owners(sim_id: str, require_paused: bool=True, expected_revision: str="") -> dict:
        """Read direct membership, active Live and every native form once, retaining exact stable-boundary evidence; never switch or repair."""
        return _scan(ctx,sim_id,require_paused,expected_revision)

    @api.operation("occult_owners_native")
    def occult_owners_native(sim_id: str, household_id: str, save_guid: str, require_paused: bool=True,
                             expected_revision: str="", fallback_legacy: bool=False) -> dict:
        """Opt into one bounded native game-thread all-owner action; legacy fallback requires explicit consent and an exact unsupported-operation result."""
        return _native_scan(ctx,sim_id,household_id,save_guid,require_paused,expected_revision,fallback_legacy)

    @api.operation("occult_compare")
    def occult_compare(before_id: str, before_sha256: str, after_id: str, after_sha256: str) -> dict:
        """Compare retained owner contents across intentional switches or new PIDs, reporting Live/membership/projection changes separately."""
        return _compare(ctx,before_id,before_sha256,after_id,after_sha256)
