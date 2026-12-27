"""File-bound Quick Sync shared by the CLI, MCP, HTTP, and Python SDK."""
from __future__ import annotations

import json
import os
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from cli_anything.sims4.utils.sims4_backend import Context, label, plain


Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
SimId = Annotated[str, Field(pattern=r"^(0x[0-9A-Fa-f]{1,16}|[0-9]{1,20})$")]
Index = Annotated[int, Field(ge=0)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CopyDocument(_Input):
    kind: Literal["save", "tray"]
    name: str
    revision: Revision


class BaseForm(_Input):
    kind: Literal["base"]


class OccultForm(_Input):
    kind: Literal["occult"]
    index: Index
    occult_type: Annotated[int, Field(ge=0, le=0xFFFFFFFF)] | None


class OutfitSelector(_Input):
    index: Index
    id: SimId
    revision: Revision


class TransferSelector(_Input):
    document: CopyDocument
    sim_id: SimId
    sim_revision: Revision
    form: Annotated[BaseForm | OccultForm, Field(discriminator="kind")]
    form_revision: Revision
    outfit: OutfitSelector | None = None


class RowDecision(_Input):
    id: Annotated[str, Field(min_length=1, max_length=4096)]
    decision: Literal["keep_current", "apply_new"]


def register(api: Any, ctx: Context) -> None:
    def reference(document: CopyDocument | dict) -> dict:
        document = CopyDocument.model_validate(document)
        name = label(document.name)
        if document.kind == "save":
            if not name.lower().endswith(".save"):
                raise ValueError("Select a named .save copy in the configured workspace.")
            plain(plain(ctx.workspace, directory=True) / name)
        else:
            ctx.project(name)
        return document.model_dump(mode="json")

    def selector(value: TransferSelector | dict) -> dict:
        value = TransferSelector.model_validate(value)
        return dict(value.model_dump(mode="json"), document=reference(value.document))

    def native(operation: str, **fields: object) -> dict:
        request = json.dumps({"operation": operation, **fields},
                             allow_nan=False, separators=(",", ":")).encode("utf-8")
        if len(request) > 4 * 1024 * 1024:
            raise ValueError("The Quick Sync request exceeds 4 MiB.")
        return ctx.native("transfer", stdin=request)

    def endpoints(source: TransferSelector, current: TransferSelector,
                  base: TransferSelector | None) -> dict:
        return {"source": selector(source), "current": selector(current),
                "base": selector(base) if base is not None else None}

    @api.operation("transfer_inspect")
    def inspect(document: CopyDocument, sim_id: SimId) -> dict:
        """Read exact Sim, form, and outfit selectors from a named native copy."""
        return native("inspect", document=reference(document), sim_id=sim_id)

    @api.operation("transfer_review")
    def review(source: TransferSelector, current: TransferSelector,
               base: TransferSelector | None = None) -> dict:
        """Review field-by-field copy or three-way merge and return its pinned revision."""
        return native("review", **endpoints(source, current, base))

    @api.operation("transfer_apply", scope="project")
    def apply(source: TransferSelector, current: TransferSelector, review_revision: Revision,
              decisions: list[RowDecision], output: str,
              base: TransferSelector | None = None) -> dict:
        """Publish a verified new native copy using explicit decisions from one exact review."""
        pins = endpoints(source, current, base)
        destination = pins["current"]["document"]
        output = label(output)
        if destination["kind"] == "save" and not output.lower().endswith(".save"):
            raise ValueError("Use an unused output name ending in .save.")
        target = ctx.project(output, new=True)
        choices = [RowDecision.model_validate(decision).model_dump(mode="json")
                   for decision in decisions]
        try:
            published = native("apply", **pins, review_revision=review_revision,
                               output=output, decisions=choices)
        except ValueError as error:
            if os.path.lexists(target):
                raise RuntimeError("An output appeared without a verified receipt. Inspect it before retrying.") from error
            raise
        if not published.get("undo_redo_verified") or not published.get("reopened_byte_exact"):
            raise RuntimeError("Native Quick Sync publication lacks exact recovery and readback evidence.")
        if destination["kind"] == "tray":
            try:
                api.history.snapshot(destination["name"], destination["revision"])
                api.history.snapshot(output, published["revision"], destination["name"])
            except (ValueError, OSError) as error:
                raise RuntimeError("The new Tray copy was verified but its history could not be recorded.") from error
        return published
