# Opt-in game-thread profiling

These `sims4/1` operations use the existing native `test_profile` receiver. No
profiling runs during registration. The existing core tick automatically stops
a requested 1–30 second sample. Profiling adds overhead; these samples do not
measure uninstrumented frame latency.

| Operation | Scope | Required arguments |
| --- | --- | --- |
| `apex_profile_start` | `live` | `expected_pid`, integer `seconds` (1–30), `label` (1–80 plain characters) |
| `apex_profile_status` | `read` | `expected_pid` |
| `apex_profile_stop` | `live` | `expected_pid`, `expected_label`, `expected_revision` from the running sample |

Use a distinct label for each sample. Start refuses an active sample. Stop
checks the current label and paired PID/script generation; if the sample has
already completed automatically, it returns readback without submitting Stop.
It does not poll or restart a sample. Each explicit start/stop needs a retained
unique dispatch ID and `execute_write:true`; default calls validate only.
Reusing the same ID and identical arguments returns the journaled result.
Conflicting arguments are refused. If completion is uncertain, retain the
native request ID and inspect receipts rather than resubmitting the action.

Python SDK methods, JSONL `bridge-stream`, in-process HTTP `/v1/apex_profile_*`,
CLI `apex profile-start/status/stop` and MCP `--domain apex` share the registry.
The TypeScript SDK provides `reads.apexProfileStatus({expected_pid}, {client})`,
`client.draft('apex_profile_start', args)` and typed `client.execute(...)`.
Executing writes also requires the client's explicit write opt-in and the
server's existing `live` grant. No additional scope or configuration is created.

Completed results expose at most 80 rows each for self and cumulative time.
Rows preserve line, call counts and milliseconds, but return source filenames
without private absolute paths. Unknown or malformed native results preserve an
unresolved request identity. Results do not claim appearance changes, saving,
reload parity or general performance gains.

The headless tests cover the actual retained QA16 profile, schema bounds,
PID changes, post-request identity loss, duplicate/conflicting dispatch IDs,
auto-completion, minimization, CLI/SDK/OpenAPI and real MCP tool schemas.
API-Anything 0.12.0 regeneration and real offline child-process SDK roundtrips
are retained under `.local/evidence/api-sdk/runtime-profile/`. In-game proof of
these newly exposed operations remains an owner-operated gate.
