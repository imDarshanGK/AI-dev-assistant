import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const indexHtml = fs.readFileSync(path.resolve(__dirname, '..', 'index.html'), 'utf8');

assert.match(
  indexHtml,
  /id="export-txt-btn"[^>]*aria-label="Copy plain text summary"/,
  'Plain text summary export button should exist with an accessible label',
);
assert.match(
  indexHtml,
  /'export-txt-btn':\s*'Copy plain text summary'/,
  'resultActionLabels should register export-txt-btn',
);
assert.match(
  indexHtml,
  /QyverixSecurity\?\.buildPlainTextSummary/,
  'Export handler should delegate to QyverixSecurity.buildPlainTextSummary',
);

console.log('plain-text-summary static checks passed');
