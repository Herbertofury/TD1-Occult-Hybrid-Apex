"""Typed harness access to the Apex game-thread gameplay adapter."""

from math import isfinite
from typing import Literal

from cli_anything.sims4.core.live import _Session, _bool, _id, _integer, _sha


Target = Literal["sim", "object", "inventory"]


def register(api, ctx):
    """Register gameplay commands without connecting to the game."""

    def command(operation, world_revision=None, **arguments):
        if world_revision is not None:
            arguments["world_revision"] = _sha(world_revision, "world revision")
        if "expected_revision" in arguments:
            _sha(arguments["expected_revision"], "gameplay revision")
        for key, value in arguments.items():
            if key.endswith("_id") and value is not None:
                _id(value, key.replace("_", " "))
        if "offset" in arguments:
            _integer(arguments["offset"], 0, 16384, "Page offset")
            _integer(arguments["limit"], 1, 64, "Page size")
        if "value" in arguments:
            value = arguments["value"]
            if type(value) not in (int, float) or not isfinite(value):
                raise ValueError("Use a finite native gameplay value.")
        if "target_kind" in arguments and arguments["target_kind"] not in ("sim", "object", "inventory"):
            raise ValueError("Use a native Sim, zone object or owned inventory item as the target.")
        session = _Session(ctx)
        payload = {"operation": operation, **arguments}
        return session.public(session.request("test_gameplay", arguments.get("sim_id"), value=payload, test=True))

    @api.operation("world_status")
    def world_status() -> dict:
        """Read the loaded zone, active lot, client, clock and household roster with a world revision."""
        return command("world_status")

    @api.operation("world_households")
    def world_households(world_revision: str, offset: int = 0, limit: int = 20) -> dict:
        """List native households and current roster identities in the loaded save."""
        return command("world_households", world_revision, offset=offset, limit=limit)

    @api.operation("world_sims")
    def world_sims(world_revision: str, selection: Literal["household", "zone", "save"] = "zone",
                   offset: int = 0, limit: int = 20) -> dict:
        """List managed Sims by active household, loaded zone or selected save."""
        if selection not in ("household", "zone", "save"):
            raise ValueError("Choose a supported Sim roster.")
        return command("world_sims", world_revision, selection=selection, offset=offset, limit=limit)

    @api.operation("world_objects")
    def world_objects(world_revision: str, offset: int = 0, limit: int = 20) -> dict:
        """List native object and resource identities available in the loaded zone."""
        return command("world_objects", world_revision, offset=offset, limit=limit)

    @api.operation("world_select_sim", scope="live")
    def world_select_sim(world_revision: str, sim_id: str) -> dict:
        """Select one exact household Sim through the native client selector."""
        return command("world_select_sim", world_revision, sim_id=sim_id)

    @api.operation("household_funds")
    def household_funds(world_revision: str) -> dict:
        """Read the selected household's native Simoleon balance and revision."""
        return command("household_funds", world_revision)

    @api.operation("household_funds_adjust", scope="live")
    def household_funds_adjust(world_revision: str, expected_revision: str, amount: int) -> dict:
        """Adjust the exact household's Simoleon balance by a signed amount using its native funds tracker."""
        _integer(amount, -1000000, 1000000, "Simoleon adjustment")
        return command("household_funds_adjust", world_revision, expected_revision=expected_revision, amount=amount)

    @api.operation("sim_skills")
    def sim_skills(world_revision: str, sim_id: str, offset: int = 0, limit: int = 20) -> dict:
        """Inspect the selected Sim's native learned skills, levels and exact points."""
        return command("sim_skills", world_revision, sim_id=sim_id, offset=offset, limit=limit)

    @api.operation("sim_skill_catalog")
    def sim_skill_catalog(world_revision: str, sim_id: str, offset: int = 0, limit: int = 20) -> dict:
        """List installed native skill tunings and whether the selected Sim has each skill."""
        return command("sim_skill_catalog", world_revision, sim_id=sim_id, offset=offset, limit=limit)

    @api.operation("sim_skill_set", scope="live")
    def sim_skill_set(world_revision: str, sim_id: str, skill_id: str, expected_revision: str,
                      level: int, allow_new: bool = False) -> dict:
        """Set the Sim's exact native skill level, with explicit permission to add an unlearned skill."""
        _integer(level, 1, 1000000, "Skill level")
        _bool(allow_new, "Allow learning the skill")
        return command("sim_skill_set", world_revision, sim_id=sim_id, skill_id=skill_id,
                       level=level, expected_revision=expected_revision, allow_new=allow_new)

    @api.operation("sim_motives")
    def sim_motives(world_revision: str, sim_id: str) -> dict:
        """Read the selected Sim's visible native motives with values, bounds and a revision."""
        return command("sim_motives", world_revision, sim_id=sim_id)

    @api.operation("sim_motive_set", scope="live")
    def sim_motive_set(world_revision: str, sim_id: str, motive_id: str, expected_revision: str,
                       value: float) -> dict:
        """Set one exact visible native motive to a value within the current bounds."""
        return command("sim_motive_set", world_revision, sim_id=sim_id, motive_id=motive_id,
                       expected_revision=expected_revision, value=value)

    @api.operation("sim_relationships")
    def sim_relationships(world_revision: str, sim_id: str, offset: int = 0, limit: int = 20) -> dict:
        """List the exact Sim's existing relationship counterparts and default native track scores."""
        return command("sim_relationships", world_revision, sim_id=sim_id, offset=offset, limit=limit)

    @api.operation("sim_relationship_tracks")
    def sim_relationship_tracks(world_revision: str, sim_id: str, target_sim_id: str,
                                offset: int = 0, limit: int = 20) -> dict:
        """List the visible native relationship tracks already present between the selected Sims."""
        return command("sim_relationship_tracks", world_revision, sim_id=sim_id,
                       target_sim_id=target_sim_id, offset=offset, limit=limit)

    @api.operation("sim_relationship_track")
    def sim_relationship_track(world_revision: str, sim_id: str, target_sim_id: str,
                               track_id: str | None = None) -> dict:
        """Read one exact existing visible relationship track and revision for a pair of Sims."""
        return command("sim_relationship_track", world_revision, sim_id=sim_id,
                       target_sim_id=target_sim_id, track_id=track_id)

    @api.operation("sim_relationship_set", scope="live")
    def sim_relationship_set(world_revision: str, sim_id: str, target_sim_id: str, track_id: str,
                             expected_revision: str, value: float) -> dict:
        """Set the native score of one identified existing relationship track between the given Sims."""
        return command("sim_relationship_set", world_revision, sim_id=sim_id, target_sim_id=target_sim_id,
                       track_id=track_id, expected_revision=expected_revision, value=value)

    @api.operation("sim_inventory")
    def sim_inventory(world_revision: str, sim_id: str, offset: int = 0, limit: int = 20) -> dict:
        """Inspect exact visible native inventory objects and stack quantities for the selected Sim."""
        return command("sim_inventory", world_revision, sim_id=sim_id, offset=offset, limit=limit)

    @api.operation("sim_progression")
    def sim_progression(world_revision: str, sim_id: str) -> dict:
        """Read the Sim's existing careers, levels, and active aspiration milestones and objectives."""
        return command("sim_progression", world_revision, sim_id=sim_id)

    @api.operation("sim_career_promote", scope="live")
    def sim_career_promote(world_revision: str, sim_id: str, career_id: str, expected_revision: str) -> dict:
        """Promote one exact eligible career by one level within its current native branch."""
        return command("sim_career_promote", world_revision, sim_id=sim_id,
                       career_id=career_id, expected_revision=expected_revision)

    @api.operation("sim_aspiration_complete_objective", scope="live")
    def sim_aspiration_complete_objective(world_revision: str, sim_id: str, aspiration_id: str,
                                          objective_id: str, expected_revision: str) -> dict:
        """Complete one exact outstanding objective in the current aspiration milestone."""
        return command("sim_aspiration_complete_objective", world_revision, sim_id=sim_id,
                       aspiration_id=aspiration_id, objective_id=objective_id,
                       expected_revision=expected_revision)

    @api.operation("interaction_status")
    def interaction_status(world_revision: str, sim_id: str) -> dict:
        """Inspect the selected game's running and queued interactions with a revision."""
        return command("interaction_status", world_revision, sim_id=sim_id)

    @api.operation("interaction_cancel", scope="live")
    def interaction_cancel(world_revision: str, sim_id: str, interaction_id: str, expected_revision: str) -> dict:
        """Request native user cancellation of one exact interaction belonging to the selected Sim."""
        return command("interaction_cancel", world_revision, sim_id=sim_id,
                       interaction_id=interaction_id, expected_revision=expected_revision)

    @api.operation("interaction_choices")
    def interaction_choices(world_revision: str, sim_id: str, target_kind: Target, target_id: str,
                            offset: int = 0, limit: int = 20) -> dict:
        """Inspect available direct pie-menu choices for the active Sim and one exact target."""
        return command("interaction_choices", world_revision, sim_id=sim_id,
                       target_kind=target_kind, target_id=target_id, offset=offset, limit=limit)

    @api.operation("interaction_choose", scope="live")
    def interaction_choose(world_revision: str, sim_id: str, target_kind: Target, target_id: str,
                           affordance_id: str, expected_revision: str) -> dict:
        """Submit a native tested choice for the active Sim and exact current target."""
        return command("interaction_choose", world_revision, sim_id=sim_id, target_kind=target_kind,
                       target_id=target_id, affordance_id=affordance_id, expected_revision=expected_revision)
