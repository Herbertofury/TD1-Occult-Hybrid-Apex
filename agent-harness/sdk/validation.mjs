/** Strict JSON-schema subset used by the bridge's exported Pydantic inputs. */
export function assertJson(value, path = 'arguments', seen = new Set()) {
  if (value === null || ['string', 'boolean'].includes(typeof value)) return;
  if (typeof value === 'number' && Number.isFinite(value)) return;
  if (typeof value !== 'object' || seen.has(value)) throw new TypeError(`${path} must be finite, acyclic JSON.`);
  if (!Array.isArray(value) && Object.getPrototypeOf(value) !== Object.prototype
      && Object.getPrototypeOf(value) !== null) throw new TypeError(`${path} must be a plain JSON object.`);
  seen.add(value);
  for (const [key, item] of Object.entries(value)) assertJson(item, `${path}.${key}`, seen);
  seen.delete(value);
}

export function assertSchema(schema, value, path = 'arguments') {
  if (schema.anyOf || schema.oneOf) {
    const variants = schema.anyOf ?? schema.oneOf;
    const matches = variants.filter(variant => {
      try { assertSchema(variant, value, path); return true; } catch { return false; }
    }).length;
    if (!matches || (schema.oneOf && matches !== 1)) throw new TypeError(`${path} does not match the declared union.`);
    return;
  }
  if (schema.allOf) for (const variant of schema.allOf) assertSchema(variant, value, path);
  if ('const' in schema && value !== schema.const) throw new TypeError(`${path} has an invalid literal.`);
  if (schema.enum && !schema.enum.some(item => item === value)) throw new TypeError(`${path} has an invalid choice.`);
  const type = schema.type;
  if (Array.isArray(type)) {
    return assertSchema({ anyOf: type.map(item => ({ ...schema, type: item })) }, value, path);
  }
  if (type === 'null' && value !== null) throw new TypeError(`${path} must be null.`);
  if (type === 'string') {
    if (typeof value !== 'string') throw new TypeError(`${path} must be a string.`);
    const length = [...value].length;
    if ((schema.minLength !== undefined && length < schema.minLength)
        || (schema.maxLength !== undefined && length > schema.maxLength)
        || (schema.pattern && !new RegExp(schema.pattern, 'u').test(value))) {
      throw new TypeError(`${path} violates its string constraint.`);
    }
  }
  if (type === 'boolean' && typeof value !== 'boolean') throw new TypeError(`${path} must be boolean.`);
  if (type === 'number' || type === 'integer') {
    if (typeof value !== 'number' || !Number.isFinite(value)
        || (type === 'integer' && !Number.isSafeInteger(value))) {
      throw new TypeError(`${path} must be a finite ${type}; integers must be safely representable.`);
    }
    if ((schema.minimum !== undefined && value < schema.minimum)
        || (schema.maximum !== undefined && value > schema.maximum)) throw new TypeError(`${path} is out of range.`);
  }
  if (type === 'array') {
    if (!Array.isArray(value)) throw new TypeError(`${path} must be an array.`);
    if ((schema.minItems !== undefined && value.length < schema.minItems)
        || (schema.maxItems !== undefined && value.length > schema.maxItems)) throw new TypeError(`${path} has invalid length.`);
    for (let i = 0; i < value.length; i++) assertSchema(schema.items ?? {}, value[i], `${path}[${i}]`);
  }
  if (type === 'object') {
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new TypeError(`${path} must be an object.`);
    for (const key of schema.required ?? []) {
      if (!Object.hasOwn(value, key)) throw new TypeError(`${path}.${key} is required.`);
    }
    for (const [key, item] of Object.entries(value)) {
      const property = schema.properties && Object.hasOwn(schema.properties, key) ? schema.properties[key] : undefined;
      if (property) assertSchema(property, item, `${path}.${key}`);
      else if (schema.additionalProperties === false) throw new TypeError(`${path}.${key} is not declared.`);
      else if (typeof schema.additionalProperties === 'object') assertSchema(schema.additionalProperties, item, `${path}.${key}`);
      if (schema.propertyNames) assertSchema(schema.propertyNames, key, `${path} key`);
    }
  }
}

export function assertArguments(schema, value) {
  assertJson(value);
  assertSchema(schema, value);
}

export function assertDispatchId(value) {
  if (typeof value !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]{7,95}$/.test(value)) {
    throw new TypeError('Supply a unique 8–96 character dispatch_id; retain it for receipt lookup.');
  }
}
