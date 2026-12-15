import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  ALL_PAYLOADS,
  ENCODED_PAYLOADS,
  STORED_HISTORY_ATTACK,
  TEMPLATE_INJECTION_PAYLOADS,
  XSS_PAYLOADS,
  assertEscapedPayload,
  assertPlainTextHtml,
  loadSecurityUtils,
} from './helpers.mjs';

const SEC = loadSecurityUtils();

describe('escHtml', () => {
  for (const payload of XSS_PAYLOADS) {
    it(`escapes script/img/svg payload: ${payload.slice(0, 40)}`, () => {
      const out = SEC.escHtml(payload);
      assertPlainTextHtml(out, 'escHtml output');
      assert.ok(!out.includes('<script'), 'script tag must not survive');
      if (payload.includes('<')) {
        assert.ok(out.includes('&lt;'), 'angle brackets must be escaped');
      }
    });
  }

  for (const payload of TEMPLATE_INJECTION_PAYLOADS) {
    it(`leaves template text escaped-safe: ${payload.slice(0, 40)}`, () => {
      const out = SEC.escHtml(payload);
      assertPlainTextHtml(out, 'escHtml template');
    });
  }

  for (const payload of ENCODED_PAYLOADS) {
    it(`handles encoded payload without decoding to HTML: ${payload.slice(0, 30)}`, () => {
      const out = SEC.escHtml(payload);
      assertPlainTextHtml(out, 'escHtml encoded');
    });
  }
});

describe('sanitizeClientCode', () => {
  it('strips null bytes and ANSI sequences', () => {
    const dirty = "a\x00b\x1b[31mc\x1b[0m";
    const clean = SEC.sanitizeClientCode(dirty);
    assert.equal(clean.includes('\x00'), false);
    assert.equal(clean.includes('\x1b'), false);
    assert.equal(clean, 'abc');
  });

  for (const payload of XSS_PAYLOADS) {
    it(`preserves code text for analysis: ${payload.slice(0, 30)}`, () => {
      const clean = SEC.sanitizeClientCode(payload);
      assert.ok(clean.includes('alert') || clean.includes('script') || clean.includes('svg'));
    });
  }
});

describe('safePriorityClass / safeSeverityClass / safeCssToken', () => {
  it('allowlists priority values', () => {
    assert.equal(SEC.safePriorityClass('high'), 'high');
    assert.equal(SEC.safePriorityClass('HIGH'), 'high');
    assert.equal(SEC.safePriorityClass('${alert(1)}'), 'medium');
    assert.equal(SEC.safePriorityClass('high" onmouseover="alert(1)'), 'medium');
  });

  it('allowlists severity values', () => {
    assert.equal(SEC.safeSeverityClass('error'), 'error');
    assert.equal(SEC.safeSeverityClass('<script>'), 'info');
  });

  it('allowlists CSS tokens', () => {
    assert.equal(SEC.safeCssToken('Moderate', 'simple'), 'Moderate');
    assert.equal(SEC.safeCssToken('<img onerror=alert(1)>', 'safe'), 'safe');
  });
});

describe('safeHistoryId', () => {
  it('accepts valid positive numeric IDs', () => {
    assert.equal(SEC.safeHistoryId(42), 42);
    assert.equal(SEC.safeHistoryId('42'), 42);
    assert.equal(SEC.safeHistoryId(2.5), 2.5);
  });

  it('rejects invalid or non-positive IDs', () => {
    assert.equal(SEC.safeHistoryId(0), null);
    assert.equal(SEC.safeHistoryId(-5), null);
    assert.equal(SEC.safeHistoryId('abc'), null);
    assert.equal(SEC.safeHistoryId(Infinity), null);
    assert.equal(SEC.safeHistoryId(NaN), null);
  });
});

