# Local TypeScript SDK

This SDK owns one `cli-anything-sims4` child process and sends `sims4/1` JSONL through `bridge-stream`. It opens no port, reads no browser session and uses no remote service. Node 22.18+ can run the TypeScript directly; Node 26 was tested.

```ts
import { Sims4Client, reads } from './index.ts';

const client = await Sims4Client.connect({
  executable: process.env.SIMS4_CLI!, // absolute reviewed CLI path
  config: process.env.SIMS4_CONFIG!, // absolute owner-managed configuration
});
try {
  const status = await reads.bridgeStatus({ client });
  const history = await reads.projectHistory({ seat: 'default' }, { client });
  const plan = await client.draft('project_open', { project: 'MyProject', generation: 0 });
  console.log(status, history, plan);
} finally {
  await client.close();
}
```

`connect()` first exports the current local OpenAPI and rejects contract drift, then performs its hello exchange using `bridge_status`. The current server has no separate unsolicited hello message. Every request and response is correlated by dispatch ID and operation. Requests are queued, bounded to 1 MiB and never retried. A timeout, child exit or malformed response closes the connection; inspect the retained write ID through `bridge_receipt` before deciding what to do next.

`read()` accepts only generated read operation names. `draft()` accepts only mutation names and always sends `execute_write:false`. Executing a mutation requires both `connect({allowWrites:true, ...})` and `execute(operation, args, {execute_write:true, dispatch_id:'an-explicit-unique-id'})`. The server still enforces grants, revisions and target checks. This package never creates a grant. Keep write IDs after interruptions; the SDK does not resubmit or reconnect automatically.

Every current operation has generated argument types in `contracts.ts`, including nullable values, arrays, nested records and enums. Runtime checks reject coercion and unknown arguments before sending. JavaScript integer inputs must be safe integers; identifiers exposed as strings retain all digits. Responses preserve the server envelope (`ok`, `state`, `result` or `error`); result fields remain open because the published schema does not specify them. Backend refusals are returned as envelopes; local validation and transport failures throw.

All **98 read operations have typed named conveniences**. API-Anything 0.12.0 generates its 92 supported conveniences unchanged apart from the reviewed local transport/result adaptation. The generator adds the six union conveniences below using indexed `InputByOperation` types from the same authoritative schema. Camel-case arguments match the supported conveniences; nullable and nested fields retain their exact wire types. All calls use the same client contract fingerprint, strict argument validator and child transport. No function calls API-Anything's web/network/browser runtime. Synthetic `.invalid` recipe URLs are generation metadata and are never executed.

| Convenience | Preserved union |
| --- | --- |
| `reads.saveDraft(...)` | `ids: string[] \| null` |
| `reads.simRelationshipTrack(...)` | `trackId: string \| null` |
| `reads.studioItems(...)` | `outfitIndex: number \| null` |
| `reads.studioPartInspect(...)` | `partIndex: number \| null` |
| `reads.transferReview(...)` | Nested form variants, nullable outfits and optional nullable `base` |
| `reads.visualCompare(...)` | Optional map of named pixel rectangles, or `null` for the full image |

For example, `reads.simRelationshipTrack({worldRevision, simId, targetSimId, trackId:null}, {client})` preserves an explicit null; omitting `trackId` omits that wire argument. The six supplemental wrappers reject unknown top-level arguments instead of silently dropping them. `generation.json` records the 92 upstream reads, six supplemental names and 98/98 coverage. The existing `client.read()` interface remains available with snake-case wire arguments.

Regenerate after registry/signature/scope changes, using the existing package:

```text
node generate.mjs --cli ABSOLUTE_CLI --config ABSOLUTE_CONFIG --api-anything-root EXISTING_API_ANYTHING_PACKAGE --evidence ABSOLUTE_EVIDENCE_FOLDER
```

For an already approved export, replace `--cli ... --config ...` with `--openapi ABSOLUTE_OPENAPI_JSON`. Regeneration uses `parseSite`, `describeOperation` and `generateClient`, retains the original upstream generated source and descriptions in the evidence folder, and emits a contract fingerprint. It does not install anything or persist a website catalog. Review generated diffs with source contract changes.

Tests require `SIMS4_CLI`, `SIMS4_CONFIG` and `SIMS4_SDK_EVIDENCE` as absolute paths. Run `node --experimental-strip-types --test test.mjs`. They derive a read-only configuration with new project/journal folders under the evidence directory and omit all game, Tray, profile and pairing bindings. Tests enumerate every read convenience, validate successful union serialization at the local child seam, and exercise malformed/null/nested inputs. All six union conveniences also make actual correlated child roundtrips whose native requests are safely refused by the offline configuration; those refusals do not qualify in-game behavior. Other real child reads cover bridge status, project history and UI workflows. No mutation is executed. `test-types.ts` checks positive and negative TypeScript cases for every supplemental union.
