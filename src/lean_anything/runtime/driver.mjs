// Runs the original JavaScript or TypeScript for lean-anything. Node only, no packages.
//
//     node driver.mjs --root ROOT --module FILE --unit UNIT_DIR
//
// It speaks the protocol of driver.py: one JSON request per line on standard input, one answer
// per line on standard output, values tagged as in wire.py. JavaScript has one number type, so
// the unit's declared types (unit.json) say whether a number travels as an int or a float:
//
//   int            a number holding an integer, exact up to 2^53 - 1
//   int (bigint)   a bigint
//   float          a number
//   none           null, or undefined where TypeScript wrote `x?: T` or `T | undefined`
//   dict           a plain object with string keys, or a Map where TypeScript wrote Map<K, V>
//
// TypeScript files run with Node's own type stripping (Node 22.18 or newer).

import { createHash } from 'node:crypto';
import fs from 'node:fs';
import * as nodeModule from 'node:module';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath, pathToFileURL } from 'node:url';

const opts = {};
for (let i = 2; i < process.argv.length; i += 2) opts[process.argv[i].replace(/^--/, '')] = process.argv[i + 1];
const root = path.resolve(opts.root);
const moduleFile = path.resolve(root, opts.module);

// Answers go to the real standard output. Anything the original writes there goes to stderr,
// or into the answer's "stdout" while a call runs.
const protocolWrite = process.stdout.write.bind(process.stdout);
let captured = null;
process.stdout.write = (chunk, encoding, cb) => {
  if (captured !== null) captured.push(typeof chunk === 'string' ? chunk : Buffer.from(chunk).toString());
  else process.stderr.write(chunk);
  const done = typeof encoding === 'function' ? encoding : cb;
  if (typeof done === 'function') done();
  return true;
};
const send = (obj) => protocolWrite(JSON.stringify(obj) + '\n');

// Every file the original loads, for the recording's fingerprint of its sources.
const loaded = new Set([moduleFile]);
if (typeof nodeModule.registerHooks === 'function') {
  nodeModule.registerHooks({
    load(url, context, nextLoad) {
      if (url.startsWith('file:')) loaded.add(fileURLToPath(url));
      return nextLoad(url, context);
    },
  });
}

function fingerprints() {
  const out = {};
  for (const f of [...loaded].sort()) {
    const rel = path.relative(root, f);
    if (rel.startsWith('..') || path.isAbsolute(rel)) continue;
    if (rel.split(path.sep).some((p) => p === 'node_modules' || p === 'lean-anything')) continue;
    try {
      out[rel.split(path.sep).join('/')] = createHash('sha256').update(fs.readFileSync(f)).digest('hex');
    } catch {}
  }
  return out;
}

const types = {};
if (opts.unit) {
  try {
    const unit = JSON.parse(fs.readFileSync(path.join(opts.unit, 'unit.json'), 'utf8'));
    for (const f of unit.functions || []) types[f.python] = { params: f.params.map((p) => p.type), returns: f.returns };
  } catch {}
}

// Values ---------------------------------------------------------------------------------------

class Unencodable extends Error {}
const CANONICAL_NAN = '7ff8000000000000';

function floatToBits(x) {
  if (Number.isNaN(x)) return CANONICAL_NAN;
  const b = Buffer.alloc(8);
  b.writeDoubleBE(x);
  return b.toString('hex');
}

function encode(v, t) {
  if (t && t.t === 'optional') return v === null || v === undefined ? { none: null } : encode(v, t.of);
  if (v === null || v === undefined) return { none: null };
  switch (typeof v) {
    case 'boolean': return { bool: v };
    case 'bigint': return { int: v.toString() };
    case 'number':
      if (t && t.t === 'int' && Number.isSafeInteger(v)) return { int: String(v) };
      return { float: floatToBits(v) };
    case 'string':
      if (!v.isWellFormed()) throw new Unencodable('a string with a lone surrogate, which a Lean String cannot hold');
      return { str: v };
    case 'object': break;
    default: throw new Unencodable(`a ${typeof v}`);
  }
  if (v instanceof Uint8Array) return { bytes: Buffer.from(v.buffer, v.byteOffset, v.byteLength).toString('hex') };
  if (Array.isArray(v)) {
    if (t && t.t === 'tuple') return { tuple: v.map((x, i) => encode(x, t.of[i])) };
    return { list: v.map((x) => encode(x, t && t.of)) };
  }
  if (v instanceof Map) return { dict: [...v].map(([k, x]) => [encode(k, t && t.key), encode(x, t && t.value)]) };
  const proto = Object.getPrototypeOf(v);
  if (proto === Object.prototype || proto === null) {
    return { dict: Object.entries(v).map(([k, x]) => [{ str: k }, encode(x, t && t.value)]) };
  }
  throw new Unencodable(`a value of class ${(v.constructor && v.constructor.name) || 'unknown'}`);
}