describe('createStoredEntry', () => {
  it('creates an entry with sanitized code and normalized preview', () => {
    const entry = SEC.createStoredEntry({
      code: 'a\x00b\x1b[31mc',
      result: null,
      lang: 'JavaScript',
      ts: '12:00',
      preview: 'line one\nline two',
    });

    assert.equal(entry.code, 'abc');
    assert.equal(entry.result, null);
    assert.equal(entry.lang, 'JavaScript');
    assert.equal(entry.ts, '12:00');
    assert.equal(entry.preview, 'line one line two');
    assert.equal(typeof entry.id, 'number');
  });

  it('enforces stored entry field length limits', () => {
    const entry = SEC.createStoredEntry({
      code: 'print("hello")',
      lang: 'L'.repeat(100),
      ts: 'T'.repeat(100),
      preview: 'P'.repeat(150),
    });

    assert.equal(entry.lang.length, 64);
    assert.equal(entry.ts.length, 64);
    assert.equal(entry.preview.length, 120);
  });
});

describe('stored history normalization', () => {
  it('rejects string id injection payload', () => {
    const normalized = SEC.normalizeStoredEntry(STORED_HISTORY_ATTACK);
    assert.equal(normalized, null);
  });

  it('saves stored entries as JSON using the supplied storage key', () => {
    const storage = {
      data: {},
      setItem(key, value) {
        this.data[key] = value;
      },
    };

    const entries = [{ id: 42, code: 'print("hello")' }];

    SEC.saveStoredHistory('qyx_history', entries, storage);

    assert.equal(
      storage.data.qyx_history,
      JSON.stringify(entries)
    );
    assert.deepEqual(JSON.parse(storage.data.qyx_history), entries);
  });

  it('propagates storage write errors', () => {
    const storage = {
      setItem() {
        throw new Error('Storage unavailable');
      },
    };

    assert.throws(
      () => SEC.saveStoredHistory('qyx_history', [], storage),
      /Storage unavailable/
    );
  });

  it('removes unexpected properties from stored entries', () => {
    const normalized = SEC.normalizeStoredEntry({
      id: 42,
      code: 'print("hello")',
      lang: 'Python',
      ts: '12:00',
      preview: 'print hello',
      unexpected: '<script>alert(1)</script>',
    });

    assert.ok(normalized);
    assert.equal('unexpected' in normalized, false);
  });

  it('enforces stored history field length limits', () => {
    const normalized = SEC.normalizeStoredEntry({
      id: 42,
      lang: 'L'.repeat(100),
      ts: 'T'.repeat(100),
      preview: 'P'.repeat(150),
    });

    assert.equal(normalized.lang.length, 64);
    assert.equal(normalized.ts.length, 64);
    assert.equal(normalized.preview.length, 120);
  });

  it('accepts valid numeric id entry', () => {
    const normalized = SEC.normalizeStoredEntry({
      id: Date.now(),
      code: 'def ok(): pass',
      preview: 'def ok',
      lang: 'Python',
      ts: '12:00',
    });
    assert.ok(normalized);
    assert.equal(typeof normalized.id, 'number');
  });

  it('loadStoredHistory drops poisoned entries from mock storage', () => {
    const storage = {
      data: {},
      getItem(key) {
        return this.data[key] ?? null;
      },
      setItem(key, value) {
        this.data[key] = value;
      },
    };
    storage.setItem(
      'qyx_history',
      JSON.stringify([STORED_HISTORY_ATTACK, { id: 42, code: 'x=1', preview: 'x=1', lang: 'Py', ts: 't' }]),
    );
    const list = SEC.loadStoredHistory('qyx_history', storage);
    assert.equal(list.length, 1);
    assert.equal(list[0].id, 42);
  });
});

describe('renderMarkdown', () => {
  for (const payload of XSS_PAYLOADS) {
    it(`does not emit executable HTML for: ${payload.slice(0, 35)}`, () => {
      const html = SEC.renderMarkdown(`**${payload}**`);
      assertPlainTextHtml(html, 'renderMarkdown');
    });
  }
});

