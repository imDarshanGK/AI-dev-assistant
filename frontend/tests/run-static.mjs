import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const testDir = path.dirname(fileURLToPath(import.meta.url));

const tests = [
  'sample-comments.test.js',
  'shortcut-ui.test.js',
  'empty-states.test.js',
  'api-base.test.js',
  'analytics-language.test.js',
  'plain-text-summary.test.js',
  'share-panel.test.js',
  'collab-retry.test.js',
  'api-error-handling.test.js',
  'analysis-status.test.js',
  'responsive-breakpoints.test.js',
  'dom-update-helpers.test.js',
  'editor-status.test.js',
  'command-palette.test.js'
];

for (const test of tests) {
  console.log(`\nRunning: ${test}`);

  const result = spawnSync(process.execPath, [path.join(testDir, test)], {
    stdio: 'inherit'
  });

  if (result.error || result.status !== 0) {
    console.error(result.error || `Failed: ${test}`);
    process.exit(1);
  }
}

console.log('\nALL STATIC TESTS PASSED');
