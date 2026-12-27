"""Lossless, immutable Tray projects with named revision history."""
from __future__ import annotations

import re
from typing import Any

from cli_anything.sims4.utils.sims4_backend import Context, plain, label

HEX = re.compile(r"[0-9a-fA-F]{16}")
SHA = re.compile(r"[a-f0-9]{64}")


def key(value: str) -> str:
    if not SHA.fullmatch(value):
        raise ValueError("Use the exact 64-character revision or selection key.")
    return value


def page(rows: list, offset: int, count: int) -> dict:
    if offset < 0 or not 1 <= count <= 100:
        raise ValueError("Use a nonnegative offset and a count between 1 and 100.")
    return {"total": len(rows), "offset": offset,
            "next": offset + count if offset + count < len(rows) else None,
            "items": rows[offset:offset + count]}


def register(api: Any, ctx: Context) -> None:
    def library():
        if not ctx.tray:
            raise ValueError("No Tray source was configured.")
        return plain(ctx.tray, directory=True)

    @api.operation("household_list")
    def list_profiles(query: str = "", offset: int = 0, count: int = 30) -> dict:
        """Find source households by name. Import keys identify complete file groups only."""
        data = ctx.native("editor", "list", library())
        groups = data.pop("groups")
        result = page([g for g in groups if query.casefold() in (g.get("name") or "").casefold()],
                      offset, count)
        result["groups"] = result.pop("items")
        return {**data, **result}

    @api.operation("household_import", scope="project")
    def create(group_key: str, project: str) -> dict:
        """Copy one complete Tray group to an unused project and verify original document hashes."""
        result = ctx.native("editor", "import", library(), key(group_key), ctx.project(project, True))
        api.history.snapshot(project, result["revision"])
        return dict(result, project=project)

    @api.operation("project_status")
    def info(project: str) -> dict:
        """Reopen a native project. Inspect source conflicts and actual Sim and occult lanes."""
        return ctx.native("editor", "inspect", ctx.project(project))

    @api.operation("project_slots")
    def slots(project: str, offset: int = 0, count: int = 20, sim_id: str = "",
              form_index: int = -2, outfit_id: str = "", category: str = "", body_type: int = -1) -> dict:
        """List bound outfit slots. Form -2 selects all, -1 the base, 0 or greater an exact stored form."""
        if form_index < -2 or body_type < -1:
            raise ValueError("Invalid form or body type.")
        data = ctx.native("editor", "slots", ctx.project(project))
        hits = [
            row for row in data["slots"]
            if (not sim_id or row["sim_id"] == sim_id)
            and (not outfit_id or row["outfit_id"] == outfit_id)
            and (not category or row["category"] == category)
            and (body_type == -1 or row["body_type"] == body_type)
            and (form_index == -2 or row["form_index"] == (None if form_index == -1 else form_index))
        ]
        result = page(hits, offset, count)
        result["slots"] = result.pop("items")
        return dict(result, revision=data["revision"])

    def save(command: str, project: str, revision: str, output: str, *args: str) -> dict:
        saved = ctx.native("editor", command, ctx.project(project), key(revision), *args,
                           ctx.project(output, True))
        if not saved.get("reopened_byte_exact") or not saved.get("undo_redo_verified"):
            raise RuntimeError("The native edit lacks byte-exact recovery evidence.")
        api.history.snapshot(project, revision)
        api.history.snapshot(output, saved["revision"], project)
        return dict(saved, project=output, parent=project)

    @api.operation("color_edit", scope="project")
    def color_edit(project: str, revision: str, slot: str, before: str, after: str,
                   output: str, materialize_missing: bool = False) -> dict:
        """Write one exact packed color to a new revision. An absent array requires explicit opt-in."""
        if not HEX.fullmatch(after) or not (HEX.fullmatch(before) or
                                          (before == "absent" and materialize_missing)):
            raise ValueError("Expected 16 hexadecimal digits or an explicitly materialized absent color.")
        return save("color", project, revision, output, key(slot), before, after)

    @api.operation("part_copy", scope="project")
    def copy_part(project: str, revision: str, source_slot: str, target_slot: str, output: str) -> dict:
        """Copy one compatible part between exact slots. Preserve the target's other data."""
        return save("copy-part", project, revision, output, key(source_slot), key(target_slot))

    @api.operation("tray_export", scope="project")
    def export(project: str, revision: str, output: str) -> dict:
        """Write and re-read a complete set of native files outside the game's Tray."""
        result = ctx.native("editor", "export", ctx.project(project), key(revision), ctx.project(output, True))
        if not result["export"]["verified"]:
            raise RuntimeError("Export verification did not complete.")
        return result

    @api.operation("project_history")
    def history(seat: str = "default") -> dict:
        """Show the current project, generation, parent and branches of one independent selection."""
        return api.history.head(label(seat))

    @api.operation("project_open", scope="project")
    def open_project(project: str, generation: int, seat: str = "default") -> dict:
        """Verify a native project and attach it to a selected history at the observed generation."""
        return api.history.select(seat, generation, project)

    @api.operation("project_undo", scope="project")
    def undo(generation: int, seat: str = "default") -> dict:
        """Move one selection to its verified parent without discarding any newer branches."""
        return api.history.undo(seat, generation)

    @api.operation("project_redo", scope="project")
    def redo(generation: int, branch: str, seat: str = "default") -> dict:
        """Select one of the current project's direct revisions after native validation."""
        return api.history.redo(seat, generation, branch)
