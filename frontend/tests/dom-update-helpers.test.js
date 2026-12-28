import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';
import { describe, it } from 'node:test';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const script = readFileSync(
  path.resolve(__dirname, '..', 'script.js'),
  'utf8'
);

const helperMatch = script.match(
  /function renderList\(container, items, emptyMessage, renderItem\) \{[\s\S]*?\n\}/
);

describe('renderList', () => {
  it('renders the empty message when there are no items', () => {
    assert.ok(helperMatch, 'renderList helper should exist');

    const renderList = vm.runInNewContext(
      `${helperMatch[0]}; renderList`
    );

    const container = { innerHTML: '' };

    renderList(container, [], '<p>Nothing here</p>', () => '');

    assert.equal(container.innerHTML, '<p>Nothing here</p>');
  });

  it('renders all supplied items using the render callback', () => {
    assert.ok(helperMatch, 'renderList helper should exist');

    const renderList = vm.runInNewContext(
      `${helperMatch[0]}; renderList`
    );

    const container = { innerHTML: '' };

    renderList(
      container,
      ['History A', 'History B'],
      '<p>Empty</p>',
      (item) => `<div>${item}</div>`
    );

    assert.equal(
      container.innerHTML,
      '<div>History A</div><div>History B</div>'
    );
  });
});