function decode(d, t) {
  const [tag, x] = Object.entries(d)[0];
  if (t && t.t === 'optional') return tag === 'none' ? (t.js === 'undefined' ? undefined : null) : decode(d, t.of);
  switch (tag) {
    case 'int': {
      if (t && t.js === 'bigint') return BigInt(x);
      const n = Number(x);
      if (Number.isSafeInteger(n)) return n;
      if (!t) return BigInt(x);
      throw new Unencodable(`the int ${x}, which a JavaScript number does not hold exactly`);
    }
    case 'float': return Buffer.from(x, 'hex').readDoubleBE(0);
    case 'bool': return x;
    case 'str': return x;
    case 'bytes': return Buffer.from(x, 'hex');
    case 'none': return null;
    case 'list': return x.map((e) => decode(e, t && t.of));
    case 'tuple': return x.map((e, i) => decode(e, t && t.of && t.of[i]));
    case 'dict': {
      const pairs = x.map(([k, e]) => [decode(k, t && t.key), decode(e, t && t.value)]);
      if ((t && t.js === 'map') || pairs.some(([k]) => typeof k !== 'string')) return new Map(pairs);
      const o = {};
      for (const [k, e] of pairs) o[k] = e;
      return o;
    }
    default: throw new Error(`not a tagged value: ${JSON.stringify(d)}`);
  }
}

// The original ---------------------------------------------------------------------------------

let mod;

function lookup(name) {
  let v = mod;
  for (const part of name.split('.')) {
    v = v == null ? undefined : (v[part] !== undefined ? v[part] : v.default && v.default[part]);
  }
  // `export default function escape(...)` is found by its own name too.
  if (typeof v !== 'function' && mod && typeof mod.default === 'function' && mod.default.name === name) v = mod.default;
  if (typeof v !== 'function') throw new Error(`${opts.module} exports no function ${name}`);
  return v;
}

function exceptionType(e) {
  if (e instanceof Error) return (e.constructor && e.constructor.name) || e.name || 'Error';
  if (e === null) return 'null';
  if (typeof e === 'object') return (e.constructor && e.constructor.name) || 'Object';
  return typeof e;
}

function params(src) {
  const arrow = src.match(/^(?:async\s+)?([A-Za-z_$][\w$]*)\s*=>/);
  if (arrow) return [arrow[1]];
  const open = src.indexOf('(');
  if (open < 0) return [];
  let depth = 0, quote = null, cur = '', out = [];
  for (let i = open + 1; i < src.length; i++) {
    const ch = src[i];
    if (quote) { cur += ch; if (ch === quote && src[i - 1] !== '\\') quote = null; continue; }
    if (ch === '"' || ch === "'" || ch === '`') { quote = ch; cur += ch; continue; }
    if ('([{'.includes(ch)) depth++;
    if (')]}'.includes(ch)) { if (depth === 0) break; depth--; }
    if (ch === ',' && depth === 0) { out.push(cur); cur = ''; continue; }
    cur += ch;
  }
  out.push(cur);
  return out.map((p) => p.replace(/\/\*[\s\S]*?\*\//g, '').trim()).filter(Boolean);
}

function signature(name) {
  const fn = lookup(name);
  const src = Function.prototype.toString.call(fn);
  return {
    params: params(src).map((p, i) => {
      if (p.startsWith('...')) return { name: p.slice(3).split('=')[0].trim(), kind: 'VAR_POSITIONAL', type: { t: 'missing' } };
      if (p.startsWith('{') || p.startsWith('[')) {
        return { name: `arg${i}`, kind: 'POSITIONAL_OR_KEYWORD', type: { t: 'unsupported', why: 'a destructured parameter' } };
      }
      return { name: p.split('=')[0].trim(), kind: 'POSITIONAL_OR_KEYWORD', type: { t: 'missing' } };
    }),
    returns: { t: 'missing' },
    raises: /\bthrow\b/.test(src),
    file: moduleFile,
  };
}

async function call(req) {
  const fn = lookup(req.fn);
  const spec = types[req.fn] || { params: [] };
  let args, before;
  try {
    args = req.args.map((a, i) => decode(a, spec.params[i]));
    before = JSON.stringify(args.map((a, i) => encode(a, spec.params[i])));
  } catch (e) {
    if (e instanceof Unencodable) return { unencodable: e.message };
    throw e;
  }
  let answer;
  captured = [];
  try {
    let result = fn(...args);
    if (result && typeof result.then === 'function') result = await result;
    answer = { ok: encode(result, spec.returns) };
  } catch (e) {
    if (e instanceof Unencodable) answer = { unencodable: e.message };
    else answer = { raise: { type: exceptionType(e), message: e instanceof Error ? e.message : String(e) } };
  } finally {
    const out = captured.join('');
    captured = null;
    if (out) answer = { ...answer, stdout: out };
  }
  let after;
  try { after = JSON.stringify(args.map((a, i) => encode(a, spec.params[i]))); } catch { after = null; }
  if (after !== before) answer.mutated = true;
  return answer;
}

async function handle(req) {
  if (req.op === 'hello') return { runtime: `Node ${process.versions.node}`, module: opts.module, files: fingerprints() };
  if (req.op === 'signature') return signature(req.fn);
  if (req.op === 'call') return call(req);
  return { protocol_error: `unknown op ${JSON.stringify(req.op)}` };
}

try {
  captured = [];
  mod = await import(pathToFileURL(moduleFile).href);
} catch (e) {
  send({ import_error: `${exceptionType(e)}: ${e && e.message}` });
  process.exit(3);
} finally {
  captured = null;
}
send({ ready: true });

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of rl) {
  if (!line.trim()) continue;
  let answer;
  try {
    answer = await handle(JSON.parse(line));
  } catch (e) {
    answer = { protocol_error: `${exceptionType(e)}: ${e && e.message}` };
  }
  send(answer);
}
