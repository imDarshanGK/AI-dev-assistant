import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const indexHtml = fs.readFileSync(path.resolve(__dirname, '..', 'index.html'), 'utf8');

// Tablet stacking must reset #workspace > .panel before 600px so 601-900px never breaks grid columns.
assert.match(
  indexHtml,
  /@media\s*\(max-width:\s*900px\)\s*\{[\s\S]*?#workspace\s*>\s*\.panel\s*\{\s*grid-column:\s*1\s*!important/,
  'Tablet breakpoint (max-width: 900px) should reset workspace panel grid-column',
);
assert.match(
  indexHtml,
  /@media\s*\(max-width:\s*1024px\)/,
  'Stylesheet should include narrow desktop / tablet landscape breakpoint (1024px)',
);
assert.match(
  indexHtml,
  /@media\s*\(max-height:\s*540px\)\s*and\s*\(orientation:\s*landscape\)/,
  'Stylesheet should include landscape mobile viewport adjustments',
);
assert.match(
  indexHtml,
  /\.editor-mode-controls\s*\{[^}]*flex-wrap:\s*wrap/,
  'Editor mode controls should allow wrapping on narrow viewports',
);

console.log('responsive-breakpoints static checks passed');
