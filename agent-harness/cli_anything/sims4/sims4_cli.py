"""CLI-Anything front end. All operations come from the installed service contract."""
from __future__ import annotations

from functools import wraps
import json
import os
from pathlib import Path
import shlex
import sys
from typing import Any, Callable

import click

from cli_anything.sims4 import PROTOCOL, __version__
from cli_anything.sims4.service import Operation, Service, connect, error_text
from cli_anything.sims4.transports import mcp_server, openapi, streams
from cli_anything.sims4.utils.sims4_backend import strict_json


def emit(value: dict, compact: bool = False) -> None:
    """Keep stdout machine-readable and diagnostics separate."""
    click.echo(json.dumps(value, indent=None if compact else 2, ensure_ascii=False, allow_nan=False))


def handle_error(fn: Callable) -> Callable:
    @wraps(fn)
    def checked(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except click.exceptions.Exit:
            raise
        except (OSError, ValueError, RuntimeError, TypeError) as exc:
            emit({"protocol": PROTOCOL, "ok": False, "state": "refused", "error": error_text(exc)}, True)
            raise click.exceptions.Exit(1) from None
    return checked


def option_type(schema: dict) -> Any:
    kind = schema.get("type")
    for item in schema.get("anyOf", []):
        if item.get("type") != "null":
            kind = item.get("type")
            break
    def obj(value):
        if isinstance(value, str):
            try:
                return strict_json(value)
            except ValueError as error:
                raise click.BadParameter("Expected JSON.") from error
        return value
    return {"boolean": click.BOOL, "integer": int, "number": float, "string": str}.get(kind, obj)


def command_for(op: Operation) -> click.Command:
    flags = []
    for name, schema in op.args.model_json_schema()["properties"].items():
        help_text = schema.get("description", name.replace("_", " "))
        if "enum" in schema:
            help_text += " (" + ", ".join(map(str, schema["enum"])) + ")"
        if name in op.args.model_fields and op.args.model_fields[name].is_required():
            help_text += " [required]"
        spelling = "--accept-preview" if name == "apply" else "--" + name.replace("_", "-")
        flags.append(click.Option([spelling, name],
                                  type=option_type(schema), default=None, help=help_text))
    flags.extend([click.Option(["--payload"], type=str, help="Named arguments as one JSON object."),
                  click.Option(["--json", "local_json"], is_flag=True, help="Emit compact JSON.")])
    if op.scope != "read":
        flags.extend([click.Option(["--apply", "execute_write"], is_flag=True,
                                   help="Submit this action. Omit for validation only."),
                      click.Option(["--dispatch-id"], type=str, help="Reuse only for the identical action."),
                      click.Option(["--dry-run", "local_dry"], is_flag=True, help="Never dispatch a write.")])

    @click.pass_context
    @handle_error
    def run(ctx: click.Context, **kwargs: Any):
        options = ctx.find_root().obj
        payload = kwargs.pop("payload", None)
        args = strict_json(payload) if payload is not None else {}
        if not isinstance(args, dict):
            raise ValueError("A payload must be one object.")
        compact = kwargs.pop("local_json", False) or options["json"]
        uid = kwargs.pop("dispatch_id", None)
        execute = kwargs.pop("execute_write", False)
        if kwargs.pop("local_dry", False) or options["dry_run"]:
            execute = False
        for name, value in kwargs.items():
            if value is not None:
                if name in args:
                    raise ValueError("Duplicate field " + name)
                args[name] = value
        if "project" in op.args.model_fields and options["project"]:
            if args.get("project", options["project"]) != options["project"]:
                raise ValueError("Conflicting project names.")
            args["project"] = options["project"]
        result = options["api"].call(op.name, args, dispatch_id=uid, execute_write=execute)
        emit(result, compact)
        if not result["ok"]:
            raise click.exceptions.Exit(1)
    return click.Command(op.name.split("_", 1)[1].replace("_", "-"), params=flags, callback=run,
                         help=op.doc + " Access scope: " + op.scope + ".")


def shell(api: Service, project: str | None, compact: bool, dry_run: bool) -> None:
    from cli_anything.sims4.utils.repl_skin import ReplSkin
    skin = ReplSkin("sims4", version=__version__)
    skin.print_banner()
    prompt = skin.create_prompt_session() if sys.stdin.isatty() else None
    group = cli_group(api)
    while True:
        try:
            line = (skin.get_input(prompt, project_name=project or "Sims 4", modified=False)
                    if prompt else input()).strip()
            if not line:
                continue
            if line in ("quit", "exit", ":q"):
                break
            if line == "help":
                skin.help({n: cmd.help or n for n, cmd in group.commands.items()})
                continue
            if line.startswith("use "):
                name = line[4:].strip()
                api.ctx.project(name)
                project = name
                skin.success("Selected " + name)
                continue
            tokens = shlex.split(line)
            if tokens[0] in {"mcp", "serve", "bridge-stream", "repl"}:
                raise ValueError("Start a transport in its own process.")
            prefix = (["--json"] if compact else []) + (["--dry-run"] if dry_run else [])
            if project:
                prefix += ["--project", project]
            group.main(args=prefix + tokens, standalone_mode=False, prog_name="sims4")
        except (EOFError, KeyboardInterrupt):
            break
        except (click.ClickException, ValueError, OSError) as error:
            skin.error(str(error))
    skin.print_goodbye()


def cli_group(api: Service) -> click.Group:
    @click.group(invoke_without_command=True, no_args_is_help=False)
    @click.option("--config", type=click.Path(), help="Trusted .local.json binding (or SIMS4_CONFIG).")
    @click.option("--json", "use_json", is_flag=True, help="Emit compact JSON.")
    @click.option("--dry-run", is_flag=True, help="Validate writes without dispatch.")
    @click.option("--project", help="Select a project by workspace name.")
    @click.version_option(__version__)
    @click.pass_context
    def cli(ctx, config, use_json, dry_run, project):
        """Sims 4 local controls for Apex and External CAS. Mutations require --apply."""
        ctx.obj = {"api": api, "json": use_json, "dry_run": dry_run, "project": project}
        if not ctx.invoked_subcommand:
            shell(api, project, use_json, dry_run)

    @cli.command("schema")
    @click.argument("operation", required=False)
    @click.option("--openapi", "as_http", is_flag=True)
    @click.pass_context
    @handle_error
    def schema(ctx, operation, as_http):
        """Print the typed contract, scopes or an individual operation."""
        emit(openapi(api) if as_http else api.describe(operation), ctx.obj["json"])

    @cli.command("call")
    @click.argument("operation")
    @click.argument("arguments", default="{}")
    @click.option("--apply", "execute", is_flag=True)
    @click.option("--dispatch-id", type=str)
    @click.pass_context
    @handle_error
    def call(ctx, operation, arguments, execute, dispatch_id):
        """Call a named operation with a JSON object. Use - to read standard input."""
        args = strict_json(sys.stdin.buffer.read(1048577) if arguments == "-" else arguments)
        response = api.call(operation, args, dispatch_id=dispatch_id,
                            execute_write=execute and not ctx.obj["dry_run"])
        emit(response, ctx.obj["json"])
        if not response["ok"]:
            raise click.exceptions.Exit(1)

    @cli.command("mcp")
    @click.option("--domain", multiple=True, help="Expose only this group and bridge controls. Repeatable.")
    @click.pass_context
    def mcp(ctx, domain):
        """Serve discoverable typed tools via client-owned MCP stdio."""
        if ctx.obj["dry_run"]:
            api.ctx.scopes = frozenset({"read"})
        mcp_server(api, domain).run(transport="stdio")

    @cli.command("bridge-stream")
    @click.pass_context
    def bridge_stream(ctx):
        """Serve newline-delimited sims4/1 requests. EOF closes the connection."""
        if ctx.obj["dry_run"]:
            api.ctx.scopes = frozenset({"read"})
        streams(api, sys.stdin.buffer, sys.stdout.buffer)

    @cli.command("repl")
    @click.pass_context
    def repl(ctx):
        """Open an interactive prompt for the current binding."""
        shell(api, ctx.obj["project"], ctx.obj["json"], ctx.obj["dry_run"])

    domains = {}
    for op in sorted(api.actions.values(), key=lambda item: item.name):
        name = op.name.split("_", 1)[0]
        if name not in domains:
            domains[name] = click.Group(name, help=f"Inspect or control {name.replace('-', ' ')} operations.")
            cli.add_command(domains[name])
        domains[name].add_command(command_for(op))
    return cli


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    file = os.environ.get("SIMS4_CONFIG")
    try:
        if args and args[0] == "--config":
            if len(args) == 1:
                raise ValueError("Pass --config followed by a trusted .local.json path.")
            file = args[1]
        elif args and args[0].startswith("--config="):
            file = args[0].split("=", 1)[1]
        if not file:
            default = Path(sys.prefix) / "sims4.local.json"
            if not default.is_file():
                if args in (["--help"], ["--version"]):
                    click.echo("CLI-Anything Sims 4 " + __version__ +
                               "\nUse --config FILE --help for commands. Configure with "
                               "python -m cli_anything.sims4.configure --help.")
                    return
                raise ValueError("Set SIMS4_CONFIG or pass --config FILE first.")
            file = str(default)
        api = connect(file)
        code = cli_group(api).main(args=args, prog_name="cli-anything-sims4", standalone_mode=False)
        if isinstance(code, int) and code:
            raise SystemExit(code)
    except click.ClickException as error:
        emit({"protocol": PROTOCOL, "ok": False, "state": "refused", "error": error.format_message()}, True)
        raise SystemExit(error.exit_code) from None
    except (ValueError, RuntimeError, OSError, TypeError) as error:
        print(error_text(error), file=sys.stderr)
        raise SystemExit(1) from None


def mcp_entry() -> None:
    args = sys.argv[1:]
    n = 2 if args[:1] == ["--config"] else int(bool(args and args[0].startswith("--config=")))
    main([*args[:n], "mcp", *args[n:]])
