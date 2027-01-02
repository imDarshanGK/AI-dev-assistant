'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const Module = require('node:module');
const path = require('node:path');

const EXTENSION_PATH = path.resolve(__dirname, '..', 'extension.js');

function createMemento(initial = {}) {
  const store = new Map(Object.entries(initial));
  const writes = [];
  return {
    store,
    writes,
    get(key, defaultValue) {
      return store.has(key) ? store.get(key) : defaultValue;
    },
    async update(key, value) {
      writes.push({ key, value });
      if (value === undefined) {
        store.delete(key);
      } else {
        store.set(key, value);
      }
    },
    keys() {
      return Array.from(store.keys());
    },
  };
}

function createHarness({ inspected = {}, globalInitial = {}, workspaceInitial = {}, failUpdate = false } = {}) {
  const configListeners = [];
  const registeredCommands = [];
  const outputLines = [];
  const globalState = createMemento(globalInitial);
  const workspaceState = createMemento(workspaceInitial);

  if (failUpdate) {
    globalState.update = async () => {
      throw new Error('storage quota exceeded');
    };
    workspaceState.update = async () => {
      throw new Error('storage quota exceeded');
    };
  }

  const vscodeMock = {
    workspace: {
      getConfiguration() {
        return {
          get(key, defaultValue) {
            const entry = inspected[key];
            return (
              entry?.workspaceFolderValue ??
              entry?.workspaceValue ??
              entry?.globalValue ??
              defaultValue
            );
          },
          inspect(key) {
            return inspected[key] ? { key, ...inspected[key] } : undefined;
          },
        };
      },
      onDidChangeConfiguration(listener) {
        configListeners.push(listener);
        return {
          dispose() {
            const idx = configListeners.indexOf(listener);
            if (idx >= 0) configListeners.splice(idx, 1);
          },
        };
      },
    },
    window: {
      createOutputChannel() {
        return {
          appendLine(line) {
            outputLines.push(line);
          },
          show() {},
          dispose() {},
        };
      },
      showErrorMessage() {},
      showWarningMessage() {},
      showInformationMessage() {},
    },
    languages: {
      createDiagnosticCollection() {
        return {
          set() {},
          delete() {},
          clear() {},
          dispose() {},
        };
      },
    },
    commands: {
      registerCommand(id, handler) {
        registeredCommands.push(id);
        return { dispose() {}, id, handler };
      },
      executeCommand() {},
    },
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2 },
    ViewColumn: { Beside: -2 },
    Range: class Range {},
    Diagnostic: class Diagnostic {},
  };

  const originalLoad = Module._load;
  Module._load = function (request, parent, isMain) {
    if (request === 'vscode') return vscodeMock;
    return originalLoad.call(this, request, parent, isMain);
  };

  delete require.cache[EXTENSION_PATH];
  const ext = require(EXTENSION_PATH);
  Module._load = originalLoad;

  const context = {
    subscriptions: [],
    globalState,
    workspaceState,
  };

  return {
    ext,
    context,
    globalState,
    workspaceState,
    registeredCommands,
    outputLines,
    setInspected(next) {
      inspected = next;
    },
    async fireConfigChange(section = 'qyverixai') {
      const event = {
        affectsConfiguration(target) {
          return section === target || section.startsWith(`${target}.`) || target.startsWith(`${section}.`);
        },
      };
      for (const listener of configListeners) {
        listener(event);
      }
      await new Promise((resolve) => setImmediate(resolve));
    },
  };
}

test('first-time users receive default settings without writing defaults to storage', async () => {
  const h = createHarness();
  h.ext.activate(h.context);
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(h.ext.getEffectiveSettings(), {
    apiUrl: 'https://qyverixai.onrender.com',
    timeout: 30,
  });
  assert.equal(h.globalState.writes.length, 0);
  assert.equal(h.workspaceState.writes.length, 0);
  assert.deepEqual(h.registeredCommands, [
    'qyverixai.analyze',
    'qyverixai.debug',
    'qyverixai.explain',
    'qyverixai.suggest',
    'qyverixai.clearDiagnostics',
    'qyverixai.openSettings',
  ]);
});

