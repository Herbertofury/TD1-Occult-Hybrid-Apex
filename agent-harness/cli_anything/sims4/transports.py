"""Thin MCP, SDK, HTTP and one-request-per-line adapters for the same contract."""
from __future__ import annotations

import asyncio
import inspect
import json
import sys
from typing import Annotated, Any, Callable
from pydantic import Field
from cli_anything.sims4.parameters import describe

from cli_anything.sims4 import PROTOCOL, __version__
from cli_anything.sims4.service import Operation, Service
from cli_anything.sims4.utils.sims4_backend import strict_json

MAX_INPUT = 1024 * 1024


def submit(api: Service, data: dict) -> dict:
    """Process a single request. Never accept a caller-selected root or executable."""
    if (not isinstance(data, dict) or data.get("protocol") != PROTOCOL
            or not isinstance(data.get("operation"), str)
            or set(data) - {"protocol", "operation", "arguments", "dispatch_id", "execute_write"}):
        return {"protocol": PROTOCOL, "ok": False, "state": "refused",
                "error": "Use sims4/1, one operation and its named arguments."}
    return api.call(data["operation"], data.get("arguments", {}), dispatch_id=data.get("dispatch_id"),
                    execute_write=data.get("execute_write", False))


def streams(api: Service, source, sink) -> None:
    """Local client-owned JSONL exchange. Invalid records cannot consume a later request."""
    while True:
        line = source.readline(MAX_INPUT + 1)
        if not line:
            return
        try:
            if len(line) > MAX_INPUT:
                while line and not line.endswith(b"\n"):
                    line = source.readline(MAX_INPUT + 1)
                raise ValueError("Request exceeds 1 MiB.")
            response = submit(api, strict_json(line))
        except (UnicodeError, ValueError, TypeError, RecursionError):
            response = {"protocol": PROTOCOL, "ok": False, "state": "refused",
                        "error": "Invalid, duplicate or oversized JSON. Submit one request per line."}
        sink.write(json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n")
        sink.flush()


def typed_adapter(api: Service, op: Operation, *, mcp: bool = False) -> Callable:
    """Retain the exact parameter types and documentation when binding a transport."""
    def checked(**kwargs: Any) -> dict:
        dispatch_id = kwargs.pop("dispatch_id", None)
        execute = kwargs.pop("execute_write", False)
        response = api.call(op.name, kwargs, dispatch_id=dispatch_id, execute_write=execute)
        if mcp and not response["ok"]:
            from mcp.server.mcpserver.exceptions import ToolError
            raise ToolError(json.dumps(response, ensure_ascii=False))
        return response

    parameters = [
        inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, annotation=field.rebuild_annotation(),
                          default=inspect.Parameter.empty if field.is_required() else field.default)
        for name, field in op.args.model_fields.items()
    ]
    doc = op.doc
    if op.scope != "read":
        parameters.extend((
            inspect.Parameter("execute_write", inspect.Parameter.KEYWORD_ONLY, annotation=bool, default=False),
            inspect.Parameter("dispatch_id", inspect.Parameter.KEYWORD_ONLY, annotation=str | None, default=None)))
        doc += (" Validation only by default. To submit, set execute_write=true and supply a unique "
                "dispatch_id. Retain that ID for receipt lookup.")
    parameters = [p.replace(annotation=Annotated[p.annotation, Field(
        description=describe(op.name, p.name, p.annotation), strict=True)
        if p.annotation in (int, str, bool, float) else Field(
        description=describe(op.name, p.name, p.annotation))]) for p in parameters]
    checked.__name__ = op.name
    checked.__doc__ = doc
    checked.__signature__ = inspect.Signature(parameters, return_annotation=dict[str, Any])
    checked.__annotations__ = {p.name: p.annotation for p in parameters} | {"return": dict[str, Any]}
    return checked


