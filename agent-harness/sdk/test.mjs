import assert from 'node:assert/strict';
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { resolve, isAbsolute } from 'node:path';
import test from 'node:test';
import { Sims4Client, reads, CONTRACT_SHA256 } from './index.ts';
import { OPERATIONS } from './contracts.ts';
import { ChildBridge } from './child-bridge.mjs';
import { assertArguments } from './validation.mjs';
import { operationsFromOpenApi, argumentSchema, fingerprint } from './contract-utils.mjs';

const executable = process.env.SIMS4_CLI;
const sourceConfig = process.env.SIMS4_CONFIG;
const evidence = process.env.SIMS4_SDK_EVIDENCE;
if (![executable, sourceConfig, evidence].every(path => path && isAbsolute(path))) {
  throw new Error('Tests require absolute SIMS4_CLI, SIMS4_CONFIG and SIMS4_SDK_EVIDENCE.');
}
await mkdir(evidence, { recursive: true });
const source = JSON.parse((await readFile(sourceConfig, 'utf8')).replace(/^\uFEFF/, ''));
const workspace = resolve(evidence, 'projects');
const scratch = resolve(evidence, 'state');
await mkdir(workspace, { recursive: true });
await mkdir(scratch, { recursive: true });
// Reuse the real approved CLI/adapters, but isolate even the read-history journal. No game binding.
const localConfig = { schema: 'sims4/1', apex: source.apex, workspace, scratch, scopes: ['read'] };
for (const key of ['editor', 'external', 'save_editor', 'link', 'pins', 'tools']) {
  if (source[key] !== undefined) localConfig[key] = source[key];
}
const config = resolve(evidence, 'sdk-test.local.json');
await writeFile(config, JSON.stringify(localConfig, null, 2));
const options = { executable, config, timeoutMs: 30_000 };
const results = [];
const camel = name => name.replace(/_([a-z0-9])/g, (_, letter) => letter.toUpperCase());
const slot = { document: { kind: 'save', name: 'NeverOpened.save', revision: 'a'.repeat(64) },
  sim_id: '1', sim_revision: 'b'.repeat(64), form: { kind: 'occult', index: 0, occult_type: null },
  form_revision: 'c'.repeat(64), outfit: null };
const journal = { name: 'local.casappearance', sha256: 'a'.repeat(64), revision: 'b'.repeat(64) };
const whole = { kind: 'whole_outfit', outfit: { outfit_index: 0, outfit_id: '0x0000000000000001',
  outfit_sha256: 'c'.repeat(64) }, rows: [{ part_index: 0, color: { kind: 'channel', channel: 'hue', bits: 1024 } }] };
const unionCases = [
  ['form_draft_rebase_review',
    { sourceId: 'offline', current: journal, incoming: journal, scope: { kind: 'all' }, choices: [] },
    { source_id: 'offline', current: journal, incoming: journal, scope: { kind: 'all' }, choices: [] },
    { scope: { kind: 'rows', rows: [{ part_index: 1 }] } }],
  ['form_draft_review', { sourceId: 'offline', archive: journal, edits: whole },
    { source_id: 'offline', archive: journal, edits: whole }, { edits: { kind: 'rows', rows: [false] } }],
  ['save_draft', { save: 'NeverOpened.save', ids: null, source: 'copies' },
    { save: 'NeverOpened.save', ids: null, source: 'copies' }, { ids: [1] }],
  ['sim_relationship_track', { worldRevision: 'observed', simId: '1', targetSimId: '2', trackId: null },
    { world_revision: 'observed', sim_id: '1', target_sim_id: '2', track_id: null }, { trackId: 3 }],
  ['studio_items', { simId: '1', form: 1, expectedRevision: 'observed', outfitIndex: null },
    { sim_id: '1', form: 1, expected_revision: 'observed', outfit_index: null }, { outfitIndex: false }],
  ['studio_part_inspect', { simId: '1', form: 1, outfitIndex: 0, bodyType: 1, partIndex: null, color: false },
    { sim_id: '1', form: 1, outfit_index: 0, body_type: 1, part_index: null, color: false }, { partIndex: '0' }],
  ['transfer_review', { source: slot, current: slot, base: null },
    { source: slot, current: slot, base: null }, { base: {} }],
  ['visual_compare', { gameFrame: 'a'.repeat(32), externalRun: 'review-frame', regions: null },
    { game_frame: 'a'.repeat(32), external_run: 'review-frame', regions: null }, { regions: false }],
];

