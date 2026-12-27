import { ChildBridge } from './child-bridge.mjs';
import type { BridgeOptions, WireResponse } from './child-bridge.mjs';
import { assertArguments, assertDispatchId } from './validation.mjs';
import { CONTRACT_SHA256, OPERATIONS } from './contracts.ts';
import type { OperationInputs, OperationName, ReadOperation, MutationOperation } from './contracts.ts';

export type { BridgeOptions, WireResponse, OperationInputs, OperationName, ReadOperation, MutationOperation };
export type DraftOptions = { dispatch_id?: string; execute_write?: false };
export type ExecuteOptions = { dispatch_id: string; execute_write: true };

/** Inputs are generated exactly; result objects stay open because the backend does not publish their fields. */
export class Sims4Client {
  private bridge: ChildBridge;

  private constructor(bridge: ChildBridge) { this.bridge = bridge; }

  static async connect(options: BridgeOptions): Promise<Sims4Client> {
    return new Sims4Client(await ChildBridge.open(options, CONTRACT_SHA256));
  }

  get hello(): WireResponse { return this.bridge.hello; }

  read<Name extends ReadOperation>(operation: Name, args: OperationInputs[Name]): Promise<WireResponse> {
    return this.submit(operation, args, 'read', false);
  }

  /** Validate and plan only; the server's mutation backend is never dispatched. */
  draft<Name extends MutationOperation>(operation: Name, args: OperationInputs[Name], options: DraftOptions = {}): Promise<WireResponse> {
    if (options.execute_write !== undefined && options.execute_write !== false) throw new TypeError('draft() cannot execute writes.');
    return this.submit(operation, args, 'mutation', false, options.dispatch_id);
  }

  /** Two opt-ins are required: connect({allowWrites:true}) and execute_write:true with an explicit ID. */
  execute<Name extends MutationOperation>(operation: Name, args: OperationInputs[Name], options: ExecuteOptions): Promise<WireResponse> {
    if (options?.execute_write !== true) throw new TypeError('execute() requires execute_write:true.');
    assertDispatchId(options.dispatch_id);
    return this.submit(operation, args, 'mutation', true, options.dispatch_id);
  }

  private submit(operation: OperationName, args: object, access: 'read' | 'mutation', execute: boolean, id?: string): Promise<WireResponse> {
    const entry = Object.hasOwn(OPERATIONS, operation) ? OPERATIONS[operation] : undefined;
    if (!entry || (entry.scope === 'read') !== (access === 'read')) throw new TypeError('Operation access does not match this SDK method.');
    assertArguments(entry.input, args);
    return this.bridge.request(operation, args, execute, id);
  }

  close(): Promise<unknown> { return this.bridge.close(); }
}
