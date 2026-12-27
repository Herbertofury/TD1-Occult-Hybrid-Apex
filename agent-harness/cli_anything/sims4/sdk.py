"""Python SDK exposing the same named methods and safety gates as CLI and MCP."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from cli_anything.sims4.service import connect
from cli_anything.sims4.transports import typed_adapter, http_app, openapi


class Client:
    """Use Client(config, grants={'read'}) for an inspection-only connection."""

    def __init__(self, config: str | Path, *, grants: set[str] | None = None):
        self._api = connect(config, grants)
        self._methods = {op.name: typed_adapter(self._api, op) for op in self._api.actions.values()}

    def __dir__(self) -> list[str]:
        return sorted(set(super().__dir__()) | self._methods.keys())

    def __getattr__(self, name: str) -> Callable[..., dict]:
        try:
            return self._methods[name]
        except KeyError:
            raise AttributeError(name) from None

    def describe(self, operation: str | None = None) -> dict:
        """Inspect the current capabilities and argument schema."""
        return self._api.describe(operation)

    def call(self, operation: str, arguments: dict | None = None, *,
             execute_write: bool = False, dispatch_id: str | None = None) -> dict:
        return self._api.call(operation, arguments, execute_write=execute_write, dispatch_id=dispatch_id)

    def openapi(self) -> dict:
        """Return OpenAPI for this client's exact contract."""
        return openapi(self._api)

    def asgi(self) -> Callable:
        """Get an in-process HTTP API. No network port or service is created."""
        return http_app(self._api)
