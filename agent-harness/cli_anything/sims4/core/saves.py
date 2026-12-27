"""Typed native save inspection, patch authoring and lossless copy publication."""
from __future__ import annotations
import base64
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Literal
from uuid import uuid4

from cli_anything.sims4.core.project import key, page
from cli_anything.sims4.utils.sims4_backend import Context, label, plain, checksum


SLOT = re.compile(r"Slot_[a-f0-9]{8}\.save(?:\.(?:day\.|week\.)?ver\d+)?", re.I)
CHILD = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,66}\.save")
Source = Literal["test", "original", "copies"]


def register(api: Any, ctx: Context) -> None:
    def directory(source: Source) -> Path:
        if source == "copies":
            return plain(ctx.workspace, directory=True)
        profile = ctx.profile if source == "test" else ctx.original
        if not profile:
            raise ValueError("Profile not bound.")
        return plain(profile / "saves", directory=True)

    def file(name: str, source: Source) -> Path:
        if not (CHILD if source == "copies" else SLOT).fullmatch(name):
            raise ValueError("Select one save from the configured library.")
        return plain(directory(source) / label(name))

    def out(name: str) -> Path:
        if not CHILD.fullmatch(name):
            raise ValueError("Use a new name ending in .save.")
        return ctx.project(name, new=True)

    def run(cmd: str, *args: object) -> Any:
        return ctx.native("save_editor", cmd, *args)

    def publish(command: str, src: Path, dest: Path, revision: str, item: dict | list) -> dict:
        key(revision)
        raw = json.dumps(item, allow_nan=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError("The reviewed edit set exceeds 4 MiB. No output created.")
        record = plain(ctx.scratch, directory=True) / ("edit-" + uuid4().hex + ".json")
        with record.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        return run(command, src, dest, revision, record)

    @api.operation("save_draft")
    def draft(save: str, selection: Literal["all", "sim", "household", "sims"] = "all",
              ids: list[str] | None = None, source: Source = "test", offset: int = 0, count: int = 50) -> dict:
        """Open all Sims, a household or selected Sims as one native draft. Return a page of slot selectors."""
        identifiers = ids or []
        if ((selection == "all" and identifiers) or (selection == "sims" and not identifiers)
                or (selection in ("sim", "household") and len(identifiers) != 1)):
            raise ValueError("Choose the matching number of native identifiers.")
        if any(not re.fullmatch(r"(?:0x[0-9A-Fa-f]{1,16}|[0-9]{1,20})", s) for s in identifiers):
            raise ValueError("Use decimal or 0x-prefixed full native identifiers.")
        result = run("draft-inspect", file(save, source), selection, *identifiers)
        rows = result.pop("slots")
        result["source"].pop("path", None)
        return dict(result, **page(rows, offset, count))

    @api.operation("save_edit_batch", scope="project")
    def batch(save: str, revision: str, edits: list[dict], output: str, source: Source = "test") -> dict:
        """Publish ordered, exact Sim/form/slot edits as one verified new save. Any conflict aborts all edits."""
        if not edits:
            raise ValueError("Select at least one edit.")
        for item in edits:
            if set(item) != {"sim_id", "expected_sim_revision", "form", "operation"}:
                raise ValueError("Each change needs its Sim ID, revision, form and operation.")
            if not isinstance(item["operation"], dict) or item["operation"].get("kind") not in (
                    "set_skin_tone", "set_outfit_part", "set_outfit_color_shift"):
                raise ValueError("Use a supported appearance operation.")
        return publish("edit-batch", file(save, source), out(output), revision, edits)

    @api.operation("save_copy_part", scope="project")
    def copy_part(save: str, revision: str, from_slot: dict, to_slot: dict, output: str,
                  source: Source = "test") -> dict:
        """Copy one CAS part between exact compatible save_draft selectors in the same save copy."""
        return publish("copy-part", file(save, source), out(output), revision, {"from": from_slot, "to": to_slot})

    @api.operation("save_browse")
    def browse(source: Source = "test", offset: int = 0, count: int = 25) -> dict:
        """List gameplay slots and backups or isolated save copies. Read only."""
        folder = directory(source)
        names = sorted(p.name for p in folder.iterdir()
                       if (CHILD if source == "copies" else SLOT).fullmatch(p.name) and p.is_file())
        listing = page(names, offset, count)
        rows = []
        for name in listing["items"]:
            try:
                f = file(name, source)
                info = f.stat()
                rows.append(dict(name=name, bytes=info.st_size, revision=checksum(f),
                                 modified_ns=str(info.st_mtime_ns)))
            except (OSError, ValueError):
                rows.append(dict(name=name, error="Unavailable or redirected file."))
        return {**listing, "items": rows, "source": source}

    @api.operation("save_inspect")
    def inspect(save: str, source: Source = "test") -> dict:
        """Read the native save revision, household and Sim index."""
        return run("inspect", file(save, source))

    @api.operation("save_search")
    def search(save: str, query: str, source: Source = "test") -> dict:
        """Find matching Sims or households by ID or name, preserving full-width identifiers."""
        return run("search", file(save, source), query)

    @api.operation("save_sim")
    def sim(save: str, sim_id: str, source: Source = "test") -> dict:
        """Read the selected Sim's base, occult forms, outfits, genetics and exact revisions."""
        return run("sim", file(save, source), sim_id)

    @api.operation("save_native_sim")
    def native_sim(save: str, sim_id: str, source: Source = "test") -> dict:
        """Return the verified original SimData wire bytes as base64, including unknown fields."""
        result = run("native-sim", file(save, source), sim_id)
        raw = bytes(result.pop("bytes"))
        if hashlib.sha256(raw).hexdigest() != result["sim_revision"]:
            raise ValueError("Native Sim hash mismatch.")
        return dict(result, encoding="base64", native_bytes=len(raw), base64=base64.b64encode(raw).decode("ascii"))

    @api.operation("save_validate")
    def validate(save: str, source: Source = "test") -> dict:
        """Report DBPF and modeled Sim/appearance issues. A result with valid=false needs review."""
        return run("validate", file(save, source))

    @api.operation("save_compare")
    def compare(before: str, after: str, source: Source = "test", destination: Source = "copies") -> dict:
        """Compare record-level revisions, household membership and identities in two save files."""
        return run("compare", file(before, source), file(after, destination))

    @api.operation("save_copy", scope="project")
    def copy(save: str, revision: str, output: str, source: Source = "test") -> dict:
        """Make a byte-exact, verified save copy under an unused workspace name."""
        return run("copy", file(save, source), out(output), key(revision))

    @api.operation("save_edit", scope="project")
    def edit(save: str, revision: str, sim_id: str, sim_revision: str,
             operation: Literal["set_outfit_part", "set_outfit_color_shift", "set_skin_tone"],
             replacement: str, output: str, source: Source = "test", form_index: int = -1,
             occult_type: int | None = None, outfit_id: str = "", part_index: int = -1,
             body_type: int = -1, expected_part: str = "", expected_value: str | None = None) -> dict:
        """Change one verified base or occult lane in a new save copy. Originals cannot be overwritten."""
        if form_index < -1 or (form_index == -1) != (occult_type is None):
            raise ValueError("Select base (-1) or provide both the form index and its occult type.")
        lane = ({"kind": "base"} if form_index == -1 else
                {"kind": "occult", "index": form_index, "occult_type": occult_type})
        patch = {"kind": operation}
        if operation == "set_skin_tone":
            if outfit_id or part_index != -1 or body_type != -1 or expected_part:
                raise ValueError("Skin tone cannot target an outfit.")
            patch.update(expected_skin_tone=expected_value, skin_tone=replacement)
        else:
            if not outfit_id or min(part_index, body_type) < 0 or not expected_part:
                raise ValueError("Supply the exact outfit, part index, body type and current part.")
            patch.update(outfit_id=outfit_id, part_index=part_index, expected_body_type=body_type,
                         expected_cas_part_id=expected_part)
            if operation == "set_outfit_part":
                if expected_value is not None:
                    raise ValueError("For a part change supply expected_part only.")
                patch["cas_part_id"] = replacement
            else:
                if not expected_value:
                    raise ValueError("A color edit needs the previous packed value.")
                patch.update(expected_color_shift=expected_value, color_shift=replacement)
        src, dest = file(save, source), out(output)
        item = {"sim_id": sim_id, "expected_sim_revision": key(sim_revision), "form": lane, "operation": patch}
        return publish("edit", src, dest, revision, item)
