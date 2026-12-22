import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const indexHtml = fs.readFileSync(path.resolve(__dirname, '..', 'index.html'), 'utf8');

assert.match(
  indexHtml,
  /function readStorageList\(/,
  'Frontend script should define safe storage list reader',
);
assert.match(
  indexHtml,
  /function writeStorageList\(/,
  'Frontend script should define safe storage list writer',
);
assert.match(
  indexHtml,
  /readApiErrorPayload/,
  'Frontend script should delegate response error extraction to QyverixSecurity.readApiErrorPayload',
);
assert.match(
  indexHtml,
  /classifyApiError/,
  'Frontend script should normalize thrown errors with QyverixSecurity.classifyApiError',
);
assert.match(
  indexHtml,
  /parseJsonSafely/,
  'Frontend script should parse stored server result JSON safely without crashing',
);

console.log('api-error-handling static checks passed');