describe('buildStoredListItemHtml', () => {
  it('renders stored attack preview as plain text only', () => {
    const entry = {
      id: 1001,
      lang: STORED_HISTORY_ATTACK.lang,
      ts: STORED_HISTORY_ATTACK.ts,
      preview: STORED_HISTORY_ATTACK.preview,
    };
    const html = SEC.buildStoredListItemHtml(entry);
    assertPlainTextHtml(html, 'history item');
    assert.ok(!html.includes('onclick='), 'no inline handlers');
    assert.ok(!html.includes("');alert"), 'no JS breakout in attributes');
    assertEscapedPayload(html, STORED_HISTORY_ATTACK.preview);
  });

  it('escapes malicious language and timestamp values', () => {
    const html = SEC.buildStoredListItemHtml({
      id: 42,
      lang: '<img src=x onerror=alert(1)>',
      ts: '" onmouseover="alert(1)',
      preview: 'safe preview',
    });
    assert.ok(!html.includes('<img'));
    assert.ok(html.includes('&lt;img'));
    assert.ok(html.includes('&quot; onmouseover=&quot;'));
  });

  for (const payload of ALL_PAYLOADS) {
    it(`history HTML safe for payload in preview: ${payload.slice(0, 28)}`, () => {
      const html = SEC.buildStoredListItemHtml({
        id: 1,
        lang: 'Test',
        ts: 'now',
        preview: payload,
      });
      assertPlainTextHtml(html, 'history preview');
    });
  }
});

describe('bindStoredListNavigation', () => {
  function createListElement() {
    const listeners = {};
    const item = {
      dataset: { entryId: '42' },
    };

    return {
      item,
      addEventListener(type, handler) {
        listeners[type] = handler;
      },
      contains(target) {
        return target === item;
      },
      dispatch(type, event) {
        listeners[type]?.(event);
      },
    };
  }

  it('loads an entry when clicked', () => {
    const list = createListElement();
    const loadedIds = [];

    SEC.bindStoredListNavigation(list, (id) => loadedIds.push(id));

    list.dispatch('click', {
      target: { closest: () => list.item },
    });

    assert.deepEqual(loadedIds, [42]);
  });

  it('ignores invalid history IDs', () => {
    const list = createListElement();
    const loadedIds = [];
    list.item.dataset.entryId = '<script>';

    SEC.bindStoredListNavigation(list, (id) => loadedIds.push(id));

    list.dispatch('click', {
      target: { closest: () => list.item },
    });

    assert.deepEqual(loadedIds, []);
  });

  it('loads entries with Enter and Space keys', () => {
    const list = createListElement();
    const loadedIds = [];
    let prevented = false;

    SEC.bindStoredListNavigation(list, (id) => loadedIds.push(id));

    list.dispatch('keydown', {
      key: 'Enter',
      target: { closest: () => list.item },
      preventDefault() {},
    });

    list.dispatch('keydown', {
      key: ' ',
      target: { closest: () => list.item },
      preventDefault() {
        prevented = true;
      },
    });

    assert.deepEqual(loadedIds, [42, 42]);
    assert.equal(prevented, true);
  });
});

