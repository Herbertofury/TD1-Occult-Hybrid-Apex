"""Pinned, read-only differences between retained native frame samples.

No capture, registration, alignment, image export or game contact occurs here.
Owner-controlled Context pins admit exact evidence; RPC arguments select names.
"""
from __future__ import annotations

import hashlib
import io
import math
from pathlib import Path
import re
import warnings
from typing_extensions import TypedDict

import PIL
from PIL import Image, ImageChops

from .mods import _binary
from ..utils.sims4_backend import Context, plain, strict_json

MAX_PIXELS = 16_777_216
MAX_IMAGE_BYTES = 128 * 1024 * 1024
MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_REGIONS = 16
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_FRAME = re.compile(r"[0-9a-f]{32}\Z")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")


class Region(TypedDict):
    x: int
    y: int
    width: int
    height: int


def _need(value, message):
    if not value:
        raise ValueError(message)


def _read(path: Path, digest: str, maximum: int) -> bytes:
    _need(type(digest) is str and _SHA.fullmatch(digest), "Missing exact evidence SHA-256 pin.")
    try:
        with _binary(path) as (stream, identity):
            _need(0 < identity[2] <= maximum, "Evidence exceeds its admitted byte bound.")
            raw = stream.read(identity[2] + 1)
            _need(len(raw) == identity[2] and hashlib.sha256(raw).hexdigest() == digest,
                  "Pinned visual evidence changed.")
        return raw
    except (OSError, RuntimeError) as error:
        raise ValueError("Pinned visual evidence is unavailable or changed.") from error


def _object(raw: bytes) -> dict:
    try:
        value = strict_json(raw)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ValueError("Invalid visual evidence JSON.") from error
    _need(type(value) is dict, "Visual evidence must be an object.")
    return value


def _image(raw: bytes, expected_format: str) -> tuple[Image.Image, dict]:
    if expected_format == "PNG":
        _need(len(raw) >= 33 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR"
              and raw[24] == 8 and raw[25] in (2, 6),
              "PNG input must retain native 8-bit RGB/RGBA samples.")
    elif expected_format == "BMP":
        _need(len(raw) >= 54 and raw[:2] == b"BM" and int.from_bytes(raw[28:30], "little") in (24, 32),
              "BMP input must retain native 24/32-bit color samples.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                width, height = source.size
                _need(source.format == expected_format and source.mode in ("RGB", "RGBA")
                      and getattr(source, "n_frames", 1) == 1,
                      "Use one native 8-bit RGB/RGBA BMP game frame or PNG editor frame.")
                _need(0 < width <= 8192 and 0 < height <= 8192 and width * height <= MAX_PIXELS,
                      "Native frame dimensions exceed the supported pixel bound.")
                source.load()
                metadata = {"source_mode": source.mode,
                            "alpha_source": "native" if source.mode == "RGBA" else
                            ("native_transparency" if "transparency" in source.info else "implicit_opaque"),
                            "embedded_color_profile": bool(source.info.get("icc_profile"))}
                return source.convert("RGBA"), metadata
    except (OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ValueError("Native frame cannot be decoded within the admitted image bounds.") from error


def _band(band: Image.Image, count: int) -> dict:
    histogram = band.histogram()
    absolute = sum(i * n for i, n in enumerate(histogram))
    squared = sum(i * i * n for i, n in enumerate(histogram))
    return {"sum_absolute_error": absolute, "sum_squared_error": squared,
            "mean_absolute_error": absolute / count,
            "root_mean_squared_error": math.sqrt(squared / count),
            "differing_pixels": count - histogram[0],
            "max_error": max((i for i, n in enumerate(histogram) if n), default=0)}


def _metrics(first: Image.Image, second: Image.Image) -> dict:
    count = first.width * first.height
    bands = ImageChops.difference(first, second).split()
    channels = {name: _band(band, count) for name, band in zip("RGBA", bands)}
    # RGBA.getbbox() defaults to the alpha band and would hide all opaque RGB
    # differences. Compute explicit native L unions instead.
    rgb = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])
    rgba = ImageChops.lighter(rgb, bands[3])
    differing_rgb = count - rgb.histogram()[0]
    differing_rgba = count - rgba.histogram()[0]
    alpha = {}
    for name, frame in (("game", first), ("external", second)):
        histogram = frame.getchannel("A").histogram()
        alpha[name] = {"minimum": next(i for i, n in enumerate(histogram) if n),
                       "maximum": max(i for i, n in enumerate(histogram) if n),
                       "transparent_pixels": histogram[0], "nonopaque_pixels": count - histogram[255]}
    return {"pixels": count, "differing_pixels_rgb": differing_rgb,
            "differing_pixels_rgba": differing_rgba,
            "differing_fraction_rgb": differing_rgb / count,
            "differing_fraction_rgba": differing_rgba / count,
            "mean_absolute_error_rgb": sum(channels[c]["sum_absolute_error"] for c in "RGB") / (3 * count),
            "mean_absolute_error_rgba": sum(channels[c]["sum_absolute_error"] for c in "RGBA") / (4 * count),
            "root_mean_squared_error_rgb": math.sqrt(sum(channels[c]["sum_squared_error"] for c in "RGB") / (3 * count)),
            "root_mean_squared_error_rgba": math.sqrt(sum(channels[c]["sum_squared_error"] for c in "RGBA") / (4 * count)),
            "max_channel_error": max(v["max_error"] for v in channels.values()),
            "difference_bbox_xyxy": list(rgba.getbbox()) if differing_rgba else None,
            "pixel_identical": differing_rgba == 0, "channels": channels, "alpha": alpha}


