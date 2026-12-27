---
name: cli-anything-sims4
description: Use the local Sims 4 harness to inspect or operate Apex and External CAS through the CLI, stdio MCP, Python or TypeScript SDK, local API, JSONL bridge, and Seatweave.
---

# Sims 4, Apex and External CAS

Use the installed `cli-anything-sims4` from the project's Python 3.13+ environment. Enable the owner-reviewed `.local.json` binding through `SIMS4_CONFIG` or pass `--config FILE` as the first option. The binding selects the workspace, private scratch, reviewed native executable pins, and allowed scopes. Use a read-only binding for inspection. Keep credentials, pairing material, identifiers, exported game data and capture paths local.

## Discover the actual contract

~~~text
cli-anything-sims4 --help
cli-anything-sims4 --json schema
cli-anything-sims4 --json schema project_status
cli-anything-sims4 --json schema --openapi
cli-anything-sims4 --json bridge status
~~~

`schema` uses underscore-separated operation IDs. The grouped CLI uses hyphenated verbs, such as `project status` and `bridge receipt`. Use `GROUP VERB --help` for the flags or `call OPERATION -` to read one object of named arguments from stdin. With `--json`, inspect the envelope's `ok`, `state`, `result` or `error` and retain `dispatch_id`. The explicit `repl` command uses the same binding and contract.

| Work | Command groups |
| --- | --- |
| Inspect native ownership, readiness and capabilities | `bridge`, `apex`, `game`, `tools` |
| Inspect or edit exported appearance projects | `household`, `project`, `part`, `color`, `history`, `tray` |
| Inspect or work with isolated save copies and package metadata | `save`, `mods`, `transfer` |
| Observe or operate the admitted game and its CAS owners | `cas`, `sim`, `occult`, `studio`, `owner`, `link` |
| Inspect or operate supported gameplay and UI workflows | `menu`, `screen`, `ui`, `world`, `interaction` |
| Inspect capture evidence and coordinate tasks | `preview`, `seatweave` |

## Choose the correct owner and target

- For closed-game work, External CAS handles native Tray groups, appearance projects and save copies. Find a complete group with `household list`, inspect its key, and import to an unused project name only when authorized. Use `project status` and `project slots` to obtain the exact revision and slot. Read `project history` for the seat and generation before changing its selection. Check publication with an independent native reopen and use unused names for outputs.
- For an already admitted and authorized disposable profile, Apex handles game-thread work. Start with `apex status` and the relevant read commands such as `cas status` and `ui workflows`. Resolve the current household, Sim, independently owned form, outfit and revision together. Keep one shared Human appearance per Sim and preserve each distinct alternate form. Scope pair linking or copying to the observed pair and explicit direction. Refresh identity after a revision or ownership change.
- Keep the original player profile read-only. Validate native outputs separately from game rendering, gameplay, save/load and Gallery behavior. Keep the active in-game session and production profile outside offline operations.

~~~text
cli-anything-sims4 --json project history --seat default
cli-anything-sims4 --json project status --project PROJECT_NAME
cli-anything-sims4 --json save inspect --source copies --save SAVE_FILENAME
cli-anything-sims4 --json project open --project PROJECT_NAME --generation OBSERVED_GENERATION --dry-run
cli-anything-sims4 --json bridge receipt --id RETAINED_DISPATCH_ID
~~~

Replace uppercase placeholders with observed local values. A `plan` confirms argument validation and reports whether the scope is available. Backend target checks occur on dispatch. For an authorized write, use `--apply --dispatch-id UNIQUE_ID` after checking the current target and scope. In non-CLI transports, pass `execute_write: true` and the retained `dispatch_id`. Validation is the default. If a write times out, the client disconnects, or a receipt is pending or unresolved, look up its exact ID and inspect the target. For a queued Apex CAS result, use the original native UUID with `cas result` where the contract calls for it. Never submit a replacement ID to recover an uncertain write.

