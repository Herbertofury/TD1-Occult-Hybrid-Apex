"""The versioned operation contract shared by all local interfaces."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import inspect
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
from typing import Any, Callable, get_type_hints
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from cli_anything.sims4.parameters import describe

from cli_anything.sims4 import PROTOCOL
from cli_anything.sims4.core.session import Journal, Session
from cli_anything.sims4.utils.sims4_backend import Context, SCOPES

KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{7,95}$")
PRIVATE = {"test_token", "token", "secret", "password", "session_nonce", "pairing_key"}
JSON_CONFIG = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): redact(v) for k, v in value.items() if str(k).lower() not in PRIVATE}
    if isinstance(value, (list, tuple)):
        return [redact(x) for x in value]
    if isinstance(value, Path):
        return str(value)
    return value


def error_text(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(
            ".".join(map(str, e["loc"])) + " " + e["msg"]
            for e in exc.errors(include_url=False, include_input=False)[:6])
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        return "Bound file missing or not accessible. Check the configured installation."
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return "The request timed out. Inspect its state before another action."
    if isinstance(exc, OSError):
        return f"Operating system error {getattr(exc, 'winerror', exc.errno)}. Check the local backend."
    if isinstance(exc, (ValueError, RuntimeError, sqlite3.Error)):
        return str(exc)[:650]
    return "Unexpected backend error (" + type(exc).__name__ + "). Inspect the local diagnostics."


@dataclass(frozen=True)
class Operation:
    name: str
    scope: str
    doc: str
    fn: Callable
    args: type[BaseModel]

    def description(self) -> dict:
        return {"name": self.name, "scope": self.scope, "description": self.doc,
                "inputSchema": self.args.model_json_schema(), "mutating": self.scope != "read"}


class Service:
    """Typed local SDK. Mutations require a granted scope and explicit execution."""

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.actions: dict[str, Operation] = {}
        self.journal = Journal(ctx.scratch, ctx.binding)
        self.history = Session(ctx, self.journal)
        self._guard = threading.Lock()
        self._pending: dict[str, threading.Event] = {}
        self._runtime = threading.Lock()

    def operation(self, name: str, *, scope: str = "read") -> Callable:
        if not re.fullmatch("[a-z][a-z0-9]{1,24}_[a-z0-9_]{1,54}", name) or scope not in SCOPES:
            raise ValueError("Invalid operation registration " + name)

        def register(fn: Callable) -> Callable:
            doc = inspect.getdoc(fn)
            if name in self.actions or not doc:
                raise ValueError("Operation needs a unique ID and description: " + name)
            # Keep constraints and validators attached to top-level Annotated fields.
            hints = get_type_hints(fn, include_extras=True)
            fields = {}
            for arg in inspect.signature(fn).parameters.values():
                if arg.name in {"dispatch_id", "execute_write"} or arg.kind not in (
                        arg.POSITIONAL_OR_KEYWORD, arg.KEYWORD_ONLY) or arg.name not in hints:
                    raise ValueError("Unsafe operation contract: " + name + "." + arg.name)
                default = ... if arg.default is arg.empty else arg.default
                fields[arg.name] = (hints[arg.name], Field(default,
                    description=describe(name, arg.name, hints[arg.name])))
            model = create_model(name + "_args", __config__=JSON_CONFIG, **fields)
            self.actions[name] = Operation(name, scope, doc, fn, model)
            return fn
        return register

    def describe(self, name: str | None = None) -> dict:
        if name is not None and name not in self.actions:
            raise ValueError("Unknown operation.")
        return {"protocol": PROTOCOL, "scopes": sorted(self.ctx.scopes),
                "operations": [op.description() for k, op in sorted(self.actions.items())
                               if not name or k == name]}

    def cancel(self, uid: str) -> bool:
        """Cancel requests waiting for the runtime. Started writes always require readback."""
        with self._guard:
            event = self._pending.get(uid)
            if event is not None:
                event.set()
                return True
            return False

    def call(self, operation: str, arguments: dict | None = None, *, dispatch_id: str | None = None,
             execute_write: bool = False) -> dict:
        uid = uuid4().hex if dispatch_id is None else dispatch_id
        base = {"protocol": PROTOCOL, "operation": operation, "dispatch_id": uid}
        try:
            if type(execute_write) is not bool or not isinstance(uid, str) or not KEY.fullmatch(uid):
                raise ValueError("Use a boolean execute_write and an 8–96 character dispatch ID.")
            if not isinstance(operation, str) or operation not in self.actions:
                raise ValueError("Unknown operation. Inspect the current contract.")
            op = self.actions[operation]
            if arguments is not None and type(arguments) is not dict:
                raise ValueError("Expected an object of named arguments.")
            args = op.args.model_validate(arguments or {}, strict=True).model_dump(mode="json")
            self.ctx.revalidate()
            if op.scope != "read":
                if not execute_write:
                    return dict(base, ok=True, state="plan", result={
                        "scope": op.scope, "permitted": op.scope in self.ctx.scopes,
                        "arguments_checked": True, "backend_invoked": False,
                        "requirements": "Recheck exact target at dispatch. Use execute_write to submit."})
                if op.scope not in self.ctx.scopes:
                    raise PermissionError("Scope is not granted.")
                packed = json.dumps(args, sort_keys=True, allow_nan=False, separators=(",", ":"))
                existing = self.journal.start(uid, operation, hashlib.sha256(packed.encode()).hexdigest())
                if existing is not None:
                    return dict(existing, replayed=True)
        except (ValueError, RuntimeError, OSError, sqlite3.Error, TypeError) as e:
            return dict(base, ok=False, state="refused", error=(
                "Operation not granted by this configuration." if isinstance(e, PermissionError) else error_text(e)))
        result = self._dispatch(op, args, base)
        if op.scope != "read":
            try:
                self.journal.finish(uid, operation, result)
            except (ValueError, RuntimeError, OSError, sqlite3.Error):
                return dict(base, ok=False, state="unresolved",
                            error="Final result could not be recorded. Inspect the target. Do not replay.")
        return result

    def _dispatch(self, op: Operation, args: dict, base: dict) -> dict:
        uid = base["dispatch_id"]
        lock = op.scope in ("launch", "live", "exit", "save") or op.name.startswith("menu_")
        event = threading.Event()
        with self._guard:
            if uid in self._pending:
                return dict(base, ok=False, state="busy", error="Dispatch is already pending.")
            self._pending[uid] = event
        acquired = False
        try:
            if lock:
                acquired = self._runtime.acquire(timeout=90)
                if not acquired:
                    return dict(base, ok=False, state="busy", error="The game is completing another request.")
            with self._guard:
                self._pending.pop(uid, None)
                if event.is_set():
                    return dict(base, ok=False, state="cancelled", error="Cancelled before dispatch.")
            self.ctx.revalidate()
            response = redact(op.fn(**args))
            if not isinstance(response, dict):
                raise RuntimeError("The backend did not return a result object.")
            json.dumps(response, allow_nan=False, ensure_ascii=False).encode("utf-8")
            if response.get("ok") is False:
                uncertain = (response.get("request_state") in ("pending", "unresolved", "submitted", "running")
                             or response.get("navigation_pending") is True
                             or "unresolved" in str(response.get("outcome", "")))
                return dict(base, ok=False, state="unresolved" if uncertain else "refused",
                            result=response, error=str(response.get("message") or response.get("error")
                            or "The native operation was not confirmed.")[:650])
            return dict(base, ok=True, state="completed", result=response)
        except Exception as exc:
            state = "refused" if op.scope == "read" or isinstance(exc, ValueError) else "unresolved"
            return dict(base, ok=False, state=state, error=error_text(exc))
        finally:
            with self._guard:
                if self._pending.get(uid) is event:
                    del self._pending[uid]
            if acquired:
                self._runtime.release()


def connect(config: str | Path, grants: set[str] | None = None) -> Service:
    """Open a local SDK session and bind only the reviewed adapters."""
    ctx = Context.load(Path(config), grants)
    app = Service(ctx)
    from cli_anything.sims4.core import devtools, export, live, mods, project, game, saves, menus, workflows
    from cli_anything.sims4.core import gameplay, screen, cas_sync, owner_apply, seatweave, transfer
    from cli_anything.sims4.core import arrival, notices, cas_room, cas_focus, occult_owners, runtime_profile
    from cli_anything.sims4.core import visual_compare, verified_forms, form_draft
    for module in (owner_apply, seatweave, transfer, arrival, notices, cas_room, occult_owners, runtime_profile,
                   visual_compare, verified_forms, form_draft, cas_focus):
        module.register(app, ctx)
    for adapter in (project, game, saves, live, mods, export, devtools, menus, workflows, gameplay, screen, cas_sync):
        adapter.register(app, ctx)

    @app.operation("bridge_status")
    def status() -> dict:
        """Read native build integrity, granted scopes and contract size without contacting the game."""
        from cli_anything.sims4.utils.sims4_backend import BINARIES, checksum
        builds = {}
        for key, name in BINARIES.items():
            path = getattr(ctx, key)
            builds[name] = {"configured": path is not None,
                            "matches": bool(path and path.is_file() and checksum(path) == ctx.pins.get(key))}
        return {"protocol": PROTOCOL, "operations": len(app.actions), "scopes": sorted(ctx.scopes),
                "native": builds, "has_profile": ctx.state is not None, "game_contacted": False}

    @app.operation("bridge_receipt")
    def receipt(id: str) -> dict:
        """Read a recorded write or pending intent by dispatch ID without resubmission."""
        if not KEY.fullmatch(id):
            raise ValueError("Invalid dispatch ID.")
        return app.journal.lookup(id)

    @app.operation("bridge_cancel")
    def cancel(id: str) -> dict:
        """Cancel only a waiting operation in this process. Never interrupt a dispatched write."""
        if not KEY.fullmatch(id):
            raise ValueError("Invalid dispatch ID.")
        return {"cancelled_before_dispatch": app.cancel(id), "target": id}

    return app
