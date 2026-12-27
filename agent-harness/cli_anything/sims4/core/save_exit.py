"""Normal Save and Exit with exact native appearance checks on the disposable profile."""
from functools import partial
from pathlib import Path
from uuid import uuid4
from cli_anything.sims4.core import game
from cli_anything.sims4.core.live import _Session
from cli_anything.sims4.utils.sims4_backend import checksum,plain,strict_json


def _appearance(snapshot):
    from apex_core import studio
    from apex_core.change_journal import fingerprint
    return fingerprint(studio._state_from_fields(None,snapshot["sim"]["full_appearance"]["typed_payload"]))


def _guard(ctx, session, target, slot, form, appearance):
    from apex_core.test_driver import _save_live_context
    read=session.request("test_snapshot",target["sim_id"],value="forms",test=True)
    _save_live_context(read,target)
    if (read["save_slot"]!=target["slot_id"] or read.get("clock_speed")!=0
            or read["sim"].get("current_form")!=form or _appearance(read)!=appearance):
        raise ValueError("Save and Exit requires the paused, reviewed slot, Sim, form and appearance.")
    if checksum(plain(slot))!=target["expected_save_sha256"] or slot.stat().st_nlink!=1:
        raise ValueError("The destination changed before Save and Exit.")
    if not read["persistence"]["household_sim_ids"]:
        raise ValueError("The active household roster is empty.")
    for sim in read["persistence"]["household_sim_ids"]:
        member_form = form if sim==target["sim_id"] else 1
        guard=session.studio(sim,member_form,"recovery_inspect")
        if guard.get("ok") is not True or guard.get("recovery_pending") is not False or guard.get("legacy_history",{}).get("legacy_pending"):
            raise ValueError("Resolve outstanding Studio changes before saving this household.")
    return {k:read[k] for k in ("zone_id","client_id","save_guid","save_slot","household_id")}


def save_exit(ctx, pid, target, form, appearance):
    from game_lifecycle import background_request,shutdown
    from game_capture import capture
    from save_household import read
    from reusable_profile import mutation_lock
    from cli_anything.sims4.core import menus
    if "exit" not in ctx.scopes or "save" not in ctx.scopes:
        raise ValueError("Both Save and Exit must be granted for this operation.")
    session=_Session(ctx)
    if session.identity["pid"]!=pid:
        raise ValueError("Game process changed since review.")
    folder=plain(Path(ctx.profile)/"saves",directory=True)
    slot=plain(folder/f"Slot_{target['slot_id']:08x}.save")
    if slot.stat().st_nlink!=1 or checksum(slot)!=target["expected_save_sha256"]:
        raise ValueError("Slot changed before Save and Exit.")
    indexed=read(slot,target["expected_save_sha256"],target["household_id"],target["sim_id"])
    if indexed["save_guid"]!=target["save_guid"] or indexed["slot_id"]!=target["slot_id"] or not indexed["selected_household_is_active"]:
        raise ValueError("The current on-disk household or slot differs.")
    backup=game.backup_slot(ctx,slot,target["expected_save_sha256"])
    baseline=_guard(ctx,session,target,slot,form,appearance)
    def guarded(state, action, **kw):
        if action in ("test_quit","test_input") and _guard(ctx,session,target,slot,form,appearance)!=baseline:
            raise ValueError("Zone or client changed. Save and Exit stopped.")
        return session.owned(state,action,**kw)
    ident=uuid4().hex
    file=game.proofs(ctx,ident)
    with mutation_lock(menus._root(ctx,create=True)/"menu-navigation"):
        reply=shutdown(ctx.state,file,session.identity,background_request(guarded),
                       capture=partial(capture,background=True),save=True,sim_id=target["sim_id"],
                       household_id=target["household_id"],save_guid=target["save_guid"])
    data=strict_json(plain(file).read_bytes())
    if checksum(file)!=reply.get("proof_sha256"):
        raise RuntimeError("Save and Exit receipt changed. Inspect its retained identity.")
    answer={k:reply.get(k) for k in ("ok","outcome","message","proof_sha256","save_completed_file_verified","game_exit_verified")}
    answer.update(proof_id=ident,recovery_sha256=checksum(plain(backup)),save_reload_verified=False,
                  appearance_sha256=appearance,form_bank_restore_authorized=False,native_target_slot_verified=False)
    if not reply["ok"]:
        if data.get("save_and_exit_input_accepted") and data.get("final_process_alive") is True:
            from .notices import acknowledge_current_save_refusal
            notice=acknowledge_current_save_refusal(ctx,pid)
            answer["notice"]={k:notice[k] for k in ("acknowledged","ui_transition_verified",
                "save_resubmitted","proof_sha256","outcome","reason") if k in notice}
            if (notice.get("acknowledged") is True and notice.get("ui_transition_verified") is True
                    and notice.get("save_resubmitted") is False
                    and checksum(plain(slot)) == target["expected_save_sha256"]):
                answer.update(outcome="save-not-started",save_submitted=False,
                    message="The game reported that save did not start. Apex closed its notice. The original slot is unchanged.")
        return answer
    changed=data.get("rewritten_normal_slots",{})
    if (set(changed)!={slot.name} or not data["normal_exit_verified"] or not data["save_and_exit_input_accepted"]
            or any(n!=slot.name and x!=data["after_saves"].get(n) for n,x in data["before_saves"].items())):
        return dict(answer,ok=False,outcome="unresolved",message="Inspect the changed disposable slots. No save replay.")
    sha=checksum(plain(slot))
    if changed[slot.name].get("sha256")!=sha or sha==target["expected_save_sha256"]:
        return dict(answer,ok=False,outcome="unresolved",message="Exact save rewrite was not confirmed.")
    meta=read(slot,sha,target["household_id"],target["sim_id"])
    valid=(meta.get("slot_id")==target["slot_id"] and meta.get("save_guid")==target["save_guid"]
        and meta.get("selected_household_is_active") and meta.get("selected_membership_verified"))
    return dict(answer,ok=bool(valid),native_target_slot_verified=bool(valid),
        updated_save_sha256=sha,sim_record_sha256=meta["sim_record_sha256"],
        outcome="exact-save-exit" if valid else "unresolved",
        message="Slot and membership verified after Save and Exit. Reload is a separate check." if valid else "Native target differs after saving.")
