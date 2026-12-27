"""Windows game lifecycle. Work on one matched disposable session only."""
from __future__ import annotations

from pathlib import Path
import os
import re
from typing import Any, Literal
from uuid import uuid4

from cli_anything.sims4.core.project import key
from cli_anything.sims4.utils.sims4_backend import Context, plain, checksum, strict_json


def owner_id(value: str) -> str:
    if not re.fullmatch(r"[1-9][0-9]{0,19}", value) or int(value) >= 1 << 64:
        raise ValueError("Use an exact unsigned decimal identifier.")
    return value


def bound(ctx: Context):
    if not ctx.state or not ctx.game:
        raise ValueError("This installation is in offline mode.")
    import reusable_profile
    import compat_profile
    _, journal, profile, original = reusable_profile.load(plain(ctx.state))
    if ctx.profile != profile or ctx.original != original:
        raise ValueError("The selected profile changed.")
    compat_profile._marker(profile, journal)
    return ctx.state


def running(ctx: Context, expected_pid: int | None = None) -> dict:
    import apex_cli
    import game_launch
    identity = apex_cli.verified_identity(bound(ctx))
    if expected_pid is not None and identity["pid"] != expected_pid:
        raise ValueError("The game session changed. Inspect it before continuing.")
    p = game_launch.observe_game_process(identity["pid"])
    if not p or Path(p["Path"]) != ctx.game / "Game/Bin/TS4_x64.exe":
        raise ValueError("Unexpected running installation.")
    return identity


def proofs(ctx: Context, value: str) -> Path:
    if not re.fullmatch("[a-f0-9]{32}", value):
        raise ValueError("Expected an evidence ID from this workspace.")
    return plain(ctx.scratch, directory=True) / (value + ".json")


def action(ctx: Context, pid: int, name: str, *, proof: bool = True, **kw: Any) -> dict:
    import apex_cli
    running(ctx, pid)
    params = ["game", name, "--state", str(ctx.state), "--background"]
    output = proofs(ctx, uuid4().hex) if proof else None
    if output:
        params.extend(["--output", str(output)])
    for field, value in kw.items():
        if value is not None:
            params.append("--" + field.replace("_", "-") + "=" + str(value))
    try:
        args = apex_cli.parser().parse_args(params)
    except SystemExit as error:
        raise ValueError("Invalid parameters for the native game action.") from error
    reply = apex_cli.execute(args)
    if not isinstance(reply, dict):
        raise RuntimeError("Missing game response.")
    if not output:
        return reply
    public = {k: reply[k] for k in (
        "ok", "message", "error", "state", "outcome", "request_id", "request_state", "save_submitted",
        "game_exit_verified", "process_exit_verified", "household_loaded_verified", "native_live_verified",
        "native_target_slot_verified", "pause_submission_attempted", "observed_paused", "save_reload_verified",
        "save_completed_file_verified", "game_window_verified", "map_verified", "selected_household_verified",
        "native_slot_verified", "navigation_pending", "arrival_surface", "navigation_evidence",
        "waiting_capture_count", "waiting_elapsed_seconds", "form_bank_seal_verified"
    ) if k in reply}
    if output.is_file():
        public.update(proof_id=output.stem, proof_sha256=checksum(output))
    if "ok" not in public:
        raise RuntimeError("The native action returned no completion verdict.")
    return public


def check_admission(reply, save_guid):
    """Check the game's lock and Apex's retained-owner lock independently."""
    if not isinstance(reply,dict) or reply.get("ok") is not True or reply.get("installed") is not True:
        raise ValueError("The active game's save guard could not be verified.")
    a=reply.get("admission")
    if (not isinstance(a,dict) or type(a.get("locked")) is not bool or
            type(reply.get("native_is_save_locked")) is not bool or
            type(reply.get("native_tooltip_present")) is not bool or
            not isinstance(a.get("pending_sim_ids"),list) or
            not all(isinstance(i,str) and owner_id(i)==i for i in a["pending_sim_ids"]) or
            (a.get("save_guid") is not None and a["save_guid"]!=save_guid) or
            any(reply.get(k) is not False for k in ("generator_exercised","appearance_written","save_file_written")) or
            any(a.get(k) is not False for k in ("appearance_written","save_file_written","automatic_restore_performed"))):
        raise ValueError("Save guard observations were incomplete or belong to another save.")
    clear=(not a["locked"] and not a["pending_sim_ids"] and not reply["native_is_save_locked"]
           and not reply["native_tooltip_present"])
    return {"ok":True,"save_guid":save_guid,"preflight_clear":clear,"guard":a,
            "native_locked":reply["native_is_save_locked"],"native_tooltip_present":reply["native_tooltip_present"],
            "request_id":reply.get("request_id"),"save_requested":False,"appearance_written":False}


