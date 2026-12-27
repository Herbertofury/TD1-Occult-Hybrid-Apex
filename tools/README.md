# Local runtime and development interfaces

The [agent harness](../agent-harness/README.md) defines the local CLI, MCP, ASGI and SDK operations in one registry. The clients can inspect the registry independently of a running game. A verified request can still fail if an operation's runtime, capabilities, source package or original record is unavailable.

## Which components are distributed

The development branch includes the interface source and independently reviewed libraries. The game installation, profile bindings, original saves, mod packages, private compatibility evidence and machine-specific deployment approvals stay with the workstation owner. This source snapshot is not a player release. It does not include every native and in-game backend.

Use the supported installer for the game and obtain creator content from the creator. For operations requiring a particular game patch, provide the matching local runtime and its own reviewed bindings. Never fill a missing identity or fingerprint from a different installation.

## Verification

- Discover the available operations with `cli-anything-sims4 --json schema`.
- Use `bridge status` with an isolated binding to check its sources and scopes before starting a session.
- Use `verified_forms_export` only with approved offline copies of a matching native save and Apex evidence. A recovered form cannot authorize a Live change.
- Use `visual_compare` to measure original game and editor pixels at identical dimensions. A pixel comparison alone cannot establish scene equivalence.
- A submitted action with an unknown outcome needs its original receipt and an independent native observation. Never submit it again just because a client timed out.
