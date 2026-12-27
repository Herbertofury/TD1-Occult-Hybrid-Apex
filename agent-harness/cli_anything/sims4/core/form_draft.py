"""Detached, immutable External CAS appearance versions via the reviewed Rust editor."""
from __future__ import annotations

import json
import ntpath
import os
import re
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from ..utils.sims4_backend import Context, checksum, plain

SHA = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
NativeID = Annotated[str, Field(pattern=r"^(0[xX][a-fA-F0-9]{1,16}|0|[1-9][0-9]{0,19})$")]
Index = Annotated[int, Field(ge=0, le=4294967295)]
SourceName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][A-Za-z0-9_-]{0,63}$")]
DraftName = Annotated[str, Field(pattern=r"^[A-Za-z0-9][a-zA-Z0-9_. -]{0,80}\.casappearance$")]
BranchID = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


def _exact_flag(value):
    if type(value) is not int:
        raise ValueError("A form flag must be an integer.")
    return value


FormFlag = Annotated[Literal[1, 2, 4, 8, 16, 32, 64], BeforeValidator(_exact_flag)]


class Exact(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Source(Exact):
    save: str
    save_sha256: SHA
    export: str
    export_sha256: SHA
    sim_id: NativeID


class Archive(Exact):
    name: DraftName
    sha256: SHA
    revision: SHA


class RowLocation(Exact):
    outfit_index: Index
    part_index: Index


class AllRows(Exact):
    kind: Literal["all"]


class SelectedRows(Exact):
    kind: Literal["rows"]
    rows: Annotated[list[RowLocation], Field(min_length=1, max_length=8192)]


class FieldTarget(Exact):
    row: RowLocation
    field: Literal["part", "brightness", "saturation", "hue", "opacity"]


class Decision(Exact):
    key: FieldTarget
    choice: Literal["keep_current", "apply_incoming"]


RowScope = SelectedRows | AllRows
Choices = Annotated[list[Decision], Field(max_length=40960)]


class NativePart(Exact):
    part_id: NativeID
    body_type: Index
    color_shift: NativeID | None = None
    object_id: NativeID | None = None
    layer_id: Index | None = None


class Packed(Exact):
    kind: Literal["packed"]
    value: NativeID


class Channel(Exact):
    kind: Literal["channel"]
    channel: Literal["brightness", "saturation", "hue", "opacity"]
    bits: Annotated[int, Field(ge=0, le=65535)]


class Outfit(Exact):
    outfit_index: Index
    outfit_id: NativeID
    outfit_sha256: SHA


class RowTarget(Outfit):
    part_index: Index
    expected: NativePart


class Changes(Exact):
    part_id: NativeID | None = None
    color: Packed | Channel | None = None


class SelectedRow(Changes):
    target: RowTarget


class OutfitRow(Changes):
    part_index: Index


class Selection(Exact):
    kind: Literal["rows"]
    rows: Annotated[list[SelectedRow], Field(min_length=1, max_length=8192)]


class Whole(Exact):
    kind: Literal["whole_outfit"]
    outfit: Outfit
    rows: Annotated[list[OutfitRow], Field(min_length=1, max_length=8192)]


def _file(ctx, name, ext, *, fresh=False):
    if (not re.fullmatch(r"[A-Za-z0-9][a-zA-Z0-9_. -]{0,95}", name) or
            not name.lower().endswith(ext) or ntpath.isreserved(name)):
        raise ValueError("Use a single local filename ending in " + ext)
    path = ctx.workspace / name
    if fresh:
        if os.path.lexists(path):
            raise ValueError("A new version requires an unused output name.")
        return path
    if plain(path).stat().st_nlink != 1:
        raise ValueError("Branch inputs must be independent local files.")
    return path


def _run(ctx: Context, source_id: str, op: str, **params) -> dict:
    pins = ctx.pins.get("form_draft_sources")
    if type(pins) is not dict or source_id not in pins:
        raise ValueError("Choose a configured offline form source.")
    source = Source.model_validate(pins[source_id]).model_dump()
    _file(ctx, source["save"], ".save")
    _file(ctx, source["export"], ".json")
    for role in ("archive", "incoming", "current"):
        if role in params:
            _file(ctx, params[role]["name"], ".casappearance")
    output = params.get("output")
    ext = ".json" if params.get("format") == "typed_payload" else ".casappearance"
    if output is not None:
        _file(ctx, output, ext, fresh=True)
    request = json.dumps(dict(schema="external-cas/form-draft-command/1", source=source,
                              command=dict(op=op, **params)), separators=(",", ":"), allow_nan=False).encode()
    if len(request) > 4 * 1024 * 1024:
        raise ValueError("Split this request into smaller selections.")
    result = ctx.native("form_draft", stdin=request)
    ctx.revalidate()
    if not isinstance(result, dict):
        raise RuntimeError("Invalid detached editor receipt.")
    if output is not None:
        receipt = result.get("output", {})
        path = _file(ctx, output, ext)
        if (receipt.get("name") != output or receipt.get("sha256") != checksum(path)
                or not re.fullmatch(r"[a-f0-9]{64}", str(result.get("revision", "")))):
            raise RuntimeError("New output could not be verified. Inspect its receipt before another action.")
    return dict(result, source_id=source_id, scope="detached-appearance", live_mutation=False,
                save_file_written=False)


def register(api, ctx: Context):
    @api.operation("form_draft_inspect")
    def inspect(source_id: SourceName) -> dict:
        """Check a pinned save and sealed export, including any forms absent from the native save."""
        return _run(ctx, source_id, "inspect")

    @api.operation("form_draft_branch", scope="project")
    def branch(source_id: SourceName, form_flag: FormFlag,
               branch_id: BranchID, output: DraftName) -> dict:
        """Start an independent appearance journal for one verified form in a fresh file."""
        return _run(ctx, source_id, "branch", form_flag=form_flag, branch_id=branch_id, output=output)

    @api.operation("form_draft_restore")
    def restore(source_id: SourceName, archive: Archive) -> dict:
        """Reopen a hashed journal and verify its full history, outfit identities and rows."""
        return _run(ctx, source_id, "restore", archive=archive)

    @api.operation("form_draft_review")
    def review(source_id: SourceName, archive: Archive, edits: Selection | Whole) -> dict:
        """Preview exact affected rows and obtain a proof for one, several or all rows of an outfit."""
        return _run(ctx, source_id, "review", archive=archive, edits=edits)

    @api.operation("form_draft_apply", scope="project")
    def apply(source_id: SourceName, archive: Archive, edits: Selection | Whole,
              review_sha256: SHA, output: DraftName) -> dict:
        """Recompute the reviewed changes and publish a separate recoverable revision."""
        return _run(ctx, source_id, "apply", archive=archive, edits=edits,
                    review_sha256=review_sha256, output=output)

    @api.operation("form_draft_undo", scope="project")
    def undo(source_id: SourceName, archive: Archive, output: DraftName) -> dict:
        """Undo one accepted branch transaction into a new file while preserving redo history."""
        return _run(ctx, source_id, "undo", archive=archive, output=output)

    @api.operation("form_draft_redo", scope="project")
    def redo(source_id: SourceName, archive: Archive, output: DraftName) -> dict:
        """Reapply the next branch transaction and keep the original history file intact."""
        return _run(ctx, source_id, "redo", archive=archive, output=output)

    @api.operation("form_draft_export", scope="project")
    def export(source_id: SourceName, archive: Archive, format: Literal["archive", "typed_payload"],
               output: str) -> dict:
        """Write a verified appearance journal or lossless typed payload to a fresh local file."""
        return _run(ctx, source_id, "export", archive=archive, format=format, output=output)

    @api.operation("form_draft_rebase_review")
    def rebase_review(source_id: SourceName, current: Archive, incoming: Archive, scope: RowScope,
                      choices: Choices) -> dict:
        """Compare two detached branches with their verified base. Pass an empty choice list to inspect conflicts."""
        return _run(ctx, source_id, "rebase_review", current=current, incoming=incoming, scope=scope,
                    choices=choices)

    @api.operation("form_draft_rebase_apply", scope="project")
    def rebase_apply(source_id: SourceName, current: Archive, incoming: Archive, scope: RowScope,
                     choices: Choices, review_sha256: SHA, preview_sha256: SHA, output: DraftName) -> dict:
        """Publish only the reviewed part and channel decisions as a new undoable branch revision."""
        return _run(ctx, source_id, "rebase_apply", current=current, incoming=incoming,
                    scope=scope, choices=choices, review_sha256=review_sha256,
                    preview_sha256=preview_sha256, output=output)
