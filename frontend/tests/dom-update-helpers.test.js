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

function extractFunction(name) {
  const match = script.match(
    new RegExp(`function ${name}\\(\\) \\{[\\s\\S]*?\\n\\}`)
  );

  assert.ok(match, `${name} function should exist`);

  return match[0];
}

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

describe('renderHistory', () => {
  it('passes the latest 10 history entries and the correct empty message', () => {
    const history = Array.from({ length: 12 }, (_, i) => ({
      preview: `History ${i + 1}`,
      mode: 'explain',
      time: '10:00 AM'
    }));

    let receivedArgs;

    const context = {
      history,
      historyContainer: { innerHTML: '' },
      renderList: (...args) => {
        receivedArgs = args;
      }
    };

    const renderHistory = vm.runInNewContext(
      `(${extractFunction('renderHistory')})`,
      context
    );

    renderHistory();

    assert.equal(receivedArgs[0], context.historyContainer);
    assert.deepEqual(Array.from(receivedArgs[1]), history.slice(0, 10));
    assert.equal(
      receivedArgs[2],
      '<p class="history-empty">No history yet. Run your first analysis above.</p>'
    );
  });
});

describe('renderFavorites', () => {
  it('passes all favorites and the correct empty message', () => {
    const favorites = [
      { code: 'Favorite A', mode: 'explain', time: '10:00 AM' },
      { code: 'Favorite B', mode: 'debug', time: '11:00 AM' }
    ];

    let receivedArgs;

    const context = {
      favorites,
      favContainer: { innerHTML: '' },
      renderList: (...args) => {
        receivedArgs = args;
      }
    };

    const renderFavorites = vm.runInNewContext(
      `(${extractFunction('renderFavorites')})`,
      context
    );

    renderFavorites();

    assert.equal(receivedArgs[0], context.favContainer);
    assert.deepEqual(Array.from(receivedArgs[1]), favorites);
    assert.equal(
      receivedArgs[2],
      '<p class="history-empty">No favorites saved yet.</p>'
    );
  });
});
