import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const testDir = path.dirname(fileURLToPath(import.meta.url));
const html = fs.readFileSync(path.join(testDir, '..', 'index.html'), 'utf8');
const script = fs.readFileSync(path.join(testDir, '..', 'js', 'command-palette.js'), 'utf8');

assert.match(html, /<dialog[^>]+id="commandPalette"/, 'Palette should use a native accessible dialog');
assert.match(html, /id="commandSearch"/, 'Palette should provide command search');
assert.match(html, /id="commandPaletteOpen"/, 'Palette should have a visible opener');
assert.match(script, /event\.key\.toLowerCase\(\) === 'k'/, 'Palette should support Ctrl/Cmd+K');
assert.match(script, /list\.replaceChildren\(\)/, 'Filtered commands should replace stale results');
assert.match(script, /event\.key !== 'ArrowDown'.*event\.key !== 'ArrowUp'/s, 'Palette should support keyboard navigation');
assert.match(script, /button\.addEventListener\('click', \(\) => \{[\s\S]*command\.run\(\)/, 'Selecting a command should run its action');

console.log('Command palette static checks passed');