test('all read conveniences preserve upstream generation and complete unions', async () => {
  const names = Object.keys(OPERATIONS).filter(name => OPERATIONS[name].scope === 'read');
  const functions = Object.keys(reads).filter(name => typeof reads[name] === 'function');
  assert.equal(names.length, 102);
  assert.ok(names.includes('form_draft_rebase_review'));
  assert.ok(names.includes('form_draft_inspect') && names.includes('form_draft_restore'));
  assert.ok(names.includes('verified_forms_export'));
  assert.ok(names.includes('game_launch_health'));
  assert.ok(names.includes('visual_compare'));
  assert.deepEqual(functions.sort(), names.map(camel).sort());
  const generation = JSON.parse(await readFile(resolve(evidence, 'generation.json'), 'utf8'));
  assert.equal(generation.api_anything_generated_reads, names.length - unionCases.length);
  assert.equal(generation.read_conveniences, names.length);
  assert.equal(generation.all_reads_have_conveniences, true);
  assert.deepEqual(generation.supplemental_typed_read_unions, unionCases.map(([name]) => name));
});

test('union conveniences preserve nulls, nested variants and exact wire keys; malformed inputs send nothing', async () => {
  const calls = [];
  // Real local client schema/access validation, with only the final child seam replaced.
  const client = Object.create(Sims4Client.prototype);
  client.bridge = { request(operation, args, execute) {
    calls.push({ operation, args, execute });
    return Promise.resolve({ protocol: 'sims4/1', operation, dispatch_id: 'union_mock_001',
      ok: true, state: 'completed', result: { inspected: true } });
  } };
  for (const [name, input, wire, malformed] of unionCases) {
    const fn = reads[camel(name)];
    const result = await fn(input, { client });
    assert.equal(result.ok, true);
    assert.deepEqual(calls.at(-1), { operation: name, args: wire, execute: false });
    const count = calls.length;
    for (const bad of [{ ...input, ...malformed }, { ...input, execute_write: true }, null, [],
      { ...input, unexpected: 1 }]) await assert.rejects(fn(bad, { client }), TypeError);
    await assert.rejects(fn(input), /Supply/);
    assert.equal(calls.length, count);
  }
  const omitted = await reads.simRelationshipTrack({ worldRevision: 'observed', simId: '1', targetSimId: '2', trackId: undefined }, { client });
  assert.equal(omitted.ok, true);
  assert.equal(Object.hasOwn(calls.at(-1).args, 'track_id'), false);
});

test('union reads make correlated real child roundtrips and safely refuse without a game or native bindings', async () => {
  const client = await Sims4Client.connect(options);
  try {
    assert.equal(client.hello.result.has_profile, false);
    for (const [name, input] of unionCases) {
      const result = await reads[camel(name)](input, { client });
      assert.equal(result.protocol, 'sims4/1');
      assert.equal(result.operation, name);
      assert.equal(result.ok, false);
      assert.equal(result.state, 'refused');
      assert.match(result.dispatch_id, /^[A-Za-z0-9][A-Za-z0-9_.-]{7,95}$/);
      results.push(result);
    }
  } finally { await client.close(); }
});

test('all exported operation schemas preserve their authoritative arguments and scope', async () => {
  const spec = JSON.parse(await readFile(resolve(evidence, 'openapi.json'), 'utf8'));
  const operations = operationsFromOpenApi(spec);
  assert.equal(fingerprint(operations), CONTRACT_SHA256);
  assert.equal(Object.keys(OPERATIONS).length, operations.length);
  for (const op of operations) {
    assert.equal(OPERATIONS[op.name].scope, op.scope);
    assert.deepEqual(OPERATIONS[op.name].input, argumentSchema(op));
  }
});

