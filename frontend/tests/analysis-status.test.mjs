import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { loadSecurityUtils } from './helpers.mjs';

const SEC = loadSecurityUtils();

/**
 * Unit tests for analysis status banner formatting across lifecycle states.
 */
describe('buildAnalysisStatusState', () => {
  // Default idle and ZIP-ready states guide users clearly before analysis starts.
  it('formats idle and zip-ready states accurately', () => {
    const idle = SEC.buildAnalysisStatusState();
    assert.deepEqual(
      { ...idle },
      {
        state: 'idle',
        badgeText: 'Idle',
        messageText: 'Paste code or upload a file, then run analysis.',
        metaText: '',
      },
    );

    const zipReady = SEC.buildAnalysisStatusState({ state: 'idle', filename: 'sample.zip' });
    assert.deepEqual(
      { ...zipReady },
      {
        state: 'idle',
        badgeText: 'Ready',
        messageText: 'ZIP ready (sample.zip) — select Analyze Code to scan.',
        metaText: '',
      },
    );
  });

  // Running states surface mode-specific or archive-specific progress cues.
  it('formats running state for single-file modes and ZIP archives', () => {
    const debugRun = SEC.buildAnalysisStatusState({ state: 'running', mode: 'debug' });
    assert.deepEqual(
      { ...debugRun },
      {
        state: 'running',
        badgeText: 'Analyzing',
        messageText: 'Running Debug analysis...',
        metaText: 'Please wait',
      },
    );

    const zipRun = SEC.buildAnalysisStatusState({
      state: 'running',
      mode: 'analyze',
      filename: 'project.zip',
    });
    assert.deepEqual(
      { ...zipRun },
      {
        state: 'running',
        badgeText: 'Analyzing',
        messageText: 'Analyzing project archive (project.zip)...',
        metaText: 'Please wait',
      },
    );
  });

  // Completion states report item counts and rounded latency; failure states keep truncated details.
  it('formats completion metadata correctly', () => {
    const sampleElapsedMs = 42.6;
    const sampleIssueCount = 2;
    const done = SEC.buildAnalysisStatusState({
      state: 'success',
      mode: 'analyze',
      issueCount: sampleIssueCount,
      elapsedMs: sampleElapsedMs,
    });
    assert.deepEqual(
      { ...done },
      {
        state: 'success',
        badgeText: 'Completed',
        messageText: 'Full analysis complete',
        metaText: '2 issue(s) · 43ms',
      },
    );

    const zipDone = SEC.buildAnalysisStatusState({
      state: 'success',
      filename: 'repo.zip',
      fileCount: 4,
      elapsedMs: 120,
    });
    assert.deepEqual(
      { ...zipDone },
      {
        state: 'success',
        badgeText: 'Completed',
        messageText: 'ZIP analysis complete (repo.zip)',
        metaText: '4 file(s) · 120ms',
      },
    );
  });

  // Error states preserve concise details and invite retry.
  it('formats failure state with error detail', () => {
    const failed = SEC.buildAnalysisStatusState({
      state: 'error',
      errorMessage: 'HTTP 503',
    });
    assert.deepEqual(
      { ...failed },
      {
        state: 'error',
        badgeText: 'Failed',
        messageText: 'Analysis failed: HTTP 503',
        metaText: 'Edit code or retry',
      },
    );
  });

  // Invalid state inputs clamp cleanly to idle and honour optional translators.
  it('clamps unknown states and applies translate overrides', () => {
    const custom = SEC.buildAnalysisStatusState({
      state: 'unexpected',
      translate: (key) => (key === 'status_idle_badge' ? 'Waiting' : key),
    });
    assert.equal(custom.state, 'idle');
    assert.equal(custom.badgeText, 'Waiting');
  });
});