def observe_admission(ctx,pid,sim_id,save_guid,*,require_clear=False):
    from .live import _Session
    owner_id(sim_id)
    owner_id(save_guid)
    running(ctx,pid)
    session=_Session(ctx)
    snap,target=session.live_status(sim_id)
    if target is None or session.identity["pid"]!=pid or snap.get("save_guid")!=save_guid:
        raise ValueError("The current Sim or save changed before the save-lock check.")
    response=session.request("test_cas_save_admission",sim_id,test=True,value={"exercise_locked_generator":False})
    result=check_admission(response,save_guid)
    from .cas_companion_peer import scratch_admission
    companion = scratch_admission(ctx, session, snap) if result['preflight_clear'] else None
    if companion is not None:
        result['companion_peer_preflight'] = companion
        result['preflight_clear'] = result['preflight_clear'] and companion['preflight_clear']
        if not companion['preflight_clear']:
            result['guard'] = dict(result['guard'], locked=True, reason=companion['reason'],
                pending_sim_ids=sorted(set(result['guard']['pending_sim_ids']) | {companion['peer_id']}))
    if require_clear and not result["preflight_clear"]:
        lock=result["guard"]
        raise ValueError("Save paused before scheduling. {}. {} pending appearance records. "
                         "Inspect game_save_admission for affected Sims.".format(lock.get("reason","Game lock"),
                                                                                  len(lock["pending_sim_ids"])))
    return result


def backup_slot(ctx, slot, expected_save_sha256):
    """Retain one exact recovery image before a native save."""
    import shutil
    if plain(slot).stat().st_nlink != 1:
        raise ValueError("Shared slot identity. No save submitted.")
    backup = plain(ctx.scratch, directory=True) / (key(expected_save_sha256) + ".save")
    if not os.path.lexists(backup):
        with slot.open("rb") as src, backup.open("xb") as copy:
            shutil.copyfileobj(src, copy, length=1024 * 1024)
            copy.flush()
            os.fsync(copy.fileno())
    if plain(backup).stat().st_nlink != 1 or checksum(backup) != expected_save_sha256:
        raise ValueError("Slot recovery image failed readback.")
    return backup