test('strict local validation rejects coercion, unknown fields, unsafe integers and nested invalid data', () => {
  const schema = OPERATIONS.project_open.input;
  for (const value of [
    { project: 'SdkDraft', generation: '0' },
    { project: 'SdkDraft', generation: 0, execute_write: true },
    { project: 'SdkDraft', generation: Number.MAX_SAFE_INTEGER + 1 },
    { project: 'SdkDraft', generation: NaN },
    JSON.parse('{"project":"SdkDraft","generation":0,"constructor":"unexpected"}'),
  ]) assert.throws(() => assertArguments(schema, value), TypeError);
  assertArguments(schema, { project: 'SdkDraft', generation: 0 });
  const transfer = { sim_id: '123', form: 0, expected_revision: 'observed', clipboard_id: 'clipboard',
    clipboard_sha256: 'a'.repeat(64), mode: 'outfits', pairs: [{ source_index: 0, source_id: 'source',
      target_index: 0, target_id: 'target', slots: [{ source_index: 0, source_part_id: '123',
        target_index: null, target_part_id: null, body_type: 1 }] }] };
  assertArguments(OPERATIONS.studio_appearance_transfer.input, transfer);
  const malformed = structuredClone(transfer);
  malformed.pairs[0].slots[0].body_type = '1';
  assert.throws(() => assertArguments(OPERATIONS.studio_appearance_transfer.input, malformed), TypeError);
  assertArguments(OPERATIONS.sim_relationship_track.input,
    { world_revision: 'observed', sim_id: '1', target_sim_id: '2', track_id: null });
  const changed = { openapi: '3.1.0', paths: { '/v1/bad': { post: { operationId: 'bad', 'x-access': 'live',
    requestBody: { content: { 'application/json': { schema: { type: 'object', properties: {}, additionalProperties: false } } } } } } } };
  assert.notEqual(fingerprint(operationsFromOpenApi(changed)), CONTRACT_SHA256);
});

test('nested component changes invalidate the client and unsafe references fail closed', async () => {
  const doc = JSON.parse(await readFile(resolve(evidence, 'openapi.json'), 'utf8'));
  const model = doc.components.schemas.studio_appearance_transfer__TransferOutfit;
  assert.ok(model);
  const original = fingerprint(operationsFromOpenApi(doc));
  model.properties.extra_revision = { type: 'integer' };
  assert.notEqual(original, fingerprint(operationsFromOpenApi(doc)));
  for (const ref of ['https://example.invalid/schema', '#/components/schemas/missing',
    '#/components/schemas/studio_appearance_transfer__TransferOutfit', '#/components/schemas/__proto__']) {
    model.properties.extra_revision = { $ref: ref };
    assert.throws(() => operationsFromOpenApi(doc), /ref/i);
  }
});

test('response framing preserves split Unicode and refuses miscorrelated envelopes', () => {
  const response = { protocol: 'sims4/1', operation: 'bridge_status', dispatch_id: 'framing_test_001',
    ok: true, state: 'completed', result: { text: 'é' } };
  const frame = Buffer.from(JSON.stringify(response) + '\n');
  const split = frame.indexOf(Buffer.from('é')) + 1;
  const received = [];
  const failures = [];
  const bridge = Object.create(ChildBridge.prototype);
  bridge.buffer = Buffer.alloc(0);
  bridge.fail = error => failures.push(error.message);
  const timer = setTimeout(() => {}, 1000);
  bridge.pending = { id: 'framing_test_001', operation: 'bridge_status', timer, resolve: value => received.push(value) };
  bridge.receive(frame.subarray(0, split));
  assert.equal(received.length, 0);
  bridge.receive(frame.subarray(split));
  assert.deepEqual(received, [response]);
  assert.deepEqual(failures, []);
  bridge.pending = { id: 'different_request_001', operation: 'bridge_status', resolve: value => received.push(value) };
  bridge.receive(frame);
  assert.equal(received.length, 1);
  assert.match(failures[0], /uncorrelated/);
});

