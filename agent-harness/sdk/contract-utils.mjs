import { createHash } from 'node:crypto';

export const PROTOCOL = 'sims4/1';

function ordered(value) {
  if (Array.isArray(value)) return value.map(ordered);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.keys(value).sort().map(key => [key, ordered(value[key])]));
  }
  return value;
}

/** Only a supplied local OpenAPI document is accepted; no URL or external ref is fetched. */
export function operationsFromOpenApi(document) {
  if (document?.openapi !== '3.1.0' || !document.paths || typeof document.paths !== 'object') {
    throw new Error('Expected the local bridge OpenAPI 3.1.0 document.');
  }
  const names = new Set();
  return Object.entries(document.paths).map(([path, entry]) => {
    const operation = entry.post;
    const name = operation?.operationId;
    const input = operation?.requestBody?.content?.['application/json']?.schema;
    if (!/^[a-z][a-z0-9_]+$/.test(name ?? '') || path !== `/v1/${name}` || names.has(name)
        || !input || input.type !== 'object' || input.additionalProperties !== false
        || !['read', 'project', 'preview', 'live', 'launch', 'save', 'exit'].includes(operation['x-access'])) {
      throw new Error(`Unsupported local operation contract: ${path}`);
    }
    names.add(name);
    // Pin the reachable definitions too. Changing a nested selector must
    // invalidate clients even when the top-level $ref is unchanged.
    return { name, scope: operation['x-access'], description: operation.description ?? '',
      input: expandedSchema(input, document) };
  }).sort((a, b) => a.name.localeCompare(b.name, 'en'));
}

export function fingerprint(operations) {
  return createHash('sha256').update(JSON.stringify(ordered(operations))).digest('hex');
}

function expandedSchema(root, document = root) {
  function expand(value, trail = []) {
    if (Array.isArray(value)) return value.map(item => expand(item, trail));
    if (!value || typeof value !== 'object') return value;
    if (value.$ref) {
      if (!value.$ref.startsWith('#/') || trail.includes(value.$ref)) {
        throw new Error(`Unsupported external or recursive schema ref: ${value.$ref}`);
      }
      let target = value.$ref.startsWith('#/components/schemas/') ? document : root;
      for (const key of value.$ref.slice(2).split('/')) {
        const field = key.replace(/~1/g, '/').replace(/~0/g, '~');
        target = target && Object.hasOwn(target, field) ? target[field] : undefined;
      }
      if (!target) throw new Error(`Missing local schema reference: ${value.$ref}`);
      const { $ref, ...siblings } = value;
      return expand({ ...target, ...siblings }, [...trail, $ref]);
    }
    return Object.fromEntries(Object.entries(value).filter(([key]) => key !== '$defs')
      .map(([key, item]) => [key, expand(item, trail)]));
  }
  return expand(root);
}

export function argumentSchema(operation) {
  const input = expandedSchema(operation.input);
  delete input.properties.dispatch_id;
  delete input.properties.execute_write;
  if (input.required) input.required = input.required.filter(key => !['dispatch_id', 'execute_write'].includes(key));
  return input;
}