## Use local clients

- **MCP stdio.** Configure the host to launch the reviewed `cli-anything-sims4` executable, with arguments `mcp --domain project --domain seatweave` and the approved `SIMS4_CONFIG` in its environment. Select only the domains needed. The bridge controls remain available when filtering. Use `tools/list` to discover typed tools, then call `project_history` with `{"seat":"default"}`. Read tool errors for the returned refusal or unresolved state.
- **JSONL bridge.** Launch `cli-anything-sims4 bridge-stream` as a client-owned child, send one UTF-8 JSON object per line, and match the reply by operation and dispatch ID. Each request is bounded to 1 MiB. EOF closes the child.
- **Python SDK and API.** Import `Client` from `cli_anything.sims4.sdk`. Construct `Client(config, grants={"read"})` to narrow access. Use `client.describe()`, `client.project_history(seat="default")` and `client.openapi()`. `client.asgi()` returns an in-process HTTP adapter. Send `GET /openapi.json` or `POST /v1/project_history` with a JSON argument object using a trusted in-process client. Keep the adapter private and local.
- **TypeScript SDK.** Use the in-repository `agent-harness/sdk` entry point with Node 22.18+. Open `Sims4Client.connect({ executable, config })` with reviewed absolute paths. If it reports a contract change, regenerate from the installed CLI's OpenAPI with `agent-harness/sdk/generate.mjs` and verify the generated diff before reconnecting. Use `client.read("project_history", { seat: "default" })` and close it in `finally`. Use `draft()` for validation. Approved execution additionally requires `allowWrites: true` on the connection and `execute_write: true` with an explicit `dispatch_id` on `execute()`.

~~~json
{"protocol":"sims4/1","operation":"project_history","arguments":{"seat":"default"},"dispatch_id":"read-history-001"}
~~~

## Coordinate work with Seatweave

Use `seatweave status` to check the pinned scheduler and `seatweave plan` to see ordering and conflicts before scheduling. Each job has a unique dispatch ID `id`, a `seat`, an operation ID, named `arguments` and optional `after` IDs referring to earlier jobs. Every write job also needs explicit `execute_write: true` and its own applicable scope. Keep independent resource owners separate and set a bounded `parallelism`.

Save the following read-only batch request as `jobs.json` in approved scratch and pipe it to `cli-anything-sims4 --json call seatweave_plan -`.

~~~json
{
  "parallelism": 2,
  "jobs": [
    {"id":"batch-health-001","seat":"review","operation":"bridge_status","arguments":{}},
    {"id":"batch-history-001","seat":"review","operation":"project_history",
     "arguments":{"seat":"review"},"after":["batch-health-001"]}
  ]
}
~~~

Scheduling even a read-only batch through `seatweave run` requires the `project` scope and explicit outer execution consent. Review the order and resource conflicts, keep the outer and per-job IDs, then use `cli-anything-sims4 --json call seatweave_run - --apply --dispatch-id UNIQUE_BATCH_ID` with the reviewed JSON on stdin if authorized. Check each outcome and receipt. Conflicting jobs wait and a failed dependency blocks its dependents. After an interruption, inspect retained receipts by ID before deciding how to proceed.

## Observe previews

Start with `cli-anything-sims4 --json preview recipes`. For a reviewed project and recipe, use `preview capture --project PROJECT_NAME --recipe RECIPE_NAME --dry-run` to validate the invocation. For an authorized publication, use the same command with `--apply --dispatch-id UNIQUE_CAPTURE_ID` in place of `--dry-run`. Publication requires the `preview` scope and the native source evidence listed for the recipe.

Use `cli-anything-sims4 --json preview latest --project PROJECT_NAME` to find a published bundle. With CLI Hub installed, inspect the returned bundle directory using `cli-hub previews inspect BUNDLE_DIRECTORY --json`. Run `preview diff --help` for the native-size comparison options. Keep captures and artifact paths private.
