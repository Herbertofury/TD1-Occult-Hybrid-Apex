"""Pair with game CAS and review an exact part without replacing a Sim."""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Literal
from uuid import uuid4

from cli_anything.sims4.core.game import bound, running
from cli_anything.sims4.core.menus import _write
from cli_anything.sims4.core.project import key
from cli_anything.sims4.utils.sims4_backend import Context, plain, strict_json


def _digest(observation: dict) -> str:
    return hashlib.sha256(json.dumps(observation, separators=(",", ":"),
                                     sort_keys=True).encode("utf-8")).hexdigest()


def _pair(ctx: Context) -> str:
    bound(ctx)
    marker = plain(ctx.profile / "ExternalCAS-CAS" / "pairing")
    if marker.stat().st_size != 32 or marker.stat().st_nlink != 1:
        raise ValueError("The current CAS pairing has changed.")
    value = marker.read_text(encoding="ascii")
    if not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("Invalid local CAS pairing.")
    return value


def register(api: Any, ctx: Context) -> None:
    def request(command: str, *args: object):
        session = _pair(ctx)
        result = ctx.native("cas_link", command, "--profile", ctx.profile, "--session", session, *args)
        if _pair(ctx) != session:
            raise ValueError("CAS reconnected during this read. Refresh the current owner.")
        return result

    @api.operation("link_cas_pair", scope="live")
    def pair(pid: int) -> dict:
        """Invite the matched Apex CAS publisher. Observe separately before using any Sim identity."""
        running(ctx, pid)
        result = ctx.native("cas_link", "pair", "--profile", ctx.profile)
        if result.get("session") != _pair(ctx):
            raise RuntimeError("New CAS invitation not confirmed.")
        return {"invited": True, "observed": False, "pid": pid}

    @api.operation("link_cas_observe")
    def observe(pid: int) -> dict:
        """Read a paired game CAS observation and its exact coverage. Never infer CAS from Live."""
        running(ctx, pid)
        observation = request("observe")
        revision = _digest(observation)
        observation.pop("session_nonce", None)
        return dict(observation, revision=revision, write_authority=False)

    @api.operation("link_cas_color_review", scope="preview")
    def review(pid: int, expected_revision: str, sim_id: str, origin: Literal["tray", "save", "live"],
               source_revision: str, part: str, body_type: int, layer: int, before: str, after: str) -> dict:
        """Prepare a target-specific packed-color review. Publishing a review never mutates the game."""
        observation = observe(pid)
        target = observation.get("target")
        if (not target or target["sim_id"] != sim_id or observation["revision"] != key(expected_revision)
                or observation.get("state") != "Active" or not observation["coverage"]["outfit_parts_complete"]):
            raise ValueError("The selected Sim, form, outfit or revision no longer matches.")
        if not all(re.fullmatch(r"(?:0x)?[a-fA-F0-9]{16}", v) for v in (part, before, after)):
            raise ValueError("Use 16 hexadecimal digits for each native part and packed value.")
        if not 0 <= body_type <= 0xffffffff or not 0 <= layer <= 0xffffffff:
            raise ValueError("Body type or layer is outside the native range.")
        folder = ctx.scratch / ("color-review-" + uuid4().hex)
        folder.mkdir()
        target_file = folder / "target.json"
        _write(target_file, target, exclusive=True)
        binding = request("bind", "--target", target_file, "--origin", origin, "--source-revision", key(source_revision))
        binding_file = folder / "binding.json"
        _write(binding_file, binding, exclusive=True)
        result = request("prepare-color", "--binding", binding_file, "--part", part,
                         "--body-type", body_type, "--layer", layer, "--before", before, "--after", after)
        if observe(pid)["revision"] != expected_revision:
            raise ValueError("The CAS observation moved during review. No game change was sent.")
        _write(folder / "plan.json", result["plan"], exclusive=True)
        return {"review": key(result["review"]), "target": target, "part": part, "layer": layer,
                "before": before, "after": after, "game_modified": False,
                "write_authority": False, "source_revision": source_revision}
