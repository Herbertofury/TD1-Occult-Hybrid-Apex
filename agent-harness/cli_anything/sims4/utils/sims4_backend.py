"""Local roots and pinned native operations."""
from __future__ import annotations
from dataclasses import dataclass, field
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import Any


def strict_json(data: str | bytes) -> Any:
    def unique(items: list[tuple[str, Any]]) -> dict:
        values = dict(items)
        if len(items) != len(values):
            raise ValueError("Duplicate JSON member.")
        return values
    value = json.loads(data, object_pairs_hook=unique)
    json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
    return value


def plain(path: Path, *, directory: bool = False) -> Path:
    """Resolve literal local paths without redirected ancestors."""
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts or str(p).startswith(("\\\\", "//")):
        raise ValueError("An absolute local path is required.")
    for q in (*reversed(p.parents), p):
        info = q.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked or redirected locations are not supported.")
    if not (p.is_dir() if directory else p.is_file()) or p.resolve(strict=True) != p:
        raise ValueError("The configured location changed.")
    return p


def label(value: str) -> str:
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_ .-]{0,79}", value)
            or value.endswith((" ", ".")) or ntpath.isreserved(value)
            or value.casefold() in {"mods", "saves", "tray", "the sims 4"}):
        raise ValueError("Use one project name without reserved words or path separators.")
    return value


def checksum(file: Path) -> str:
    with plain(file).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def separate(a: Path, b: Path) -> bool:
    return a != b and a not in b.parents and b not in a.parents


BINARIES = {"editor": "cas-project", "save_editor": "cas-save", "transfer": "cas-transfer",
            "form_draft": "cas-form-draft",
            "external": "external-cas", "link": "external-cas-live", "cas_link": "external-cas-cas"}
SCOPES = frozenset({"read", "project", "preview", "live", "launch", "save", "exit"})


