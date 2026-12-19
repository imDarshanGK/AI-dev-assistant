import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { loadSecurityUtils } from './helpers.mjs';

const SEC = loadSecurityUtils();

/**
 * Unit tests for collaboration reconnect and local-edit preservation decisions.
 */
describe('resolveCollabSessionSync', () => {
  // Pending or retried local edits must never be overwritten by server room state.
  it('preserves pending local edits and uploads them when they differ from server state', () => {
    const decision = SEC.resolveCollabSessionSync({
      sessionCode: 'print("remote")',
      localCode: 'print("local unsaved")',
      hasPendingLocalEdits: true,
      preserveLocalEdits: false,
    });
    assert.deepEqual({ ...decision }, { applyRemote: false, pushLocalCode: true });

    const retryDecision = SEC.resolveCollabSessionSync({
      sessionCode: 'print("remote")',
      localCode: 'print("local retry")',
      hasPendingLocalEdits: false,
      preserveLocalEdits: true,
    });
    assert.deepEqual({ ...retryDecision }, { applyRemote: false, pushLocalCode: true });
  });

  // Skip redundant code_update upload when local code already matches server state.
  it('skips uploading when retried local edits already match the server code', () => {
    const decision = SEC.resolveCollabSessionSync({
      sessionCode: 'x = 1',
      localCode: 'x = 1',
      hasPendingLocalEdits: true,
      preserveLocalEdits: true,
    });
    assert.deepEqual({ ...decision }, { applyRemote: false, pushLocalCode: false });
  });

  // Fresh joins hydrate from non-empty rooms or seed empty rooms from editor contents.
  it('applies remote code on clean join or seeds an empty room', () => {
    const cleanJoin = SEC.resolveCollabSessionSync({
      sessionCode: 'def server(): pass',
      localCode: '',
      hasPendingLocalEdits: false,
      preserveLocalEdits: false,
    });
    assert.deepEqual({ ...cleanJoin }, { applyRemote: true, pushLocalCode: false });

    const seedEmpty = SEC.resolveCollabSessionSync({
      sessionCode: '',
      localCode: 'def local(): pass',
      hasPendingLocalEdits: false,
      preserveLocalEdits: false,
    });
    assert.deepEqual({ ...seedEmpty }, { applyRemote: false, pushLocalCode: true });
  });
});
