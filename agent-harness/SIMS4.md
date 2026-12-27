# Sims 4 integration harness

Apex owns validated game-thread actions. External CAS owns native project revisions, Tray I/O, offline save copies, rendering and editing. Loading this harness starts neither application.

| Workflow | Existing source of truth | Route |
| --- | --- | --- |
| Open the game, inspect its state | Signed retail launcher and marked test journal | game, apex |
| Find households, inspect outfits, edit and export | Native cas-project | household, project, part, color, tray |
| Browse, compare and copy saves | Native cas-save | save |
| Select a Sim and manage a form | Apex game-thread queue | sim, occult, studio, cas |
| Inspect priorities and overrides | Resource.cfg, DBPF, script archive metadata | mods |
| Validate graphics | Native captures and pixel comparisons | preview |
| Inspect development tools | Pinned local providers | tools |

The CLI, SDK, MCP and request stream use the same operation IDs. Writes have an explicit scope, request ID and durable result. New folder publication preserves the previous revision. Sessions collect pointers to revisions. No shadow Sim is ever written back as a full replacement.

Actual game admission is separate from local access to a Tray project. A native file round trip cannot establish visual parity, animation, mod compatibility, gameplay saving, or stability. Run closed-game and Live tests separately. Keep captures and installed content private.
