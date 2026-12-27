# Work with independent occult appearance drafts

The **form** MCP group, the CLI, the local HTTP app and both SDKs use the
same operation contract. The Rust binary is `cas-form-draft` from External CAS.
It runs without a game session. Operations work on detached copies and never
modify the source save, seal, live household or incoming branch.

## Bind a workspace

Use a separate workspace for these private files. Place an independently
verified save copy and the exact canonical JSON from `verified_forms_export`
in that directory. Verify both digests independently. Do not decode and
serialize the JSON a second time. Use the same trusted context as the other
native editors and set these configuration fields.

| Field | Value |
| --- | --- |
| `form_draft` | Absolute local path of the reviewed Rust executable |
| `pins.form_draft` | Lowercase SHA-256 of that executable |
| `pins.form_draft_sources` | Map from a local source label to the binding below |
| `scopes` | Use `read` to inspect. Add `project` for detached files. |

Each source binding holds `save`, `save_sha256`, `export`, `export_sha256`
and `sim_id`. Supply ordinary filenames and the Sim ID as a string.
Paths and executable choices are never supplied by a remote caller.

## Edit one or more rows

1. Call `form_draft_inspect` with `source_id`. Distinguish a sealed appearance
   from a wrapper stored in the native save.
2. Call `form_draft_branch` with the same source, an exact `form_flag`,
   a fresh 32-character lowercase hexadecimal `branch_id` and a new
   `.casappearance` filename.
3. Pass the returned output name, output SHA-256 and revision together as
   `archive` to `form_draft_restore`. Keep IDs as strings. This returns the
   exact native outfit occurrences, colors, object IDs and layer slots.
4. Use `form_draft_review` for a single row, a selection or a whole outfit.
   For a selection use `kind=rows` and copy each complete reviewed row into
   its `target`. Change `part_id`, `color`, or both. A channel edit names a
   16-bit stored value in one of brightness, saturation, hue and opacity.
   A whole outfit must account for every existing occurrence.
5. Present the affected rows. Submit `form_draft_apply` only with the same
   archive, edits and returned `review_sha256`. Choose a fresh output file.
6. `form_draft_undo` and `form_draft_redo` each publish a new version.
   `form_draft_export` writes an archive or a typed appearance payload.

## Resolve concurrent edits

Use `form_draft_rebase_review` with two distinct branch archives from the
same sealed form. Supply `current`, `incoming`, `source_id`, a scope
(`all` or specific outfit and part indices) and an empty `choices` list.
Copy each reviewed field key into its decision and choose `keep_current`
or `apply_incoming`. A color channel is separate from its part and from the
other channels. Only selected incoming changes are eligible.

Repeat the review with the chosen decisions. Display the resulting preview.
`form_draft_rebase_apply` requires the same archives, scope, choices, original
`review_sha256` and chosen `preview_sha256`. A different head or unresolved
conflict stops the operation. A current branch with redo history must return
to its latest revision before merging. Both inputs remain available.

Project operations validate by default. A write needs `execute_write=true`
and a distinct dispatch ID. Use the original ID to retrieve its journal
receipt if the outcome is uncertain. The CLI equivalent uses `--apply` and
`--dispatch-id`. Inspect exact schemas with `cli-anything-sims4 --json schema
form_draft_rebase_apply`.

These tools preserve the sealed typed appearance and opaque outfit bytes.
They cannot certify that a replacement asset is installed, eligible for an
occult form or rendered like the game. They never grant authority to publish
a replacement Sim to a running game.
