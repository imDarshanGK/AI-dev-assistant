import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const indexHtml = fs.readFileSync(path.resolve(__dirname, '..', 'index.html'), 'utf8');

const source = indexHtml.match(/function getDefaultApiBase\(location\) \{[\s\S]*?\n      \}/);
assert.ok(source, 'index.html should define getDefaultApiBase(location)');
const resolverSource = indexHtml.match(/function resolveApiBase\(configuredBase, location\) \{[\s\S]*?\n      \}/);
assert.ok(resolverSource, 'index.html should define resolveApiBase(configuredBase, location)');

const LOCAL = indexHtml.match(/const LOCAL_API_BASE = '([^']+)'/)[1];
const REMOTE = indexHtml.match(/const REMOTE_API_BASE = '([^']+)'/)[1];
const resolveApiBase = new Function(
  'LOCAL_API_BASE',
  'REMOTE_API_BASE',
  `${source[0]}; ${resolverSource[0]}; return resolveApiBase;`,
)(LOCAL, REMOTE);

const at = (url) => {
  const parsed = new URL(url);
  return {
    protocol: parsed.protocol,
    pathname: parsed.pathname,
    hostname: parsed.hostname,
    origin: parsed.origin,
  };
};

// Served by the backend, which mounts the frontend at /app: use that backend.
assert.strictEqual(resolveApiBase('', at('https://qyverixai.onrender.com/app/')), 'https://qyverixai.onrender.com');
assert.strictEqual(resolveApiBase('', at('https://qyverixai.onrender.com/app')), 'https://qyverixai.onrender.com');
assert.strictEqual(resolveApiBase('', at('https://code.example.org/app/index.html')), 'https://code.example.org');
assert.strictEqual(resolveApiBase('', at('http://localhost:8000/app/')), 'http://localhost:8000');
assert.strictEqual(resolveApiBase('', at('http://127.0.0.1:9000/app/')), 'http://127.0.0.1:9000');

// Opened from disk during local development: use the local backend.
assert.strictEqual(resolveApiBase('', at('file:///Users/dev/frontend/index.html')), LOCAL);
assert.strictEqual(
  resolveApiBase(REMOTE, at('file:///Users/dev/frontend/index.html')),
  LOCAL,
);

// Served by a separate dev server: the backend is expected on its usual port.
assert.strictEqual(resolveApiBase('', at('http://localhost:5500/index.html')), LOCAL);
assert.strictEqual(resolveApiBase('', at('http://localhost:5500/application/')), LOCAL);
assert.strictEqual(resolveApiBase('', at('http://localhost:5500/frontend/app.html')), LOCAL);
assert.strictEqual(
  resolveApiBase(REMOTE, at('http://localhost:5500/index.html')),
  LOCAL,
);

assert.match(
  indexHtml,
  /return resolveApiBase\(configuredBase, window\.location\);/,
  'getApiBase should resolve the stored API URL against the current page',
);

console.log('api-base tests passed');
