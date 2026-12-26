import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { loadSecurityUtils } from './helpers.mjs';

const SEC = loadSecurityUtils();

/**
 * Unit tests for frontend API, timeout, provider, and persistence error hardening.
 */
describe('API and persistence error handling', () => {
  // Timeout and network errors map to predictable, non-leaky messages.
  it('classifies timeout, network, and internal stack errors safely', () => {
    const timeoutErr = new DOMException('The operation timed out.', 'TimeoutError');
    const timeoutRes = SEC.classifyApiError(timeoutErr);
    assert.deepEqual({ ...timeoutRes }, {
      kind: 'timeout',
      message: 'Request timed out. Please try again.',
    });

    const netRes = SEC.classifyApiError(new TypeError('Failed to fetch'));
    assert.deepEqual({ ...netRes }, {
      kind: 'network',
      message: 'Could not reach the API server.',
    });

    const leakedTrace = new Error('Traceback (most recent call last): File "/app/main.py", line 42');
    const safeRes = SEC.classifyApiError(leakedTrace, { fallbackMessage: 'Server failure' });
    assert.deepEqual({ ...safeRes }, {
      kind: 'http',
      message: 'Server failure',
    });
  });

  // Response payload extraction handles JSON, validation lists, and HTML gateways safely.
  it('reads error details from JSON and HTML responses without throwing', async () => {
    const rateLimited = {
      status: 429,
      headers: { get: () => 'application/json' },
      json: async () => ({ detail: 'Rate limit exceeded. Max 30 requests/minute.' }),
    };
    const rlResult = await SEC.readApiErrorPayload(rateLimited, 'Analyze failed');
    assert.deepEqual({ ...rlResult }, {
      status: 429,
      kind: 'rate_limit',
      message: 'Rate limit exceeded. Max 30 requests/minute.',
    });

    const badGatewayHtml = {
      status: 502,
      headers: { get: () => 'text/html' },
      text: async () => '<html><body><h1>502 Bad Gateway</h1></body></html>',
    };
    const gwResult = await SEC.readApiErrorPayload(badGatewayHtml, 'Analysis failed');
    assert.deepEqual({ ...gwResult }, {
      status: 502,
      kind: 'provider',
      message: 'Analysis failed (HTTP 502)',
    });

    const validationList = {
      status: 422,
      headers: { get: () => 'application/json' },
      json: async () => ({ detail: [{ msg: 'code must not be empty' }] }),
    };
    const valResult = await SEC.readApiErrorPayload(validationList, 'Validation failed');
    assert.equal(valResult.kind, 'http');
    assert.equal(valResult.message, 'code must not be empty');

    const uploadTooLarge = {
      status: 413,
      headers: { get: () => 'application/json' },
      json: async () => ({ detail: 'ZIP upload request too large (15 MB; max 10 MB).' }),
    };
    const sizeResult = await SEC.readApiErrorPayload(uploadTooLarge, 'ZIP analysis failed');
    assert.deepEqual({ ...sizeResult }, {
      status: 413,
      kind: 'http',
      message: 'ZIP upload request too large (15 MB; max 10 MB).',
    });
    const statusState = SEC.buildAnalysisStatusState({
      state: 'error',
      filename: 'project.zip',
      errorMessage: sizeResult.message,
    });
    assert.equal(
      statusState.messageText,
      'Analysis failed: ZIP upload request too large (15 MB; max 10 MB).',
    );
  });

  // Malformed JSON and blocked/full Web Storage never crash persistence reads or writes.
  it('handles malformed JSON and storage errors gracefully', () => {
    assert.equal(SEC.parseJsonSafely('{not valid json', null), null);
    assert.deepEqual({ ...SEC.parseJsonSafely('{"ok":true}', {}) }, { ok: true });

    const corruptStore = { getItem: () => '{broken', setItem: () => { throw new Error('QuotaExceededError'); } };
    assert.deepEqual(SEC.safeStorageGetJson('qyx_history', [], corruptStore), []);

    const typeMismatchStore = { getItem: () => '{"not":"an-array"}' };
    assert.deepEqual(SEC.safeStorageGetJson('qyx_history', [], typeMismatchStore), []);

    const writeRes = SEC.safeStorageSetJson('qyx_history', [{ id: 1 }], corruptStore);
    assert.equal(writeRes.ok, false);
    assert.equal(writeRes.error, 'QuotaExceededError');
  });
});
