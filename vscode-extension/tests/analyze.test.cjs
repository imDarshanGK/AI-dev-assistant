const assert = require('node:assert/strict');
const { once } = require('node:events');
const { readFileSync } = require('node:fs');
const { createServer } = require('node:http');
const { join } = require('node:path');
const { test } = require('node:test');
const { compileFunction } = require('node:vm');

const filename = join(__dirname, '..', 'extension.js');
const source = readFileSync(filename, 'utf8');
const documentUri = 'file:///fixture.py';
const code = 'value = 1';

async function activateWithFixture(t, { text = code, status = 200, body = {} } = {}) {
  const requests = [];
  const server = createServer(async (request, response) => {
    let payload = '';
    for await (const chunk of request) payload += chunk;
    requests.push({ method: request.method, path: request.url, body: JSON.parse(payload) });
    response.writeHead(status, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify(body));
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise((resolve, reject) => {
    server.close((error) => error ? reject(error) : resolve());
  }));

  const commands = new Map();
  const warnings = [];
  const errors = [];
  const panels = [];
  const diagnostics = new Map();
  const vscode = {
    commands: {
      registerCommand(name, run) {
        commands.set(name, run);
        return { dispose() {} };
      },
    },
    languages: {
      createDiagnosticCollection() {
        return { dispose() {}, set: (uri, entries) => diagnostics.set(uri, entries) };
      },
    },
    workspace: {
      getConfiguration() {
        return {
          get: (key, fallback) => key === 'apiUrl'
            ? `http://127.0.0.1:${server.address().port}`
            : fallback,
        };
      },
    },
    window: {
      activeTextEditor: {
        document: { getText: () => text, languageId: 'python', fileName: 'fixture.py', uri: documentUri },
      },
      createWebviewPanel() {
        const panel = { webview: { html: '' } };
        panels.push(panel);
        return panel;
      },
      showWarningMessage: (message) => warnings.push(message),
      showErrorMessage: (message) => errors.push(message),
      showInformationMessage() {},
    },
    ViewColumn: { Beside: 2 },
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2 },
    Range: class {
      constructor(startLine, startCharacter, endLine, endCharacter) {
        this.start = { line: startLine, character: startCharacter };
        this.end = { line: endLine, character: endCharacter };
      }
    },
    Diagnostic: class {
      constructor(range, message, severity) {
        Object.assign(this, { range, message, severity });
      }
    },
  };

  const compiled = compileFunction(source, ['exports', 'require'], { filename });
  const extension = {};
  compiled(extension, (name) => name === 'vscode' ? vscode : require(name));
  extension.activate({ subscriptions: [] });
  t.after(() => extension.deactivate());
  return { analyze: commands.get('qyverixai.analyze'), requests, warnings, errors, panels, diagnostics };
}

test('analyze warns on an empty file without creating a panel or sending a request', async (t) => {
  const fixture = await activateWithFixture(t, { text: '  ' });
  await fixture.analyze();

  assert.deepEqual(fixture.warnings, ['Active file is empty']);
  assert.deepEqual(fixture.requests, []);
  assert.deepEqual(fixture.panels, []);
});

test('analyze sends the active document and displays diagnostics and results', async (t) => {
  const fixture = await activateWithFixture(t, {
    body: {
      provider: 'fixture',
      model: 'local-test',
      analysis_time_ms: 5,
      explanation: {
        language: 'python', summary: 'Assigns a simple value.', key_points: [],
        complexity: 'low', line_count: 1, function_count: 0, class_count: 0,
      },
      debugging: {
        issues: [{ type: 'style', line: 1, description: 'Prefer a clearer name', severity: 'warning' }],
        clean: false, error_count: 0, warning_count: 1, info_count: 0,
      },
      suggestions: { suggestions: [], overall_score: 85, grade: 'B', next_step: '' },
    },
  });
  await fixture.analyze();

  assert.deepEqual(fixture.requests, [{ method: 'POST', path: '/analyze/', body: { code, language: 'python' } }]);
  assert.match(fixture.panels[0].webview.html, /Assigns a simple value\./);
  const [diagnostic] = fixture.diagnostics.get(documentUri);
  assert.equal(diagnostic.range.start.line, 0);
  assert.equal(diagnostic.message, 'style: Prefer a clearer name');
  assert.equal(diagnostic.severity, 1);
  assert.deepEqual(fixture.errors, []);
});

test('analyze surfaces a server error and leaves the diagnostics unchanged', async (t) => {
  const fixture = await activateWithFixture(t, { status: 503, body: { detail: 'Analysis unavailable' } });
  await fixture.analyze();

  assert.equal(fixture.requests.length, 1);
  assert.match(fixture.panels[0].webview.html, /Analysis unavailable/);
  assert.equal(fixture.errors.length, 1);
  assert.match(fixture.errors[0], /QyverixAI analysis failed: API error 503/);
  assert.equal(fixture.diagnostics.size, 0);
});