@dataclass
class Context:
    """One trusted local installation. No root paths arrive over RPC."""
    apex: Path
    scratch: Path
    workspace: Path
    scopes: frozenset[str] = frozenset({"read"})
    tray: Path | None = None
    game: Path | None = None
    state: Path | None = None
    profile: Path | None = None
    original: Path | None = None
    external: Path | None = None
    editor: Path | None = None
    save_editor: Path | None = None
    form_draft: Path | None = None
    transfer: Path | None = None
    link: Path | None = None
    cas_link: Path | None = None
    tools: dict = field(default_factory=dict)
    pins: dict = field(default_factory=dict)
    pairing: Path | None = None

    @classmethod
    def load(cls, config: Path, grants: set[str] | None = None) -> Context:
        """Bind only trusted launch settings. Requested grants can narrow them."""
        source = plain(config.absolute())
        if source.stat().st_size > 262144:
            raise ValueError("Configuration too large.")
        data = strict_json(source.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or data.pop("schema", None) != "sims4/1":
            raise ValueError("Expected sims4/1 configuration.")
        names = set(cls.__dataclass_fields__)
        if set(data) - names or not {"apex", "workspace", "scratch"} <= data.keys():
            raise ValueError("Check configuration fields. See the harness README.")
        values = data.pop("scopes", ["read"])
        if not isinstance(values, list) or not set(values) <= SCOPES or "read" not in values:
            raise ValueError("Invalid access scopes.")
        if grants is not None and not grants.issubset(values):
            raise ValueError("A client cannot grant itself extra access.")
        for name in data.keys() - {"tools", "pins"}:
            if data[name] is not None:
                if not isinstance(data[name], str):
                    raise ValueError("Expected local paths in configuration.")
                data[name] = Path(data[name])
        obj = cls(**data, scopes=frozenset(values if grants is None else grants | {"read"}))
        obj.bind()
        return obj

    def bind(self) -> None:
        for root in (self.workspace, self.scratch, self.apex):
            plain(root, directory=True)
        if not separate(self.scratch, self.workspace):
            raise ValueError("Use separate session and project locations.")
        if self.state:
            plain(self.state)
        tools = plain(self.apex / "tools", directory=True)
        source = plain(self.apex / "Source", directory=True)
        for folder in (source, tools):
            if str(folder) not in sys.path:
                sys.path.insert(0, str(folder))
        if self.state:
            import reusable_profile
            _, _, actual, original = reusable_profile.load(self.state)
            if self.profile not in (None, actual) or self.original not in (None, original):
                raise ValueError("The configured test profile has changed.")
            self.profile, self.original = actual, original
            if self.tray and self.tray != actual / "Tray":
                raise ValueError("The live binding requires the marked test Tray.")
            self.tray = actual / "Tray"
        for protected in (self.profile, self.original, self.tray, self.game):
            if protected is not None:
                plain(protected, directory=True)
                if any(not separate(root, protected) for root in (self.scratch, self.workspace)):
                    raise ValueError("The game and profiles cannot contain bridge outputs.")
        for root in (self.scratch, self.workspace):
            if any(part.lower().startswith("the sims 4") or part.lower() in
                   {"mods", "tray", "saves", "electronic arts"} for part in root.parts):
                raise ValueError("Do not use a game profile as bridge storage.")
        self.binding = hashlib.sha256(json.dumps({
            k: str(getattr(self, k)) for k in (
                "workspace", "scratch", "state", "profile", "original", "game", "tray"
            )}, sort_keys=True).encode()).hexdigest()
        self._roots = [(d, d.stat().st_dev, d.stat().st_ino) for d in
                       (self.workspace, self.scratch, self.profile, self.original, self.tray, self.game)
                       if d is not None]

    def revalidate(self) -> None:
        for path, device, ino in self._roots:
            info = plain(path, directory=True).stat()
            if (info.st_dev, info.st_ino) != (device, ino):
                raise ValueError("Bound directory was replaced. Reconnect before continuing.")

    def project(self, name: str, new: bool = False) -> Path:
        path = plain(self.workspace, directory=True) / label(name)
        if new:
            if os.path.lexists(path):
                raise ValueError("Output exists. Use an unused name.")
            return path
        return plain(path, directory=True)

    def executable(self, key: str) -> Path:
        exe = getattr(self, key)
        if exe is None or exe.name.lower() not in (BINARIES[key], BINARIES[key] + ".exe"):
            raise ValueError(f"Configure the native {BINARIES[key]} build for this route.")
        if checksum(exe) != self.pins.get(key):
            raise ValueError(f"The {key} binary changed. Rebind the reviewed release.")
        return exe

    def native(self, key: str, *args: object, timeout: int = 180, stdin: bytes | None = None) -> Any:
        """Execute one typed native request. A failed result is never replayed."""
        exe = self.executable(key)
        result = subprocess.run(
            [str(exe), *map(str, args)], cwd=self.workspace, shell=False,
            stdin=subprocess.DEVNULL if stdin is None else None, input=stdin,
            capture_output=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        raw = result.stderr if result.returncode and result.stderr else result.stdout
        if key in ("link", "cas_link") and result.returncode:
            raise ValueError("The paired relay refused or did not confirm this operation. Recheck selection and the active session.")
        if len(raw) > 32 * 1024 * 1024:
            raise ValueError("The native response exceeds the configured message limit.")
        try:
            response = strict_json(raw)
        except (ValueError, UnicodeError) as error:
            raise RuntimeError("Native backend returned no valid receipt.") from error
        if not isinstance(response, dict) or result.returncode or response.get("ok") is False:
            reason = response.get("error", "Native action refused.") if isinstance(response, dict) else "Invalid receipt."
            raise ValueError(str(reason)[:512])
        if key in ("link", "cas_link") and "ok" not in response:
            return response
        if response.get("ok") is not True or "result" not in response:
            raise RuntimeError("Incomplete native readback.")
        return response["result"]
