/** Compile-only public contract checks. Never run: no bridge is constructed here. */
import type { Sims4Client, OperationInputs, InputByOperation } from './index.ts';
import { reads } from './index.ts';

export function checkPublicTypes(client: Sims4Client) {
  client.read('bridge_status', {});
  client.read('project_history', { seat: 'SdkTest' });
  client.draft('project_open', { project: 'SdkDraft', generation: 0 });
  client.execute('project_open', { project: 'SdkDraft', generation: 0 },
    { execute_write: true, dispatch_id: 'unique_dispatch_001' });
  reads.projectHistory({ seat: 'SdkTest' }, { client });
  const draft = { name: 'copy.casappearance', revision: '0'.repeat(64), sha256: '1'.repeat(64) };
  const incoming = { ...draft, name: 'incoming.casappearance' };
  const target = { outfit_index: 0, part_index: 4 };
  const outfit = { outfit_index: 0, outfit_id: '0x0000000000000001', outfit_sha256: '2'.repeat(64) };
  reads.formDraftReview({ sourceId: 'current', archive: draft, edits: { kind: 'whole_outfit', outfit,
    rows: [{ part_index: 0, color: { kind: 'channel', channel: 'hue', bits: 100 } }] } }, { client });
  reads.formDraftRebaseReview({ sourceId: 'current', current: draft, incoming,
    scope: { kind: 'rows', rows: [target] },
    choices: [{ key: { row: target, field: 'part' }, choice: 'keep_current' }] }, { client });
  // @ts-expect-error every rebase choice needs an exact field and occurrence
  reads.formDraftRebaseReview({ sourceId: 'current', current: draft, incoming, scope: {kind: 'all'}, choices: [true] }, {client});
  // @ts-expect-error the editor needs an exact archive revision
  reads.formDraftReview({ sourceId: 'current', archive: 'copy', edits: { kind: 'rows', rows: [] } }, { client });
  reads.saveDraft({ save: 'Sample.save', ids: null }, { client });
  reads.simRelationshipTrack({ worldRevision: 'r', simId: '1', targetSimId: '2', trackId: null }, { client });
  reads.studioItems({ simId: '1', form: 1, expectedRevision: 'r', outfitIndex: null }, { client });
  reads.studioPartInspect({ simId: '1', form: 1, outfitIndex: 0, bodyType: 1, partIndex: null }, { client });
  const selector: InputByOperation['transfer_review']['source'] = {
    document: { kind: 'save', name: 'Sample.save', revision: 'r' }, sim_id: '1', sim_revision: 'r',
    form: { kind: 'occult', index: 0, occult_type: null }, form_revision: 'r', outfit: null };
  reads.transferReview({ source: selector, current: selector, base: null }, { client });
  // @ts-expect-error nullable string track IDs cannot become numbers
  reads.simRelationshipTrack({ worldRevision: 'r', simId: '1', targetSimId: '2', trackId: 3 }, { client });
  // @ts-expect-error nullable arrays retain string member types
  reads.saveDraft({ save: 'Sample.save', ids: [1] }, { client });
  // @ts-expect-error nullable outfit indexes retain integer input types
  reads.studioItems({ simId: '1', form: 1, expectedRevision: 'r', outfitIndex: false }, { client });
  // @ts-expect-error part indexes cannot become strings
  reads.studioPartInspect({ simId: '1', form: 1, outfitIndex: 0, bodyType: 1, partIndex: '0' }, { client });
  // @ts-expect-error nested union discriminator is exact
  reads.transferReview({ source: { ...selector, form: { kind: 'invented' } }, current: selector }, { client });
  reads.visualCompare({ gameFrame: 'a'.repeat(32), externalRun: 'sample',
    regions: { torso: { x: 120, y: 80, width: 165, height: 220 } } }, { client });
  // @ts-expect-error regions must be a named dictionary or null
  reads.visualCompare({ gameFrame: 'a'.repeat(32), externalRun: 'sample', regions: false }, { client });
  // @ts-expect-error write operations cannot use read()
  client.read('project_open', { project: 'SdkDraft', generation: 0 });
  // @ts-expect-error numeric arguments are not strings
  client.draft('project_open', { project: 'SdkDraft', generation: '0' });
  // @ts-expect-error explicit execution requires a dispatch ID
  client.execute('project_open', { project: 'SdkDraft', generation: 0 }, { execute_write: true });
  // @ts-expect-error draft options cannot opt into writes
  client.draft('project_open', { project: 'SdkDraft', generation: 0 }, { execute_write: true });
  // @ts-expect-error invented operations are outside the contract
  client.read('invented_operation', {});
  // @ts-expect-error flags are transport options, not operation arguments
  const invalid: OperationInputs['project_open'] = { project: 'SdkDraft', generation: 0, execute_write: true };
  void invalid;
}
