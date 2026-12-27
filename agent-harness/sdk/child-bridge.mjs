import { execFile, spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { stat } from 'node:fs/promises';
import { dirname, isAbsolute } from 'node:path';
import { promisify } from 'node:util';
import { PROTOCOL, operationsFromOpenApi, fingerprint } from './contract-utils.mjs';
import { assertDispatchId, assertJson } from './validation.mjs';

const run = promisify(execFile);
const MAX_REQUEST = 1024 * 1024;
const MAX_RESPONSE = 32 * 1024 * 1024;

/** One owned child. Requests are ordered, bounded and never automatically retried. */
export class ChildBridge {
  static async open(options, expectedContract) {
    const local = value => typeof value === 'string' && isAbsolute(value) && !value.startsWith('\\\\') && !value.startsWith('//');
    if (!options || !local(options.executable) || !local(options.config)) {
      throw new TypeError('Supply absolute local executable and config paths.');
    }
    for (const path of [options.executable, options.config]) {
      if (!(await stat(path)).isFile()) throw new TypeError('The configured executable/config must be files.');
    }
    const timeout = options.timeoutMs ?? 60_000;
    if (!Number.isInteger(timeout) || timeout < 50 || timeout > 600_000) throw new TypeError('timeoutMs must be 50–600000.');
    if (options.allowWrites !== undefined && typeof options.allowWrites !== 'boolean') {
      throw new TypeError('allowWrites must be boolean.');
    }
    // Contract changes require regeneration; no operation is sent under stale types/scopes.
    const { stdout } = await run(options.executable,
      ['--config', options.config, '--json', 'schema', '--openapi'],
      { windowsHide: true, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024, timeout });
    if (fingerprint(operationsFromOpenApi(JSON.parse(stdout))) !== expectedContract) {
      throw new Error('The bridge contract changed. Regenerate this SDK before reconnecting.');
    }
    const bridge = new ChildBridge(options, timeout);
    try {
      // The current JSONL protocol has no unsolicited greeting. This read is our hello exchange.
      bridge.hello = await bridge.request('bridge_status', {}, false);
      if (!bridge.hello.ok) throw new Error(`Bridge hello refused: ${bridge.hello.error ?? bridge.hello.state}`);
      return bridge;
    } catch (error) {
      bridge.fail(error);
      throw error;
    }
  }

  constructor(options, timeout) {
    this.timeout = timeout;
    this.allowWrites = options.allowWrites === true;
    this.tail = Promise.resolve();
    this.buffer = Buffer.alloc(0);
    this.diagnostics = '';
    this.pending = null;
    this.failure = null;
    this.closing = false;
    this.child = spawn(options.executable,
      ['--config', options.config, '--json', 'bridge-stream'],
      { cwd: dirname(options.config), shell: false, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
    this.exited = new Promise(resolve => this.child.once('close', resolve));
    this.child.on('error', error => this.fail(new Error('The local bridge child could not start.', { cause: error })));
    this.child.stdin.on('error', error => this.fail(new Error('The local bridge input closed.', { cause: error })));
    this.child.stderr.on('data', chunk => { this.diagnostics = (this.diagnostics + chunk.toString('utf8')).slice(-8192); });
    this.child.stdout.on('data', chunk => this.receive(chunk));
    this.child.once('close', (code, signal) => {
      if (!this.closing || this.pending) {
        this.fail(new Error(`Bridge child closed (${code ?? signal}). A submitted write may need receipt lookup; do not replay.`));
      }
    });
  }

  receive(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    while (true) {
      const end = this.buffer.indexOf(10);
      if (end < 0) break;
      if (end > MAX_RESPONSE) return this.fail(new Error('Bridge response exceeds 32 MiB.'));
      const raw = this.buffer.subarray(0, end);
      this.buffer = this.buffer.subarray(end + 1);
      let response;
      try {
        response = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(raw));
        assertJson(response, 'response');
        if (!this.pending || response.protocol !== PROTOCOL || typeof response.ok !== 'boolean'
            || typeof response.state !== 'string' || response.dispatch_id !== this.pending.id
            || response.operation !== this.pending.operation) throw new Error('Response does not match the pending sims4/1 request.');
      } catch (error) {
        return this.fail(new Error('Invalid or uncorrelated local bridge response.', { cause: error }));
      }
      const pending = this.pending;
      this.pending = null;
      clearTimeout(pending.timer);
      pending.resolve(response);
    }
    if (this.buffer.length > MAX_RESPONSE) this.fail(new Error('Bridge response exceeds 32 MiB.'));
  }

  request(operation, args, executeWrite, dispatchId) {
    if (this.closing) return Promise.reject(new Error('Bridge client is closing.'));
    if (executeWrite && !this.allowWrites) return Promise.reject(new Error('Writes are disabled for this client.'));
    if (typeof executeWrite !== 'boolean') throw new TypeError('execute_write must be boolean.');
    if (executeWrite && dispatchId === undefined) throw new TypeError('Executed writes require an explicit dispatch_id.');
    const id = dispatchId ?? randomUUID();
    assertDispatchId(id);
    assertJson(args);
    const line = Buffer.from(JSON.stringify({ protocol: PROTOCOL, operation, arguments: args,
      dispatch_id: id, execute_write: executeWrite }) + '\n', 'utf8');
    if (line.length > MAX_REQUEST) throw new RangeError('Bridge request exceeds 1 MiB.');
    const queued = this.tail.then(() => {
      if (this.failure) throw this.failure;
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => this.fail(new Error(
          'Bridge response timed out. Inspect bridge_receipt with the dispatch_id; do not automatically replay.')), this.timeout);
        this.pending = { id, operation, resolve, reject, timer };
        this.child.stdin.write(line, error => { if (error) this.fail(error); });
      });
    });
    this.tail = queued.catch(() => {});
    return queued;
  }

  fail(error) {
    this.failure ??= error;
    if (this.pending) {
      clearTimeout(this.pending.timer);
      this.pending.reject(this.failure);
      this.pending = null;
    }
    this.child.kill();
  }

  async close() {
    if (this.closing) return this.exited;
    this.closing = true;
    await this.tail;
    this.child.stdin.end();
    const timer = setTimeout(() => this.child.kill(), 2000);
    try { await this.exited; } finally { clearTimeout(timer); }
  }
}
