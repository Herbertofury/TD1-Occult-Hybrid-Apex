export interface BridgeOptions {
  executable: string;
  config: string;
  /** Explicit client-level write opt-in; false by default. */
  allowWrites?: boolean;
  timeoutMs?: number;
}
export interface WireResponse {
  protocol: 'sims4/1';
  operation?: string;
  dispatch_id?: string;
  ok: boolean;
  state: string;
  result?: Record<string, unknown>;
  error?: string;
  replayed?: boolean;
}
export class ChildBridge {
  static open(options: BridgeOptions, expectedContract: string): Promise<ChildBridge>;
  readonly hello: WireResponse;
  request(operation: string, args: object, executeWrite: boolean, dispatchId?: string): Promise<WireResponse>;
  close(): Promise<unknown>;
}