def register(api: Any, ctx: Context) -> None:
    @api.operation("apex_status")
    def apex_status() -> dict:
        """Check profile, binary and process ownership, independently of household readiness."""
        import reusable_profile
        check = reusable_profile.status(bound(ctx))
        result = dict(isolated=check["ready_to_launch"], artifacts=len(check["artifacts"]),
                      unexpected=len(check["unexpected_mod_files"]), script_connected=False,
                      owner_ready=False, event_loop_ready=False)
        if not result["isolated"]:
            return dict(result, state="layout_changed")
        try:
            info = running(ctx)
        except OSError:
            return dict(result, state="disconnected")
        return dict(result, state="connected", pid=info["pid"], script_connected=True,
                    owner_ready=bool(info.get("alarm_ready")), build=info.get("build_version"),
                    gesture_version=info.get("gesture_version", 0),
                    event_loop_ready=bool(info.get("core_tick_ready")), script_sha256=info["script_sha256"])

    @api.operation("game_launch_health")
    def launch_health() -> dict:
        """Observe registered EA app and game readiness without launching, restarting, or submitting input."""
        import ea_launch_health
        bound(ctx)
        readiness = ea_launch_health.inspect_readiness(game_root=ctx.game)
        return dict(ok=True, input_submitted=False, game_launch_submitted=False,
                    restart_submitted=False, readiness=readiness)

    @api.operation("game_launch_plan")
    def launch_plan() -> dict:
        """Verify the signed registered install and the approved disposable layout. Does not launch."""
        import registered_game
        return registered_game.run(ctx.game, bound(ctx), execute=False)

    @api.operation("game_launch", scope="launch")
    def launch(expected_game_sha256: str, confirm_ea: bool = True) -> dict:
        """Launch once. Handle only the verified EA game notice and leave Windows approval untouched."""
        import registered_game
        plan = launch_plan()
        if plan.get("game_sha256") != key(expected_game_sha256):
            raise ValueError("The patch changed. Run the launch plan again.")
        return registered_game.run(ctx.game, bound(ctx), execute=True, manual_confirm=True,
                                   confirm_matched_ea=confirm_ea)

    @api.operation("game_observe_launch", scope="preview")
    def observe_launch(pid: int) -> dict:
        """Reconcile one delayed registered handoff to the verified game without sending any input."""
        import registered_game
        running(ctx, pid)
        return registered_game.observe_existing(ctx.game, bound(ctx), pid)

    @api.operation("game_pending_launch")
    def pending_launch() -> dict:
        """Verify one outstanding signed Sims 4 handoff and the matching EA confirmation. Sends no input."""
        import registered_pending
        return registered_pending.run(ctx.game, bound(ctx))

    @api.operation("game_confirm_launch", scope="launch")
    def confirm_launch(expected_revision: str) -> dict:
        """Acknowledge only the matched EA game-launch notice. Normal Windows approval stays with Windows."""
        import registered_pending
        return registered_pending.run(ctx.game,bound(ctx),key(expected_revision))

    @api.operation("game_status")
    def status() -> dict:
        """Observe game state and active household if present. Menu state is distinct from Live."""
        import apex_cli
        result = apex_status()
        if result["owner_ready"]:
            result["live"] = apex_cli.execute(apex_cli.parser().parse_args(
                ["game", "status", "--state", str(ctx.state)]))
        return result

    def viewport(action, pid, **arguments):
        from .live import _Session
        session=_Session(ctx)
        if type(pid) is not int or pid!=session.identity["pid"]:
            raise ValueError("The paired game process changed.")
        if action!="status" and not re.fullmatch("[0-9a-f]{32}",arguments["invite_hex"]):
            raise ValueError("Use the exact short-lived viewer invitation.")
        packet={"operation":"viewport-lease","action":action,"pid":pid,**arguments}
        reply=session.request("test_preview",value=packet,test=True)
        if reply.get("ok") is True and (reply.get("pid")!=pid or
                type(reply.get("armed")) is not bool or type(reply.get("streaming")) is not bool):
            raise RuntimeError("Apex did not confirm the requested viewport session.")
        return session.public(reply)

    @api.operation("game_preview_status")
    def preview_status(pid:int)->dict:
        """Read the paired, opt-in game-only preview status without requesting any frame."""
        return viewport("status",pid)

    @api.operation("game_preview_arm",scope="live")
    def preview_arm(pid:int,client_pid:int,invite_hex:str,lease_ms:int,max_fps:int)->dict:
        """Offer the paired viewer a single bounded game-only stream. No desktop images are read."""
        if not (1<=client_pid<=0xffffffff and pid!=client_pid and 1000<=lease_ms<=120000 and 1<=max_fps<=8):
            raise ValueError("Choose one viewer PID and a bounded duration and frame rate.")
        return viewport("arm",pid,client_pid=client_pid,invite_hex=invite_hex,lease_ms=lease_ms,max_fps=max_fps)

    @api.operation("game_preview_disarm",scope="live")
    def preview_disarm(pid:int,invite_hex:str)->dict:
        """End the matching game preview invitation without touching a replacement session."""
        return viewport("disarm",pid,invite_hex=invite_hex)

    @api.operation("game_capture", scope="preview")
    def capture(pid: int, overlay: bool = False) -> dict:
        """Record the matched game's DX11 backbuffer, with the F11 overlay only if requested."""
        import apex_cli
        import game_capture
        running(ctx, pid)
        path = proofs(ctx, uuid4().hex).with_suffix(".bmp")
        observation = game_capture.capture(ctx.state, path, apex_cli.owned_request,
                                           overlay=overlay, background=True)
        if not observation.get("ok") or not observation.get("capture_completed_verified"):
            raise RuntimeError("Capture did not complete. Inspect renderer readiness.")
        return {"image": str(path), "sha256": checksum(path), "proof_id": path.stem,
                "overlay": overlay, "pid": pid}

    @api.operation("game_resume", scope="live")
    def resume(pid: int, sim_id: str, household_id: str, save_guid: str) -> dict:
        """Recognize Resume once and verify the saved household and paused owner on entry."""
        return action(ctx, pid, "resume", sim_id=owner_id(sim_id), household_id=owner_id(household_id),
                      save_guid=owner_id(save_guid))

    def target(sim_id, household_id, save_guid, slot_id, expected_save_sha256):
        if not 0 < slot_id < 0xffffffff:
            raise ValueError("Select an existing normal QA slot.")
        slot = plain(ctx.profile / "saves" / f"Slot_{slot_id:08x}.save")
        if checksum(slot) != key(expected_save_sha256):
            raise ValueError("The selected save changed. Read a fresh revision.")
        return dict(sim_id=owner_id(sim_id), household_id=owner_id(household_id),
                    save_guid=owner_id(save_guid), slot_id=slot_id, expected_save_sha256=expected_save_sha256)

    @api.operation("game_load", scope="live")
    def load(pid: int, sim_id: str, household_id: str, save_guid: str, slot_id: int,
             slot_name: str, expected_save_sha256: str) -> dict:
        """Open one exact indexed save; pending arrival navigation remains distinct from verified Live."""
        bound(ctx)
        return action(ctx, pid, "load", slot_name=slot_name,
                      **target(sim_id, household_id, save_guid, slot_id, expected_save_sha256))

    @api.operation("game_map", scope="live")
    def map_action(pid: int, stage: Literal["select", "play", "observe"], sim_id: str,
                   household_id: str, save_guid: str, slot_id: int, expected_save_sha256: str,
                   proof_id: str, proof_sha256: str, world: str = "") -> dict:
        """Select a household, play or observe Live using the exact preceding map-stage evidence."""
        bound(ctx)
        name, source = {"select": ("map-select", "load_proof"), "play": ("map-play", "selection_proof"),
                        "observe": ("live-observe", "map_play_proof")}[stage]
        if stage == "select" and not world:
            raise ValueError("Select a world by the exact displayed name.")
        prior = plain(proofs(ctx, proof_id))
        if checksum(prior) != key(proof_sha256):
            raise ValueError("Prior load or selection evidence changed.")
        return action(ctx, pid, name, world=world or None,
                      **target(sim_id, household_id, save_guid, slot_id, expected_save_sha256),
                      **{source: prior, source + "_sha256": proof_sha256})

    @api.operation("game_save_admission")
    def save_admission(pid: int,sim_id: str,save_guid: str)->dict:
        """Read native and Apex save locks and pending Sim identities without scheduling a save."""
        return observe_admission(ctx,pid,sim_id,save_guid)

    @api.operation("game_save", scope="save")
    def save(pid: int, sim_id: str, household_id: str, save_guid: str, slot_id: int,
             slot_name: str, expected_save_sha256: str) -> dict:
        """Back up one named disposable slot and verify the game-thread save to that exact slot."""
        bound(ctx)
        arguments = target(sim_id, household_id, save_guid, slot_id, expected_save_sha256)
        slot = plain(ctx.profile / "saves" / f"Slot_{slot_id:08x}.save")
        observe_admission(ctx,pid,sim_id,save_guid,require_clear=True)
        backup_slot(ctx, slot, expected_save_sha256)
        reply = action(ctx, pid, "save", slot_name=slot_name, **arguments)
        return dict(reply, recovery_sha256=expected_save_sha256)

    @api.operation("game_save_exit", scope="save")
    def save_and_exit(pid: int, sim_id: str, household_id: str, save_guid: str, slot_id: int,
                      expected_save_sha256: str, form: int, expected_appearance_sha256: str) -> dict:
        """Use normal Save and Exit with an exact paused Sim and retained slot backup. Requires save and exit grants."""
        from cli_anything.sims4.core.save_exit import save_exit
        bound(ctx)
        arguments = target(sim_id, household_id, save_guid, slot_id, expected_save_sha256)
        observe_admission(ctx,pid,sim_id,save_guid,require_clear=True)
        return save_exit(ctx, pid, arguments, form, key(expected_appearance_sha256))

    @api.operation("game_exit", scope="exit")
    def leave(pid: int, sim_id: str, household_id: str, save_guid: str,
              destination: Literal["main-menu", "desktop"], discard_unsaved: bool) -> dict:
        """Exit the exact disposable household without saving. Requires explicit discard consent."""
        if not discard_unsaved:
            raise ValueError("Save and read back the desired slot before choosing to discard unsaved changes.")
        return action(ctx, pid, "exit" if destination == "desktop" else "main-menu",
                      sim_id=owner_id(sim_id), household_id=owner_id(household_id),
                      save_guid=owner_id(save_guid))

    @api.operation("game_proof")
    def receipt(proof_id: str) -> dict:
        """Read the top-level outcome of a bound QA receipt. Private logs and raw identities stay local."""
        path = plain(proofs(ctx, proof_id))
        if path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Read this large receipt locally.")
        result = strict_json(path.read_bytes())
        return dict(proof_sha256=checksum(path), **{k: result[k] for k in
                    ("ok", "operation", "message", "outcome", "household_loaded_verified",
                     "native_live_verified", "native_slot_verified", "navigation_pending", "arrival_surface",
                     "navigation_evidence", "waiting_capture_count", "waiting_elapsed_seconds",
                     "game_exit_verified", "capture_completed_verified",
                     "save_completed_file_verified") if k in result})

    def relay(command: str, *options: str) -> dict:
        if not ctx.pairing or not ctx.profile:
            raise ValueError("Start externalcas.link.start in the game and bind its local session file.")
        file = plain(ctx.pairing)
        if file.stat().st_size > 128:
            raise ValueError("Expected the local session value only.")
        nonce = file.read_text(encoding="ascii").strip()
        if not re.fullmatch("[0-9a-f]{32}", nonce):
            raise ValueError("The local session has an invalid format.")
        response = ctx.native("link", command, "--profile", ctx.profile, "--session", nonce, *options)
        def strip_session(item):
            if isinstance(item, dict):
                return {k: strip_session(v) for k, v in item.items() if k not in ("session", "session_nonce")}
            if isinstance(item, list):
                return [strip_session(v) for v in item]
            return item
        return strip_session(response)

    @api.operation("link_selection")
    def selection() -> dict:
        """Read the current identity through the paired External CAS mod, without Apex."""
        return relay("selection")

    @api.operation("link_snapshot")
    def snapshot(sim_id: str) -> dict:
        """Read the exact selected Sim's supported opaque appearance fields from the paired mod."""
        return relay("snapshot", "--sim-id", owner_id(sim_id))

    @api.operation("link_tone_review", scope="live")
    def prepare(sim_id: str, direction: Literal["increase", "decrease"]) -> dict:
        """Prepare a standalone disposable tone trial for explicit in-game review."""
        bound(ctx)
        return relay("prepare-tone", "--sim-id", owner_id(sim_id), "--direction", direction)

    @api.operation("link_tone_status")
    def review_status(review: str) -> dict:
        """Read one reviewed tone transaction. Never resubmit an unresolved write."""
        return relay("tone-status", "--review", key(review))

    @api.operation("link_tone_apply", scope="live")
    def apply(review: str) -> dict:
        """Apply an armed, paused disposable tone trial. The game refuses competing writers."""
        bound(ctx)
        return relay("apply-tone", "--review", key(review))

    @api.operation("link_tone_rollback", scope="live")
    def rollback(review: str) -> dict:
        """Roll back the armed test if all observed post-write bytes still agree."""
        bound(ctx)
        return relay("rollback-tone", "--review", key(review))
