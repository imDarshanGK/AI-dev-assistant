import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const indexHtml = fs.readFileSync(path.resolve(__dirname, '..', 'index.html'), 'utf8');

assert.match(
  indexHtml,
  /id="shareInspectorBtn"[^>]*aria-controls="shareSummaryPanel"/,
  'Share summary toggle button should control #shareSummaryPanel',
);
assert.match(
  indexHtml,
  /<label for="shareTokenInput"[^>]*>Share token or URL<\/label>/,
  'Share token input should have an associated label element',
);
assert.match(
  indexHtml,
  /id="openSharedReportBtn"/,
  'Share summary panel should provide an Open Full Report action',
);
assert.match(
  indexHtml,
  /buildShareSummaryHtml\(/,
  'Share summary rendering should invoke buildShareSummaryHtml',
);

console.log('share-panel static checks passed');