def mcp_server(api: Service, domains: tuple[str, ...] = ()) -> Any:
    """Build a process-local stdio MCP server. No registration changes or network listener."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer(name="Sims 4 · Apex and External CAS", version=__version__,
                       instructions="Inspect identities before changes. Writes default to validation only. "
                       "Use unique dispatch IDs and check bridge_receipt after interruptions.")
    selected = set(domains)
    available = {name.split("_", 1)[0] for name in api.actions}
    if selected - available:
        raise ValueError("Unknown MCP group. Available groups are " + ", ".join(sorted(available)))
    for op in api.actions.values():
        if selected and op.name.split("_", 1)[0] not in selected | {"bridge"}:
            continue
        read = op.scope == "read" and op.name != "bridge_cancel"
        server.tool(name=op.name, annotations=ToolAnnotations(
            readOnlyHint=read, destructiveHint=op.scope in {"live", "exit", "save"} or op.name == "bridge_cancel",
            idempotentHint=read, openWorldHint=False), structured_output=True)(typed_adapter(api, op, mcp=True))
    return server


def openapi(api: Service) -> dict:
    """Generate OpenAPI directly from the registry. No website scraping or outbound access."""
    paths = {}
    schemas = {}
    for name, op in sorted(api.actions.items()):
        schema = op.args.model_json_schema(ref_template=f"#/components/schemas/{name}__{{model}}")
        schemas.update({f"{name}__{key}": value for key, value in schema.pop("$defs", {}).items()})
        properties = schema["properties"]
        if op.scope != "read":
            properties.update({
                "dispatch_id": {"type": "string", "minLength": 8, "maxLength": 96},
                "execute_write": {"type": "boolean", "default": False}})
        paths["/v1/" + name] = {"post": {
            "operationId": name, "summary": op.doc.split(". ")[0][:120],
            "description": op.doc, "tags": [name.split("_")[0]], "x-access": op.scope,
            "requestBody": {"required": True, "content": {"application/json": {"schema": schema}}},
            "responses": {code: {"description": text, "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Result"}}}}
                for code, text in [("200", "Completed or validated"), ("409", "Conflict or refusal"),
                                   ("422", "Invalid request")]}}}
    return {"openapi": "3.1.0", "info": {"title": "Sims 4 local operations", "version": __version__},
            "paths": paths, "components": {"schemas": {**schemas, "Result": {"type": "object",
                "required": ["protocol", "ok", "state"], "properties": {
                    "protocol": {"type": "string", "const": PROTOCOL}, "ok": {"type": "boolean"},
                    "state": {"type": "string"}, "dispatch_id": {"type": "string"},
                    "operation": {"type": "string"}, "result": {"type": "object"},
                    "error": {"type": "string"}}}}}}


def http_app(api: Service) -> Callable:
    """In-process ASGI adapter. Bind it through a trusted local client, never a public server."""
    async def app(scope, receive, send):
        if scope["type"] != "http":
            raise ValueError("This adapter is HTTP only.")
        method, path = scope["method"], scope["path"]
        async def reply(code, data):
            body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
            await send({"type": "http.response.start", "status": code, "headers": [
                (b"content-type", b"application/json"), (b"cache-control", b"no-store"),
                (b"content-length", str(len(body)).encode("ascii"))]})
            await send({"type": "http.response.body", "body": body})

        def refusal(text):
            return {"protocol": PROTOCOL, "ok": False, "state": "refused", "error": text}

        headers = dict(scope.get("headers", []))
        if scope.get("client") and scope["client"][0] not in ("127.0.0.1", "::1"):
            return await reply(403, refusal("Use a local client."))
        if b"origin" in headers:
            return await reply(403, refusal("Browser requests are disabled."))
        if method == "GET" and path == "/openapi.json":
            return await reply(200, openapi(api))
        if method != "POST" or not path.startswith("/v1/") or path[4:] not in api.actions:
            return await reply(404, refusal("Unknown operation."))
        if headers.get(b"content-type", b"").split(b";")[0].strip() != b"application/json":
            return await reply(415, refusal("Expected application/json."))
        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            body.extend(event.get("body", b""))
            if len(body) > MAX_INPUT:
                return await reply(413, refusal("Request too large."))
            if not event.get("more_body"):
                break
        try:
            request = strict_json(bytes(body))
            if not isinstance(request, dict):
                raise ValueError("Expected one JSON object.")
        except (TypeError, ValueError, RecursionError):
            return await reply(422, refusal("Invalid JSON object."))
        result = await asyncio.to_thread(api.call, path[4:], request,
            dispatch_id=request.pop("dispatch_id", None), execute_write=request.pop("execute_write", False))
        await reply(200 if result["ok"] else 409, result)
    return app
