# Sims 4 agent harness

The shared registry exposes the Sims 4 game, Apex game-thread operations and External CAS native file operations through the same typed contract. Use the local CLI for one-shot tasks, stdio MCP for a tool host, the Python SDK for in-process use, or `bridge-stream` for a client-owned JSONL connection. The TypeScript SDK uses the same stream.

## Working with a Sim

[Independent form drafts](FORM_DRAFTS.md) covers sealed sources, selective color and part edits, conflict choices and undoable merges. Use the separate Live owner tools for game-thread review and Apply.

The existing household editor can initially show the other member. After a bound selected-hybrid entry, `cas_room_focus` verifies the two household portraits, selects the intended member when needed and rechecks the visible name. This operation cannot edit an appearance or authorize an exit. Use `cas_room_inspect` for a fresh observation before the next action.

## Use the local runtime

Use the existing project's Python 3.13+ harness environment. For a new approved development environment, install from this checkout with `python -m pip install -e ./agent-harness` from the repository root. Obtain the reviewed `.local.json` binding from the workstation owner. It specifies allowed scopes, reviewed native executable pins, and separate local workspace and scratch roots. Supply it through `SIMS4_CONFIG` or pass `--config FILE` as the first option. Keep binding files and private outputs in the approved local workspace. [Local data and retention](DATA-PROTECTION.md)

~~~text
cli-anything-sims4 --help
cli-anything-sims4 --json schema
cli-anything-sims4 --json schema project_history
cli-anything-sims4 --json schema --openapi
cli-anything-sims4 --json bridge status
cli-anything-sims4 --json project history --seat default
~~~

The first four commands work for discovery without a binding. Bound reads such as `bridge status` and `project history` confirm the actual configuration and selection. Every grouped command has `--help`. `call OPERATION -` accepts a named JSON object on stdin. Consult the agent skill for routes, write handling and Seatweave examples. [CLI-Anything skill](../skills/cli-anything-sims4/SKILL.md)

| Task | Use |
| --- | --- |
| Work on exported Tray groups or isolated save copies | `household list`, `save browse`, `save inspect --source copies`, `project status` and `project slots` |
| Verify a local native editor result | Reopen the new project or save, then compare exact revision and slot data |
| Inspect an admitted disposable game session | `apex status`, `cas status` and the relevant typed read |
| Inspect published render evidence | `preview recipes`, `preview latest` and `preview diff` |
| Plan concurrent native work | `seatweave status` and `seatweave plan` with ordered jobs and explicit dependency IDs |

External CAS owns offline project revisions and file publication. Apex owns validated game-thread actions. Keep original profiles read-only, publish edits to unused output names, and require a separately authorized matching disposable profile before live operations. Preserve each Sim's shared Human appearance and independent owned forms. Offline native readback, runtime readiness and player-facing qualification are separate evidence gates. [Harness integration map](SIMS4.md) [Apex QA workflow](../docs/CAS_AGENT_TEST.md)

## Connect a local client

| Interface | Connect and discover |
| --- | --- |
| MCP | Let the host start `cli-anything-sims4 mcp --domain project` using the reviewed binding. Discover the visible tools with `tools/list`. Bridge controls are also exposed. |
| JSONL | Start the child with `cli-anything-sims4 bridge-stream`. Send `protocol: "sims4/1"`, `operation`, `arguments`, and a unique `dispatch_id` per request. Read one response per line. |
| Python | Use `Client(config, grants={"read"})` from `cli_anything.sims4.sdk`. Discover operations with `describe()` or `openapi()`. |
| Local API | Pass `client.asgi()` to a trusted in-process HTTP client. Read `GET /openapi.json` and send argument objects to `POST /v1/OPERATION`. |
| TypeScript | Connect with `Sims4Client.connect({ executable, config })` and use `read()`, `draft()` or authorized `execute()`. Regenerate from the installed CLI's OpenAPI if the client reports contract drift. [TypeScript SDK](sdk/README.md) |

The CLI reports `plan` for validation-only mutations. Use `--apply` on an authorized CLI write and retain the explicit `--dispatch-id`. Other clients use `execute_write: true` and `dispatch_id`. Review the operation-specific target, current revision and scope first. After an interruption, use `bridge receipt --id ID` or `bridge_receipt` with the retained ID. Pending or unresolved results require checking the target and existing receipt before any further write. The local adapters start no game or network listener when opened. [Bridge data map](BRIDGE.md)

## Qualification

Plan Seatweave jobs without dispatch first. A submitted batch needs the `project` scope, outer execution consent, and separate consent and applicable scope for every write job. Review individual job states as well as the outer response. For a native offline run over approved development copies, follow the launcher and resume procedure in the qualification guide. [Seatweave qualification](SEATWEAVE_QA.md) [Harness tests](cli_anything/sims4/tests/TEST.md)