test('saves global and workspace settings on configuration change and restores them after restart', async () => {
  const h1 = createHarness();
  h1.ext.activate(h1.context);

  h1.setInspected({
    apiUrl: { globalValue: 'https://global.example.com///' },
    timeout: { globalValue: 45, workspaceValue: 90 },
  });
  await h1.fireConfigChange('qyverixai');

  assert.deepEqual(h1.globalState.get(h1.ext.STORAGE_KEYS.globalSettings), {
    apiUrl: 'https://global.example.com',
    timeout: 45,
  });
  assert.deepEqual(h1.workspaceState.get(h1.ext.STORAGE_KEYS.workspaceSettings), {
    timeout: 90,
  });

  // Simulate extension reload / VS Code restart with empty live inspect values.
  const h2 = createHarness({
    globalInitial: Object.fromEntries(h1.globalState.store),
    workspaceInitial: Object.fromEntries(h1.workspaceState.store),
  });
  h2.ext.activate(h2.context);
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(h2.ext.getEffectiveSettings(), {
    apiUrl: 'https://global.example.com',
    timeout: 90,
  });
  // Startup must not overwrite valid saved preferences with defaults.
  assert.equal(h2.globalState.writes.length, 0);
  assert.equal(h2.workspaceState.writes.length, 0);
});

test('workspace settings override global settings and fall back cleanly when reset', async () => {
  const h = createHarness({
    globalInitial: {
      'qyverixai.settings.global': { apiUrl: 'https://global.example.com', timeout: 40 },
    },
    workspaceInitial: {
      'qyverixai.settings.workspace': { apiUrl: 'http://localhost:8000', timeout: 60 },
    },
  });
  h.ext.activate(h.context);

  assert.deepEqual(h.ext.getEffectiveSettings(), {
    apiUrl: 'http://localhost:8000',
    timeout: 60,
  });

  // Explicit workspace reset removes workspace override and reveals global preference.
  h.setInspected({
    apiUrl: { globalValue: 'https://global.example.com' },
    timeout: { globalValue: 40 },
  });
  await h.fireConfigChange('qyverixai');

  assert.deepEqual(h.workspaceState.get(h.ext.STORAGE_KEYS.workspaceSettings), {});
  assert.deepEqual(h.ext.getEffectiveSettings(), {
    apiUrl: 'https://global.example.com',
    timeout: 40,
  });
});

test('sanitizes invalid, malformed, and missing stored values safely', () => {
  const h = createHarness({
    globalInitial: {
      'qyverixai.settings.global': { apiUrl: 'ftp://invalid.example.com', timeout: -5 },
    },
    workspaceInitial: {
      'qyverixai.settings.workspace': 'not-an-object',
    },
  });
  h.ext.activate(h.context);

  assert.deepEqual(h.ext.getEffectiveSettings(), {
    apiUrl: 'https://qyverixai.onrender.com',
    timeout: 30,
  });

  assert.equal(h.ext.normalizeApiUrl('  http://localhost:8000/  '), 'http://localhost:8000');
  assert.equal(h.ext.normalizeApiUrl(''), undefined);
  assert.equal(h.ext.normalizeApiUrl('not-a-url'), undefined);
  assert.equal(h.ext.normalizeApiUrl('javascript:alert(1)'), undefined);
  assert.equal(h.ext.normalizeTimeout(0), undefined);
  assert.equal(h.ext.normalizeTimeout(Number.NaN), undefined);
  assert.equal(h.ext.normalizeTimeout(Number.POSITIVE_INFINITY), undefined);
  assert.equal(h.ext.normalizeTimeout('30'), undefined);
  assert.equal(h.ext.normalizeTimeout(15), 15);
  assert.deepEqual(h.ext.sanitizePersistedSettings(null), {});
  assert.deepEqual(h.ext.sanitizePersistedSettings([]), {});
});

test('workspaceFolderValue takes highest precedence over workspace and global values', () => {
  const h = createHarness({
    globalInitial: {
      'qyverixai.settings.global': { apiUrl: 'https://saved-global.example.com', timeout: 20 },
    },
    workspaceInitial: {
      'qyverixai.settings.workspace': { apiUrl: 'https://saved-ws.example.com', timeout: 40 },
    },
    inspected: {
      apiUrl: {
        globalValue: 'https://global.example.com',
        workspaceValue: 'https://ws.example.com',
        workspaceFolderValue: 'https://folder.example.com/',
      },
      timeout: {
        globalValue: 25,
        workspaceValue: 50,
        workspaceFolderValue: 75,
      },
    },
  });
  h.ext.activate(h.context);

  assert.deepEqual(h.ext.getEffectiveSettings(), {
    apiUrl: 'https://folder.example.com',
    timeout: 75,
  });
});

test('logs storage write failures without breaking activation', async () => {
  const h = createHarness({
    failUpdate: true,
    inspected: {
      apiUrl: { globalValue: 'https://example.com' },
    },
  });
  assert.doesNotThrow(() => h.ext.activate(h.context));
  await new Promise((resolve) => setImmediate(resolve));

  assert.ok(h.outputLines.some((line) => line.includes('Failed to persist settings')));
});