test('real child bridge hello, generated reads, concurrent calls and validation-only drafts', async () => {
  const client = await Sims4Client.connect(options);
  try {
    assert.equal(client.hello.protocol, 'sims4/1');
    assert.equal(client.hello.ok, true);
    assert.equal(client.hello.result.game_contacted, false);
    assert.equal(client.hello.result.has_profile, false);
    const [status, history, workflows] = await Promise.all([
      reads.bridgeStatus({ client }),
      reads.projectHistory({ seat: 'SdkReadOnlyTest' }, { client }),
      reads.uiWorkflows({ client }),
    ]);
    for (const response of [status, history, workflows]) {
      assert.equal(response.ok, true);
      assert.equal(response.protocol, 'sims4/1');
      assert.match(response.dispatch_id, /^[A-Za-z0-9][A-Za-z0-9_.-]{7,95}$/);
      results.push(response);
    }
    assert.equal(history.result.generation, 0);
    assert.equal(history.result.project, null);
    const plan = await client.draft('project_open', { project: 'SdkPlannedProject', generation: 0 },
      { dispatch_id: 'sdk_validation_plan_001' });
    assert.equal(plan.ok, true);
    assert.equal(plan.state, 'plan');
    assert.equal(plan.result.backend_invoked, false);
    assert.equal(plan.result.permitted, false);
    results.push(plan);
    const profileStart = await client.draft('apex_profile_start',
      { expected_pid: 123, seconds: 2, label: 'sdk-headless-validation' },
      { dispatch_id: 'sdk_profile_start_draft_001' });
    assert.equal(profileStart.state, 'plan');
    assert.equal(profileStart.result.backend_invoked, false);
    assert.equal(profileStart.result.permitted, false);
    const profileStop = await client.draft('apex_profile_stop',
      { expected_pid: 123, expected_label: 'sdk-headless-validation', expected_revision: 'a'.repeat(64) },
      { dispatch_id: 'sdk_profile_stop_draft_001' });
    assert.equal(profileStop.state, 'plan');
    assert.equal(profileStop.result.backend_invoked, false);
    for (const seconds of [0, 31, true, '2']) {
      assert.throws(() => client.draft('apex_profile_start',
        { expected_pid: 123, seconds, label: 'sdk-invalid-profile' }));
    }
    assert.throws(() => client.draft('apex_profile_start',
      { expected_pid: 123, seconds: 2, label: 'C:/private' }));
    assert.equal(typeof reads.apexProfileStatus, 'function');
    results.push(profileStart, profileStop);
    assert.throws(() => client.draft('project_open', { project: 'SdkDraft', generation: '0' }), TypeError);
    assert.throws(() => client.draft('project_open', { project: 'SdkDraft', generation: 0 }, { execute_write: true }), TypeError);
    assert.throws(() => client.execute('project_open', { project: 'SdkDraft', generation: 0 }, { execute_write: true }), TypeError);
    assert.throws(() => client.draft('project_open', { project: 'SdkDraft', generation: 0 },
      { dispatch_id: 'bad\nrecord' }), TypeError);
    assert.throws(() => client.read('project_history', { seat: 'a'.repeat(1024 * 1024) }), RangeError);
    await assert.rejects(client.execute('project_open', { project: 'SdkDraft', generation: 0 },
      { execute_write: true, dispatch_id: 'sdk_never_dispatched_001' }), /Writes are disabled/);
  } finally { await client.close(); }
  await assert.rejects(client.read('bridge_status', {}), /closing/);
});

test('real server refuses malformed drafts without executing a backend; later record still succeeds', async () => {
  const bridge = await ChildBridge.open(options, CONTRACT_SHA256);
  try {
    // Exercise the server validator through the same transport, deliberately below the strict typed facade.
    const refusal = await bridge.request('project_open', { project: 'SdkDraft', generation: 'wrong' },
      false, 'sdk_server_refusal_001');
    assert.equal(refusal.ok, false);
    assert.equal(refusal.state, 'refused');
    assert.match(refusal.error, /generation/);
    results.push(refusal);
    const unknown = await bridge.request('not_registered', {}, false, 'sdk_unknown_refusal_001');
    assert.equal(unknown.ok, false);
    assert.equal(unknown.state, 'refused');
    results.push(unknown);
    assert.equal((await bridge.request('bridge_status', {}, false, 'sdk_after_refusal_001')).ok, true);
  } finally { await bridge.close(); }
});

test('stale contract and nonabsolute process paths fail before any operation dispatch', async () => {
  await assert.rejects(ChildBridge.open(options, '0'.repeat(64)), /contract changed/);
  await assert.rejects(Sims4Client.connect({ executable: './relative.exe', config }), /absolute/);
});

test.after(async () => {
  await writeFile(resolve(evidence, 'roundtrips.json'), JSON.stringify({
    contract_sha256: CONTRACT_SHA256, protocol: 'sims4/1', isolated_profile: false,
    actual_game_commands: 0, executed_mutations: 0, responses: results,
    read_conveniences: Object.keys(OPERATIONS).filter(name => OPERATIONS[name].scope === 'read').length,
    supplemental_read_unions: unionCases.map(([name]) => name),
  }, null, 2));
});