describe('keyboard shortcuts', () => {
  function createKeyboardTarget() {
    const listeners = new Map();
    return {
      addEventListener(type, listener) {
        listeners.set(type, listener);
      },
      removeEventListener(type, listener) {
        if (listeners.get(type) === listener) listeners.delete(type);
      },
      dispatch(event) {
        listeners.get('keydown')?.(event);
      },
      hasKeydownListener() {
        return listeners.has('keydown');
      },
    };
  }

  function keyboardEvent(overrides = {}) {
    return {
      key: '',
      ctrlKey: false,
      metaKey: false,
      altKey: false,
      shiftKey: false,
      defaultPrevented: false,
      repeat: false,
      isComposing: false,
      target: { tagName: 'DIV' },
      preventDefault() {
        this.defaultPrevented = true;
      },
      stopPropagation() {},
      ...overrides,
    };
  }

  it('matches Ctrl/Cmd shortcuts without matching extra modifiers', () => {
    assert.equal(
      SEC.matchesKeyboardShortcut(keyboardEvent({ key: 'Enter', ctrlKey: true }), {
        key: 'Enter',
        mod: true,
      }),
      true,
    );
    assert.equal(
      SEC.matchesKeyboardShortcut(keyboardEvent({ key: 'Enter', metaKey: true }), {
        key: 'enter',
        mod: true,
      }),
      true,
    );
    assert.equal(
      SEC.matchesKeyboardShortcut(keyboardEvent({ key: 'Enter', ctrlKey: true, shiftKey: true }), {
        key: 'Enter',
        mod: true,
      }),
      false,
    );
  });

  it('ignores plain shortcuts in editable controls', () => {
    const target = createKeyboardTarget();
    let calls = 0;
    SEC.bindKeyboardShortcuts(target, [{ key: '/', handler: () => calls++ }]);

    target.dispatch(keyboardEvent({ key: '/', target: { tagName: 'TEXTAREA' } }));
    target.dispatch(keyboardEvent({ key: '/', target: { tagName: 'DIV' } }));

    assert.equal(calls, 1);
  });

  it('supports editable-field shortcuts and listener cleanup', () => {
    const target = createKeyboardTarget();
    let calls = 0;
    const unbind = SEC.bindKeyboardShortcuts(target, [
      {
        key: 'Enter',
        mod: true,
        allowInEditable: true,
        handler: () => calls++,
      },
    ]);
    const event = keyboardEvent({
      key: 'Enter',
      ctrlKey: true,
      target: { tagName: 'TEXTAREA' },
    });

    target.dispatch(event);
    assert.equal(calls, 1);
    assert.equal(event.defaultPrevented, true);

    unbind();
    assert.equal(target.hasKeydownListener(), false);
    target.dispatch(keyboardEvent({ key: 'Enter', ctrlKey: true }));
    assert.equal(calls, 1);
  });

  it('ignores repeated, composing, and previously handled events', () => {
    const target = createKeyboardTarget();
    let calls = 0;
    SEC.bindKeyboardShortcuts(target, [{ key: '/', handler: () => calls++ }]);

    target.dispatch(keyboardEvent({ key: '/', repeat: true }));
    target.dispatch(keyboardEvent({ key: '/', isComposing: true }));
    target.dispatch(keyboardEvent({ key: '/', defaultPrevented: true }));

    assert.equal(calls, 0);
  });
});

describe('buildIssueCardHtml / buildSuggestCardHtml', () => {
  it('escapes issue fields and safe severity class', () => {
    const html = SEC.buildIssueCardHtml({
      severity: 'error" onmouseover="alert(1)',
      type: '<script>alert(1)</script>',
      description: '<img src=x onerror=alert(1)>',
    });
    assertPlainTextHtml(html, 'issue card');
    assert.ok(html.includes('issue-card info') || html.includes('issue-card error'));
    assert.ok(!html.includes('onmouseover='));
  });

  it('escapes suggestion and safe priority class', () => {
    const html = SEC.buildSuggestCardHtml({
      priority: 'high"><script>alert(1)</script>',
      description: '${alert(1)}',
    });
    assertPlainTextHtml(html, 'suggest card');
    assert.ok(html.includes('priority-medium') || html.includes('priority-high'));
    assert.ok(!html.includes('<script>'));
  });
});

describe('normal code preserved', () => {
  const samples = [
    'def add(a, b):\n    return a + b\n',
    'if x < 10 and y > 0:\n    print("ok")\n',
    'const add = (a, b) => a + b;\n',
  ];

  for (const code of samples) {
    it(`sanitizeClientCode preserves: ${code.split('\n')[0]}`, () => {
      assert.equal(SEC.sanitizeClientCode(code), code);
    });
  }
});
