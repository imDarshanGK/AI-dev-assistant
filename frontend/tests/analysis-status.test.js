import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const indexHtml = fs.readFileSync(path.resolve(__dirname, '..', 'index.html'), 'utf8');

assert.match(
  indexHtml,
  /id="analysisStatusBanner"[^>]*role="status"[^>]*aria-live="polite"/,
  'Results panel should render the accessible analysisStatusBanner status region',
);
assert.match(
  indexHtml,
  /@media\s*\(max-width:\s*640px\)[^}]*\.analysis-status-banner/,
  'CSS should keep analysisStatusBanner responsive on mobile screens',
);
assert.match(
  indexHtml,
  /function setAnalysisStatus\(/,
  'Frontend script should define setAnalysisStatus()',
);
assert.match(
  indexHtml,
  /buildAnalysisStatusState/,
  'Frontend script should delegate status formatting to QyverixSecurity.buildAnalysisStatusState',
);
assert.match(
  indexHtml,
  /const ANALYZE_SLOW_HINT_MS\s*=/,
  'Frontend script should define ANALYZE_SLOW_HINT_MS for delayed provider responses',
);
assert.match(
  indexHtml,
  /status_running_meta_slow/,
  'Frontend translations should define status_running_meta_slow copy',
);
assert.match(
  indexHtml,
  /clearTimeout\(slowHintTimer\)/,
  'Frontend script should clear slowHintTimer in finally to prevent stale UI updates',
);

console.log('analysis-status static checks passed');
