import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const indexHtml = fs.readFileSync(path.resolve(__dirname, '..', 'index.html'), 'utf8');

assert.match(
  indexHtml,
  /id="collabRetryBtn"[^>]*>Retry Sync<\/button>/,
  'Collaboration drawer should define the Retry Sync button',
);
assert.match(
  indexHtml,
  /function retrySync\(/,
  'Collaboration script should define retrySync()',
);
assert.match(
  indexHtml,
  /resolveCollabSessionSync/,
  'Collaboration script should consult QyverixSecurity.resolveCollabSessionSync',
);

console.log('collab-retry static checks passed');
