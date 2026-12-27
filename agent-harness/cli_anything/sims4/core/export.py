"""Publish real CAS backbuffers and compare their decoded pixels."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageChops

from ..utils import preview_bundle as bundles


SOFTWARE = "sims4"
RECIPES = {
    "internal-cas": "Apex native background DX11 backbuffer from an active CAS session",
    "external-cas": "External CAS native hidden viewport from a Tray project",
}
CONDITIONS = (
    "sim_id", "outfit", "sliders_sha256", "presets_sha256", "occult_form",
    "mods_sha256", "background", "camera", "lighting", "resolution", "graphics", "animation",
)
IMAGE_LIMIT = 256 * 1024 * 1024
PIXEL_LIMIT = 4096 * 4096
REPORT_LIMIT = 48 * 1024 * 1024


def _ordinary(path: Path, *, directory: bool = False) -> Path:
    """Check non-linked paths before opening or deriving a writable child."""
    path = path.absolute()
    for part in (path, *path.parents):
        try:
            item = part.lstat()
        except OSError as error:
            raise ValueError(f"Preview path is unavailable: {part}") from error
        if stat.S_ISLNK(item.st_mode) or getattr(item, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Preview paths must not cross reparse points: {part}")
        if part == path:
            valid = stat.S_ISDIR(item.st_mode) if directory else (
                stat.S_ISREG(item.st_mode) and item.st_nlink == 1
            )
            if not valid:
                raise ValueError(f"Unexpected preview file type or shared identity: {part}")
    return path.resolve(strict=True)


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _json(path: Path, limit: int = REPORT_LIMIT) -> dict:
    if _ordinary(path).stat().st_size > limit:
        raise ValueError(f"Preview JSON exceeds {limit} bytes: {path}")
    try:
        def reject_constant(value):
            raise ValueError(f"Invalid JSON numeric constant: {value}")

        with path.open("rb") as handle:
            raw = handle.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Preview JSON exceeded its bound after opening.")
        value = json.loads(raw, parse_constant=reject_constant)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise ValueError(f"Invalid preview JSON: {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def _digest(path: Path) -> str:
    with _ordinary(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _input(path: str, project: Path, limit: int) -> Path:
    supplied = Path(path)
    path = _ordinary(supplied if supplied.is_absolute() else project / supplied)
    if not 0 < path.stat().st_size <= limit:
        raise ValueError(f"Preview input size outside the allowed range: {path}")
    return path


def _image(path: Path) -> Image.Image:
    if _ordinary(path).stat().st_size > IMAGE_LIMIT:
        raise ValueError(f"Preview image exceeds the file size limit: {path}")
    try:
        with Image.open(path, formats=("BMP", "PNG")) as source:
            if (
                not 1 <= source.width <= 8192
                or not 1 <= source.height <= 8192
                or source.width * source.height > PIXEL_LIMIT
                or getattr(source, "n_frames", 1) != 1
            ):
                raise ValueError("Expected one bounded PNG or BMP frame.")
            return source.convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError(f"Unable to decode the full native capture: {path}") from error


def _copy(source: Path, destination: Path, limit: int) -> str:
    size = source.stat().st_size
    if not 0 < size <= limit:
        raise ValueError(f"Preview input exceeds the allowed size: {source}")
    with _ordinary(source).open("rb") as reader, destination.open("xb") as writer:
        remaining = size
        while remaining:
            chunk = reader.read(min(remaining, 1024 * 1024))
            if not chunk:
                break
            writer.write(chunk)
            remaining -= len(chunk)
        changed = remaining or reader.read(1)
    digest = _digest(destination)
    if changed or source.stat().st_size != size or digest != _digest(source):
        raise ValueError(f"Input changed while the preview was archived: {source}")
    return digest


def _state(evidence: str, project: Path) -> dict:
    if not evidence:
        return {}
    path = _input(evidence, project, 32768)
    data = _json(path, 32768)
    tags = data.get("state")
    if data.get("schema") != "sims4-preview-state/v1" or not isinstance(tags, dict):
        raise ValueError("Expected sims4-preview-state/v1 evidence with a state object.")
    if set(tags) - set(CONDITIONS):
        raise ValueError("State evidence has an unknown comparison field.")
    for key, value in tags.items():
        if key == "resolution":
            valid = isinstance(value, list) and len(value) == 2 and all(
                type(dimension) is int and 1 <= dimension <= 8192 for dimension in value
            )
        elif key == "camera" and isinstance(value, list):
            valid = len(value) == 6 and all(
                type(number) in (int, float) and -10000 <= number <= 10000 for number in value
            ) and value[2] > 0
        elif key.endswith("_sha256"):
            valid = isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)
        elif key == "sim_id":
            valid = isinstance(value, str) and re.fullmatch("[0-9]{1,20}", value) and 0 < int(value) < 2**64
        else:
            valid = isinstance(value, str) and 0 < len(value) <= 250 and value.isprintable()
        if not valid:
            raise ValueError(f"Invalid bounded comparison state: {key}")
    for key in ("image_sha256", "report_sha256"):
        value = data.get(key)
        if value is not None and (not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value)):
            raise ValueError(f"Invalid capture evidence digest: {key}")
    return {"path": path, "data": data, "tags": tags, "sha256": _digest(path)}


def _child_directory(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir(exist_ok=True)
    return _ordinary(path, directory=True)


def _preview_root(ctx, project: Path, *, create: bool = False) -> Path:
    scratch = _ordinary(Path(ctx.scratch), directory=True)
    for protected in (ctx.profile, ctx.original, ctx.game):
        if protected is not None and _inside(scratch, Path(protected).resolve()):
            raise ValueError("Preview scratch must be outside the game installation and both profiles.")
    names = ("previews", hashlib.sha256(os.fsencode(project)).hexdigest()[:20], SOFTWARE)
    if create:
        for name in names:
            scratch = _child_directory(scratch, name)
        return scratch
    root = scratch.joinpath(*names)
    if root.exists():
        return _ordinary(root, directory=True)
    return root


def _new_bundle(ctx, project: Path, recipe: str) -> Path:
    root = _child_directory(_preview_root(ctx, project, create=True), recipe)
    key = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    result = root / f"{key}_{uuid4().hex[:12]}_{recipe}"
    result.mkdir()
    (result / "artifacts").mkdir()
    return result


def _artifact(directory: Path, path: Path, artifact_id: str, role: str, label: str,
              size: tuple[int, int] | None = None) -> dict:
    dimensions = {"width": size[0], "height": size[1]} if size else {}
    return bundles.artifact_record(
        str(directory), str(path), artifact_id, role, "image" if size else "data", label,
        sha256=_digest(path), **dimensions
    )


def _publish(directory: Path, recipe: str, kind: str, source: dict, artifacts: list[dict],
             facts: dict, warnings: list[str], status: str = "ok",
             source_bundles: list[dict] | None = None) -> dict:
    summary = {
        "headline": f"{RECIPES[recipe]} retained" if kind == "capture" else "CAS pixel comparison",
        "facts": facts,
        "warnings": warnings,
    }
    manifest = bundles.finalize_bundle(
        str(directory), directory.name, kind, SOFTWARE, recipe, source, artifacts, summary,
        bundles.build_cache_key(SOFTWARE, recipe, kind, source["capture_fingerprint"]),
        {"entry_point": "cli-anything-sims4", "command": f"cli-anything-sims4 preview {kind}"},
        warnings=warnings, status=status, source_bundles=source_bundles,
    )
    return {
        "ok": True, "status": status, "bundle_id": directory.name, "bundle_dir": str(directory),
        "manifest_path": manifest["_manifest_path"], "summary_path": manifest["_summary_path"],
        "cached": False, **facts,
    }


def _run(command: list[str], directory: Path, log_name: str, timeout: int,
         env: dict[str, str] | None = None) -> int:
    with (directory / f"{log_name}.stdout").open("xb") as stdout, (
        directory / f"{log_name}.stderr"
    ).open("xb") as stderr:
        try:
            result = subprocess.run(
                command, cwd=directory, env=env, stdin=subprocess.DEVNULL, stdout=stdout,
                stderr=stderr, timeout=timeout, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError(f"{log_name} exceeded its deadline. Evidence remains at {directory}.") from error
        except OSError as error:
            raise ValueError(f"Could not start {log_name}. Evidence remains at {directory}.") from error
    return result.returncode


def _external(ctx, project: Path, output: Path, report: Path, tags: dict,
              timeout: int, profile_frames: int, include_profile_mods: bool) -> int:
    if ctx.external is None or ctx.game is None:
        raise ValueError("Fresh External CAS capture requires the registered executable and installed game.")
    external = _ordinary(Path(ctx.external))
    if external.name.casefold() != "external-cas.exe":
        raise ValueError("Expected the External CAS native executable.")
    game = _ordinary(Path(ctx.game), directory=True)
    native_project = _ordinary(project / "ExternalCasProject.json")
    project_before, binary_before = _digest(native_project), _digest(external)
    command = [
        str(external), "--project", str(project), "--sim-view", "--game-root", str(game),
        "--capture", str(output), "--report", str(report), "--hidden", "--exit-on-ready",
        "--profile-frames", str(profile_frames),
    ]
    if include_profile_mods:
        if ctx.profile is None or ctx.original is None:
            raise ValueError("Profile Mods require the marked disposable profile and original path.")
        _, _, profile = _marked_profile(ctx)
        mods = _ordinary(profile / "Mods", directory=True)
        command.extend(["--assets", str(mods), "--room-mods", str(mods)])
    camera = tags.get("camera")
    if isinstance(camera, list):
        command.extend(["--camera", ",".join(str(value) for value in camera)])
    runtime = _child_directory(_ordinary(Path(ctx.scratch), directory=True), "preview-runtime")
    runtime = _child_directory(runtime, "external-cas")
    env = dict(os.environ)
    env.update(
        LOCALAPPDATA=str(runtime),
        EXTERNAL_CAS_CATALOG_PATH=str(runtime / "catalog.sqlite"),
        EXTERNAL_CAS_PREPARED_PATH=str(runtime / "prepared.sqlite"),
    )
    for name in ("catalog.sqlite", "prepared.sqlite", "catalog.sqlite-wal", "catalog.sqlite-shm",
                 "prepared.sqlite-wal", "prepared.sqlite-shm"):
        path = runtime / name
        if path.exists() or path.is_symlink():
            _ordinary(path)
    code = _run(command, output.parent, "external-cas", timeout, env)
    if _digest(native_project) != project_before or _digest(external) != binary_before:
        raise ValueError("External CAS project manifest or executable changed during capture.")
    bundles.write_json(str(output.parent / "external-run.json"), {
        "command": command, "project_manifest_sha256": project_before,
        "executable_sha256": binary_before, "exit_code": code,
    })
    return code


def _marked_profile(ctx) -> tuple[Path, dict, Path]:
    import reusable_profile

    if ctx.state is None or ctx.profile is None or ctx.original is None:
        raise ValueError("Provide the registered disposable journal and both configured profile paths.")
    state = _ordinary(Path(ctx.state))
    _, journal, profile, original = reusable_profile.load(state)
    if profile.resolve() != Path(ctx.profile).resolve() or original.resolve() != Path(ctx.original).resolve():
        raise ValueError("The configured profiles do not match the registered disposable journal.")
    return state, journal, profile


def _internal_target(report: dict, sim_id: str) -> dict:
    client = report.get("client")
    if report.get("ok") is not True or not isinstance(client, dict) or client.get("scope") != "native-cas-client":
        raise ValueError("The marked game has no verified native CAS status for the requested Sim.")
    sim, outfit = client.get("sim"), client.get("outfit")
    if (
        not isinstance(sim, dict) or str(sim.get("simId")) != sim_id
        or not isinstance(outfit, dict)
        or not all(type(outfit.get(key)) is int for key in ("outfit_type", "outfit_index"))
    ):
        raise ValueError("The native CAS status does not confirm the requested Sim and outfit.")
    strip = client.get("form_strip")
    if isinstance(strip, dict) and (strip.get("gesture_pending") or strip.get("desired_owner_id")):
        raise ValueError("The native CAS form is still changing.")
    return {
        "sim_id": sim_id, "outfit": outfit,
        "selected_owner_id": strip.get("selected_owner_id") if isinstance(strip, dict) else None,
        "native_session": strip.get("session") if isinstance(strip, dict) else None,
        "menu_state": client.get("menu_state"),
        "native_occult_type": sim.get("occultType"), "native_occult_layer": sim.get("occultLayer"),
    }


def _internal(ctx, output: Path, report: Path, tags: dict, timeout: int) -> tuple[dict, list[Path]]:
    if "sim_id" not in tags:
        raise ValueError("Fresh internal CAS capture requires a tagged Sim ID.")
    state, journal, _ = _marked_profile(ctx)
    sim_id = tags["sim_id"]
    command = [sys.executable, "-B", str(ctx.apex / "tools" / "apex_cli.py")]
    before, after = (output.parent / f"cas-{stage}.json" for stage in ("before", "after"))
    def status(path: Path) -> dict:
        code = _run(
            [*command, "cas", "status", "--state", str(state), "--sim-id", sim_id,
             "--seconds", "10", "--output", str(path)],
            output.parent, path.stem, min(timeout, 25),
        )
        if code != 0:
            raise ValueError(f"CAS status was unverified. Evidence remains at {output.parent}.")
        return _internal_target(_json(path), sim_id)

    target = status(before)
    code = _run(
        [*command, "game", "capture", "--background", "--state", str(state), "--output", str(output)],
        output.parent, "apex-capture", timeout,
    )
    if code != 0 or not report.is_file():
        raise ValueError(f"Apex capture is unresolved. Evidence remains at {output.parent}.")
    if _json(report).get("test_token") != journal["token"]:
        raise ValueError("The capture receipt does not authenticate the marked disposable profile.")
    if status(after) != target:
        raise ValueError(f"CAS status changed across capture. Evidence remains at {output.parent}.")
    return target, [before, after]


def _native_facts(recipe: str, report: dict, image_sha: str, size: tuple[int, int]) -> tuple[dict, list[str]]:
    if recipe == "internal-cas":
        renderer = report.get("renderer_preparation")
        bootstrap = renderer.get("bootstrap") if isinstance(renderer, dict) else None
        if (
            report.get("schema") != 1 or report.get("operation") != "capture-game"
            or report.get("ok") is not True or report.get("capture_completed_verified") is not True
            or report.get("sha256") != image_sha
            or (report.get("width"), report.get("height")) != size
            or not isinstance(bootstrap, dict) or bootstrap.get("background") is not True
            or renderer.get("plain_backbuffer_only") is not True
        ):
            raise ValueError("Apex receipt does not bind this image to a completed background DX11 capture.")
        return {"backend": "Apex DX11 background backbuffer", "image_bound_by_backend": True}, []

    capture = report.get("capture")
    if (
        report.get("application") != "External CAS" or not isinstance(capture, dict)
        or capture.get("status") != "saved" or (capture.get("width"), capture.get("height")) != size
        or report.get("whole_sim_view") is not True
    ):
        raise ValueError("External CAS report does not describe a saved whole-Sim viewport of these dimensions.")
    character = report.get("native_character")
    identity = character.get("identity") if isinstance(character, dict) else None
    identity = identity if isinstance(identity, dict) else {}
    warnings = []
    if report.get("errors") or not identity or not report.get("project_native_files"):
        warnings.append("The native report did not qualify a complete project character render.")
    return {
        "backend": "External CAS native viewport", "image_bound_by_backend": False,
        "sim_id": str(identity["sim_id"]) if "sim_id" in identity else None,
        "native_sim_sha256": identity.get("native_sha256"), "outfit_index": identity.get("outfit_index"),
        "native_form_index": identity.get("form"), "camera": report.get("camera"),
        "native_character_qualified": isinstance(character, dict) and character.get("native_qualified") is True,
        "profile": report.get("profile"), "gpu_adapter": report.get("gpu_adapter"),
        "rendered_frames": report.get("rendered_frames"),
    }, warnings


def _capture(ctx, project: Path, recipe: str, evidence: str, image: str, report: str,
             timeout: int, profile_frames: int, include_profile_mods: bool) -> dict:
    if recipe not in RECIPES:
        raise ValueError(f"Unknown preview recipe: {recipe}")
    if bool(image) != bool(report):
        raise ValueError("Import requires both the existing native image and native report.")
    if not 1 <= timeout <= 600 or not 1 <= profile_frames <= 300:
        raise ValueError("Capture timeout must be 1–600 seconds and profile frames must be 1–300.")
    state = _state(evidence, project)
    tags = state.get("tags", {})
    suffix = ".bmp" if recipe == "internal-cas" else ".png"
    if image:
        image_input = _input(image, project, IMAGE_LIMIT)
        report_input = _input(report, project, REPORT_LIMIT)
        if image_input.suffix.lower() != suffix:
            raise ValueError(f"Expected a native {suffix} image for this recipe.")
    directory = _new_bundle(ctx, project, recipe)
    raw = directory / "artifacts" / f"native{suffix}"
    receipt = raw.with_suffix(".json")
    fresh = not image
    observed, extra, code = {}, [], 0
    if image:
        _copy(image_input, raw, IMAGE_LIMIT)
        _copy(report_input, receipt, REPORT_LIMIT)
    elif recipe == "external-cas":
        code = _external(ctx, project, raw, receipt, tags, timeout, profile_frames, include_profile_mods)
        extra.append(raw.parent / "external-run.json")
    else:
        observed, extra = _internal(ctx, raw, receipt, tags, timeout)

    frame = _image(raw)
    image_sha, report_sha = _digest(raw), _digest(receipt)
    for key, digest in (("image_sha256", image_sha), ("report_sha256", report_sha)):
        if state and state["data"].get(key) not in (None, digest):
            raise ValueError(f"State evidence does not match the retained {key}.")
    native, warnings = _native_facts(recipe, _json(receipt), image_sha, frame.size)
    native.update(observed)
    if code:
        warnings.append(f"External CAS exited with diagnostic failure {code}.")
    conflicts = []
    if "resolution" in tags and tags["resolution"] != list(frame.size):
        conflicts.append("resolution")
    if tags.get("sim_id") is not None and native.get("sim_id") not in (None, tags["sim_id"]):
        conflicts.append("sim_id")
    if isinstance(tags.get("camera"), list) and isinstance(native.get("camera"), dict):
        camera = native["camera"]
        coordinates = [camera.get(key) for key in ("yaw", "pitch", "distance")]
        if isinstance(camera.get("target"), list):
            coordinates += camera["target"]
        if len(coordinates) != 6 or not all(
            type(actual) in (int, float) and math.isclose(actual, expected, rel_tol=1e-5, abs_tol=1e-6)
            for actual, expected in zip(coordinates, tags["camera"])
        ):
            conflicts.append("camera")
    if conflicts:
        warnings.append("Declared state conflicts with measured capture evidence.")
    if not fresh and recipe == "external-cas":
        warnings.append("The archived renderer report records dimensions and has no image digest.")
    if not observed and recipe == "internal-cas":
        warnings.append("The archived backbuffer receipt does not identify the active CAS Sim.")

    artifacts = [_artifact(directory, receipt, "native-report", "report", "Native backend report")]
    if suffix == ".png":
        hero = raw
    else:
        hero = raw.parent / "hero.png"
        frame.save(hero)
        artifacts.append(_artifact(directory, raw, "native-backbuffer", "source", "Original DX11 BMP", frame.size))
    artifacts.insert(0, _artifact(directory, hero, "hero", "hero", "Native captured frame", frame.size))
    for path in extra:
        artifacts.append(_artifact(directory, path, path.stem, "report", path.stem))
    if state:
        path = raw.parent / "declared-state.json"
        if _copy(state["path"], path, 32768) != state["sha256"]:
            raise ValueError("The declared capture state changed during capture.")
        artifacts.append(_artifact(directory, path, "declared-state", "report", "Operator-declared state"))

    source = {
        "project_path": str(project), "capture_fingerprint": bundles.fingerprint_data(
            {"image_sha256": image_sha, "report_sha256": report_sha, "tags": tags}
        ),
        "recipe": recipe, "image_sha256": image_sha, "report_sha256": report_sha,
        "origin": "fresh-native" if fresh else "archived-native", "declared_state": tags,
        "state_conflicts": conflicts, "measured_state": native, "same_native_invocation": fresh,
    }
    facts = {
        "recipe": recipe, "origin": source["origin"], "dimensions": list(frame.size),
        "image_sha256": image_sha, "report_sha256": report_sha, "measured_state": native,
        "declared_state": tags, "state_conflicts": conflicts, "parity_verified": False,
    }
    return _publish(directory, recipe, "capture", source, artifacts, facts, warnings,
                    status="partial" if warnings else "ok")


def _manifest(path: Path, project: Path) -> dict:
    manifest = _json(path, 2 * 1024 * 1024)
    source = manifest.get("source")
    if (
        manifest.get("protocol_version") != bundles.PROTOCOL_VERSION
        or manifest.get("software") != SOFTWARE
        or manifest.get("bundle_id") != path.parent.name
        or manifest.get("recipe") != path.parent.parent.name
        or manifest.get("status") not in {"ok", "partial"}
        or not isinstance(source, dict) or source.get("project_path") != str(project)
    ):
        raise ValueError("The preview manifest is not a published bundle for the selected project.")
    return manifest


def _bundle(ctx, project: Path, bundle: str) -> tuple[Path, dict, Image.Image]:
    root = _preview_root(ctx, project)
    path = Path(bundle)
    if not path.is_absolute():
        if not bundle or path.name != bundle or bundle in (".", ".."):
            raise ValueError("Supply a capture bundle ID or its absolute published path.")
        candidates = [root / recipe / bundle for recipe in RECIPES]
        matches = [candidate for candidate in candidates if candidate.is_dir()]
        if len(matches) != 1:
            raise ValueError(f"No unique capture bundle with ID {bundle}.")
        path = matches[0]
    if path.name == "manifest.json":
        path = path.parent
    path = _ordinary(path, directory=True)
    if path.parent.parent != root or path.parent.name not in RECIPES:
        raise ValueError("Select a capture bundle published under this project's preview root.")
    manifest = _manifest(path / "manifest.json", project)
    if manifest.get("bundle_kind") != "capture":
        raise ValueError("Pixel comparison requires two capture bundles.")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError("Capture manifest lacks an artifact table.")
    heroes = [artifact for artifact in artifacts if isinstance(artifact, dict) and artifact.get("role") == "hero"]
    if len(heroes) != 1:
        raise ValueError("The capture has no unique hero image.")
    hero = heroes[0]
    if not isinstance(hero.get("path"), str):
        raise ValueError("Capture image path is invalid.")
    relative = Path(hero["path"])
    if relative.parts not in (("artifacts", "hero.png"), ("artifacts", "native.png")):
        raise ValueError("Capture image path is invalid.")
    before = _digest(path / relative)
    if before != hero.get("sha256"):
        raise ValueError("The retained preview image hash differs from its manifest.")
    frame = _image(path / relative)
    if _digest(path / relative) != before:
        raise ValueError("The retained preview image changed during comparison.")
    return path, manifest, frame


def _compare_pixels(baseline: Image.Image, candidate: Image.Image, threshold: int,
                    *, compare_alpha: bool = True) -> tuple[dict, Image.Image | None]:
    metrics = {
        "baseline_dimensions": list(baseline.size), "candidate_dimensions": list(candidate.size),
        "threshold": threshold, "same_dimensions": baseline.size == candidate.size,
        "channels_compared": "RGBA" if compare_alpha else "RGB",
    }
    if baseline.size != candidate.size:
        return {
            **metrics, "pixels_compared": 0, "changed_pixels": None, "pixels_over_threshold": None,
            "coverage": "dimension-mismatch", "exact_match": False, "threshold_pass": False,
        }, None
    difference = ImageChops.difference(baseline, candidate)
    red, green, blue, alpha = difference.split()
    magnitude = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    if compare_alpha:
        magnitude = ImageChops.lighter(magnitude, alpha)
    histogram = magnitude.histogram()
    count = baseline.width * baseline.height
    changed = count - histogram[0]
    above = sum(histogram[threshold + 1:])
    return {
        **metrics, "pixels_compared": count, "coverage": "whole-frame", "changed_pixels": changed,
        "changed_fraction": changed / count, "pixels_over_threshold": above,
        "max_channel_delta": magnitude.getextrema()[1],
        "mean_pixel_max_delta": sum(value * n for value, n in enumerate(histogram)) / count,
        "changed_bounds": list(magnitude.getbbox()) if changed else None,
        "exact_match": changed == 0, "threshold_pass": above == 0,
    }, magnitude


def _comparison_state(left: dict, right: dict) -> dict:
    left_state, right_state = left["declared_state"], right["declared_state"]
    missing = [key for key in CONDITIONS if key not in left_state or key not in right_state]
    left_sim = left["measured_state"].get("sim_id")
    right_sim = right["measured_state"].get("sim_id")
    if left_sim is None:
        missing.append("baseline_native_sim")
    if right_sim is None:
        missing.append("candidate_native_sim")
    conflicts = sorted(set(left["state_conflicts"] + right["state_conflicts"]))
    differing = [key for key in CONDITIONS if key in left_state and key in right_state
                 and left_state[key] != right_state[key]]
    cross_backend = {left["recipe"], right["recipe"]} == set(RECIPES)
    return {
        "cross_backend": cross_backend, "unverified_conditions": missing,
        "declared_condition_differences": differing, "native_state_conflicts": conflicts,
        "declared_conditions_match": all(key in left_state and key in right_state for key in CONDITIONS) and not differing,
        "native_sim_matches": (left_sim == right_sim) if left_sim is not None and right_sim is not None else None,
        "equivalent_conditions_verified": False, "parity_verified": False,
    }


def _diff(ctx, project: Path, baseline: str, candidate: str, threshold: int) -> dict:
    if type(threshold) is not int or not 0 <= threshold <= 255:
        raise ValueError("The per-channel pixel threshold must be an integer from 0 through 255.")
    left_path, left, first = _bundle(ctx, project, baseline)
    right_path, right, second = _bundle(ctx, project, candidate)
    compare_alpha = "internal-cas" not in (left["recipe"], right["recipe"])
    metrics, magnitude = _compare_pixels(first, second, threshold, compare_alpha=compare_alpha)
    state = _comparison_state(left["source"], right["source"])
    directory = _new_bundle(ctx, project, "cas-diff")
    artifacts = []
    width, height = first.width + second.width, max(first.height, second.height)
    if width * height <= 2 * PIXEL_LIMIT:
        strip = Image.new("RGBA", (width, height))
        strip.paste(first, (0, 0))
        strip.paste(second, (first.width, 0))
        path = directory / "artifacts" / "side-by-side.png"
        strip.save(path)
        artifacts.append(_artifact(directory, path, "side-by-side", "hero", "Baseline left, candidate right", strip.size))
    if magnitude is not None:
        path = directory / "artifacts" / "max-channel-delta.png"
        magnitude.save(path)
        artifacts.append(_artifact(directory, path, "max-channel-delta", "diff",
                                   f"Maximum absolute {metrics['channels_compared']} channel delta", magnitude.size))
    source = {
        "project_path": str(project), "capture_fingerprint": bundles.fingerprint_data({
            "baseline": _digest(left_path / "manifest.json"), "candidate": _digest(right_path / "manifest.json"),
            "threshold": threshold,
        }),
    }
    references = [{"bundle_id": row["bundle_id"], "manifest_path": str(path / "manifest.json")}
                  for path, row in ((left_path, left), (right_path, right))]
    facts = {"baseline_bundle_id": left["bundle_id"], "candidate_bundle_id": right["bundle_id"], **metrics, **state}
    warnings = ["Pixel results describe the retained frames. Complete equivalence of the render conditions remains unverified."]
    if not compare_alpha:
        warnings.append("The Apex BMP stores 24-bit RGB. Alpha remains unmeasured in this comparison.")
    if first.size != second.size:
        warnings.append("Frame dimensions differ. No pixels were resized or compared.")
    return _publish(directory, "cas-diff", "diff", source, artifacts, facts, warnings,
                    status="partial" if first.size != second.size else "ok", source_bundles=references)


def _latest(ctx, project: Path, recipe: str) -> dict:
    if recipe and recipe not in (*RECIPES, "cas-diff"):
        raise ValueError(f"Unknown preview recipe: {recipe}")
    root = _preview_root(ctx, project)
    rows = []
    for name in (recipe,) if recipe else (*RECIPES, "cas-diff"):
        branch = root / name
        if branch.exists():
            for child in _ordinary(branch, directory=True).iterdir():
                path = child / "manifest.json"
                if not path.exists():
                    continue
                try:
                    manifest = _manifest(path, project)
                except (OSError, ValueError):
                    continue
                if isinstance(manifest.get("created_at"), str):
                    rows.append((manifest["created_at"], path, manifest))
    if not rows:
        return {"ok": True, "status": "missing", "recipe": recipe or None}
    _, path, manifest = max(rows, key=lambda row: (row[0], row[1].parent.name))
    return {
        "ok": True, "status": manifest["status"], "recipe": manifest["recipe"],
        "bundle_id": manifest["bundle_id"], "bundle_dir": str(path.parent),
        "manifest_path": str(path), "summary_path": str(path.with_name("summary.json")),
    }


def register(api, ctx) -> None:
    @api.operation("preview_recipes")
    def preview_recipes() -> dict:
        """List the native renderers and their capture formats."""
        return {
            "ok": True, "recipes": [{"recipe": recipe, "backend": backend} for recipe, backend in RECIPES.items()],
            "comparison_state_fields": list(CONDITIONS), "bundle_protocol": bundles.PROTOCOL_VERSION,
        }

    @api.operation("preview_capture", scope="preview")
    def preview_capture(project: str, recipe: str, evidence: str = "", image: str = "",
                        report: str = "", timeout: int = 120, profile_frames: int = 12,
                        include_profile_mods: bool = False) -> dict:
        """Publish a native capture or archive an existing frame and its native receipt."""
        return _capture(ctx, ctx.project(project), recipe, evidence, image, report, timeout,
                        profile_frames, include_profile_mods)

    @api.operation("preview_latest")
    def preview_latest(project: str, recipe: str = "") -> dict:
        """Read the newest published bundle for a project without rendering."""
        return _latest(ctx, ctx.project(project), recipe)

    @api.operation("preview_diff", scope="preview")
    def preview_diff(project: str, baseline: str, candidate: str, threshold: int = 0) -> dict:
        """Compare two capture bundles at native dimensions using their shared pixel channels."""
        return _diff(ctx, ctx.project(project), baseline, candidate, threshold)
