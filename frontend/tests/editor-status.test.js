import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const testDir = path.dirname(fileURLToPath(import.meta.url));

const html = fs.readFileSync(path.join(testDir, '..', 'index.html'), 'utf8');

assert.match(html, /id="cursorPosition"/, 'Editor should render a cursor position status');
assert.match(html, /function updateCursorPosition\(\)/, 'Editor should update cursor position');
assert.match(html, /\['click', 'keyup', 'select'\]\.forEach/, 'Cursor status should track editor interactions');

console.log('Editor status static checks passed');