def _regions(regions: dict[str, Region] | None, size: tuple[int, int]) -> dict[str, tuple[int, int, int, int]]:
    width, height = size
    if regions is None:
        edges = (0, width // 3, width * 2 // 3, width)
        return {name: (left, 0, right, height)
                for name, left, right in zip(("left_third", "center_third", "right_third"), edges, edges[1:])
                if right > left}
    _need(type(regions) is dict and 0 < len(regions) <= MAX_REGIONS, "Supply 1–16 named pixel regions.")
    output = {}
    for name, box in regions.items():
        _need(type(name) is str and _NAME.fullmatch(name), "Invalid region name.")
        _need(type(box) is dict and set(box) == {"x", "y", "width", "height"}
              and all(type(v) is int for v in box.values()), "Regions require exact integer x/y/width/height.")
        x, y, w, h = (box[k] for k in ("x", "y", "width", "height"))
        _need(0 <= x < width and 0 <= y < height and w > 0 and h > 0
              and x + w <= width and y + h <= height, "A named region is outside the native frame.")
        output[name] = (x, y, x + w, y + h)
    return output


def _compare(ctx: Context, game_frame: str, external_run: str, regions: dict[str, Region] | None) -> dict:
    ctx.revalidate()
    _need(type(ctx.pins) is dict, "Bind reviewed visual comparison pins.")
    pins = ctx.pins.get("visual_compare")
    _need(type(pins) is dict and type(pins.get("schema")) is int and pins.get("schema") == 1
          and pins.get("pillow_version") == PIL.__version__, "Bind reviewed visual_compare pins and the exact Pillow version.")
    _need(type(game_frame) is str and _FRAME.fullmatch(game_frame), "Select an admitted game frame ID.")
    _need(type(external_run) is str and _NAME.fullmatch(external_run), "Select one admitted External CAS evidence run.")
    admitted_game, admitted_external = pins.get("game_frames"), pins.get("external_runs")
    _need(type(admitted_game) is dict and game_frame in admitted_game
          and type(admitted_external) is dict and external_run in admitted_external,
          "The requested visual evidence was not approved in this binding.")
    game_pin, external_pin = admitted_game[game_frame], admitted_external[external_run]
    _need(type(game_pin) is dict and set(game_pin) == {"image_sha256", "receipt_sha256"}
          and type(external_pin) is dict and set(external_pin) == {"image_sha256", "report_sha256"},
          "Invalid visual evidence pin record.")
    game_pin, external_pin = dict(game_pin), dict(external_pin)
    apex = plain(ctx.apex, directory=True)
    scratch = plain(ctx.scratch, directory=True)
    _need(scratch.is_relative_to(apex / ".local" / "evidence"), "Comparison scratch must be within bound Apex .local/evidence.")
    # Comparison-only sessions may use a separate journal scratch directory;
    # retained game frames have one canonical origin, independent of that journal.
    game_root = plain(apex / ".local" / "evidence" / "game-frames", directory=True)
    external_root = plain(apex.parent / "External-CAS" / ".local" / "evidence", directory=True)
    if ctx.external is not None:
        _need(ctx.external.is_relative_to(apex.parent / "External-CAS"), "External CAS binding differs from the canonical sibling project.")
    folder = plain(external_root / external_run, directory=True)
    receipt = _object(_read(game_root / f"{game_frame}.json", game_pin["receipt_sha256"], MAX_JSON_BYTES))
    report = _object(_read(folder / "report.json", external_pin["report_sha256"], MAX_JSON_BYTES))
    _need(type(receipt.get("schema")) is int and receipt.get("schema") == 1 and receipt.get("operation") == "capture-game"
          and receipt.get("ok") is True and receipt.get("outcome") == "captured"
          and receipt.get("capture_completed_verified") is True and receipt.get("capture_submitted") is True
          and receipt.get("capture_attempted") is True and receipt.get("sha256") == game_pin["image_sha256"]
          and receipt.get("scope") == "Actual DX11 game backbuffer before overlay; UI semantics require inspecting the image.",
          "A completed game-only native backbuffer receipt is required.")
    requested, after, preparation = (receipt.get(k) for k in ("requested", "after", "renderer_preparation"))
    _need(type(requested) is dict and type(after) is dict and type(preparation) is dict
          and preparation.get("plain_backbuffer_only") is True and preparation.get("ready_verified") is True
          and all(value.get("ok") is True and value.get("game_window_verified") is True
                  and value.get("request_state") == "completed" for value in (requested, after)),
          "Native capture preparation or renderer authority is incomplete.")
    artifacts = receipt.get("inputs")
    _need(type(artifacts) is list, "The native capture artifact inventory is missing.")
    native_pins = [row.get("sha256") for row in artifacts if type(row) is dict and row.get("name") == "ApexOverlay.dll"]
    _need(len(native_pins) == 1 and type(native_pins[0]) is str and _SHA.fullmatch(native_pins[0])
          and all(value.get("dll_sha256") == native_pins[0]
                  and type(value.get("protocol")) is int and value["protocol"] == 1
                  and value.get("execution") == "fixed-native-control"
                  and type(value.get("native_status")) is int and value["native_status"] in (2, 3)
                  and type(value.get("native_code")) is int and value["native_code"] == 0
                  and type(value.get("visible")) is bool
                  and type(value.get("renderer_initialized")) is bool
                  and value["renderer_initialized"] == (value["native_status"] == 3)
                  and type(value.get("rendered_frames")) is int and 0 <= value["rendered_frames"] <= 0x7fffffff
                  and type(value.get("frame_submission_verified")) is bool
                  and value["frame_submission_verified"] == (value["rendered_frames"] > 0)
                  and type(value.get("captures_completed")) is int and 0 <= value["captures_completed"] <= 0x7fffffff
                  for value in (requested, after))
          and after["captures_completed"] == requested["captures_completed"] + 1,
          "The exact native DLL or single completed backbuffer capture is unverified.")
    capture = report.get("capture")
    _need(report.get("application") == "External CAS" and report.get("native_ui") == "eframe + wgpu"
          and type(capture) is dict and capture.get("status") == "saved"
          and type(report.get("rendered_frames")) is int and report["rendered_frames"] > 0,
          "The pinned editor report does not retain a saved native capture.")
    first, game_meta = _image(_read(game_root / f"{game_frame}.bmp", game_pin["image_sha256"], MAX_IMAGE_BYTES), "BMP")
    second = None
    try:
        second, external_meta = _image(_read(folder / "frame.png", external_pin["image_sha256"], MAX_IMAGE_BYTES), "PNG")
        _need(first.size == second.size, "Native dimensions differ; alignment or scaling is not authorized.")
        _need(all(type(value) is int for value in (receipt.get("width"), receipt.get("height"), capture.get("width"), capture.get("height")))
              and first.size == (receipt["width"], receipt["height"]) == (capture["width"], capture["height"]),
              "Native dimensions disagree with their pinned capture receipts.")
        boxes = _regions(regions, first.size)
        overall = _metrics(first, second)
        named = {}
        for name, box in boxes.items():
            with first.crop(box) as game_crop, second.crop(box) as external_crop:
                named[name] = {"rect_xywh": [box[0], box[1], box[2] - box[0], box[3] - box[1]],
                               "metrics": _metrics(game_crop, external_crop)}
        ctx.revalidate()
        return {"comparison_kind": "unaligned_native_pixel_difference", "width": first.width, "height": first.height,
                "all_native_pixels_compared": True, "resampled": False, "warped": False,
                "color_space": "encoded_8bit_channels_no_profile_transform", "pillow_version": PIL.__version__,
                "region_coordinates": "same native pixel indices; difference bounding boxes are local to each rectangle",
                "game": {"frame": game_frame, **game_pin, **game_meta},
                "external": {"run": external_run, **external_pin, **external_meta,
                             "diagnostic_outcome": report.get("diagnostic", {}).get("outcome")
                             if isinstance(report.get("diagnostic"), dict) else None,
                             "end_to_end_accepted": report.get("end_to_end_accepted")},
                "overall": overall, "regions": named,
                "parity_qualified": False, "pose_scene_matched": False,
                "qualification": "Pixel differences only. No matched Sim, pose, camera, lighting or scene authority is established."}
    finally:
        first.close()
        if second is not None:
            second.close()


def register(api, ctx: Context):
    @api.operation("visual_compare")
    def visual_compare(game_frame: str, external_run: str, regions: dict[str, Region] | None = None) -> dict:
        """Compare pinned native game/editor frames and named pixel regions; never assert visual parity."""
        return _compare(ctx, game_frame, external_run, regions)
