import type { Sims4Client, WireResponse, ReadOperation, OperationInputs } from './client.ts';

/** API-Anything's generated reads use this explicit per-call owned client. */
export interface CallOptions {
  client?: Sims4Client;
  allowWrites?: false;
  view?: undefined;
}
export type CallResult = WireResponse;

export async function call(site: string, operation: string, args: Record<string, unknown>, options: CallOptions): Promise<CallResult> {
  if (site !== 'sims4-local' || options?.allowWrites !== false || !options.client) {
    throw new TypeError('Supply {client} from Sims4Client.connect(); generated reads cannot enable writes.');
  }
  // Runtime access and schema checks in read() remain authoritative for generated string IDs.
  return options.client.read(operation as ReadOperation, args as OperationInputs[ReadOperation]);
}
