import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { loadSecurityUtils } from './helpers.mjs';

const SEC = loadSecurityUtils();

// Sample full-analysis payload shared across plain-text summary assertions.
const SAMPLE_SCORE = 78;
const SAMPLE_LINE = 2;
const FULL_RESULT = {
  provider: 'rule-based',
  model: 'qyverix-engine-v3',
  explanation: {
    language: 'Python',
    complexity: 'Beginner',
    cyclomatic_complexity: SAMPLE_LINE,
    complexity_risk: 'Low',
    summary: 'Divides two numbers.',
  },
  debugging: {
    summary: 'Found 1 issue: 1 error, 0 warnings, 0 info.',
    issues: [{ severity: 'error', type: 'ZeroDivisionError', line: SAMPLE_LINE, description: 'Divisor may be zero.' }],
  },
  suggestions: {
    overall_score: SAMPLE_SCORE,
    grade: 'B',
    next_step: 'Guard the divisor before dividing.',
    suggestions: [{ priority: 'high', category: 'Error Handling', description: 'Guard zero divisor before dividing.' }],
  },
};

/**
 * Unit tests for QyverixSecurity.buildPlainTextSummary across analysis modes.
 */
describe('buildPlainTextSummary', () => {
  // Invalid inputs should safely yield an empty string.
  it('returns an empty string for missing or non-object results', () => {
    assert.equal(SEC.buildPlainTextSummary(null), '');
    assert.equal(SEC.buildPlainTextSummary(undefined), '');
    assert.equal(SEC.buildPlainTextSummary('invalid'), '');
    assert.equal(SEC.buildPlainTextSummary({}), '');
  });

  // Full single-file analysis should include score, metadata, and findings.
  it('formats full single-file analysis with findings and score', () => {
    const summary = SEC.buildPlainTextSummary(FULL_RESULT);
    assert.match(summary, /QyverixAI Plain Text Summary/);
    assert.match(summary, /Engine: rule-based \/ qyverix-engine-v3/);
    assert.match(summary, /Language: Python/);
    assert.match(summary, /Complexity: Beginner \(Cyclomatic: 2, Risk: Low\)/);
    assert.match(summary, /Score: 78\/100 \(B\)/);
    assert.match(summary, /Findings \(1\):/);
    assert.match(summary, /- \[ERROR\] ZeroDivisionError \(Line 2\): Divisor may be zero\./);
    assert.match(summary, /Suggestions \(1\):/);
    assert.match(summary, /- \[HIGH\] Error Handling: Guard zero divisor before dividing\./);
  });

  // Single-mode endpoints (explain / debug / suggest) omit absent sections cleanly.
  it('supports explain-only, debug-only, and suggest-only partial results', () => {
    const explainOnly = SEC.buildPlainTextSummary({
      explanation: { language: 'JavaScript', complexity: 'Intermediate', summary: 'Fetches API data.' },
    });
    assert.match(explainOnly, /Language: JavaScript/);
    assert.doesNotMatch(explainOnly, /Findings/);

    const debugClean = SEC.buildPlainTextSummary({
      debugging: { summary: 'No issues found.', issues: [] },
    });
    assert.match(debugClean, /Findings \(0\):/);

    const suggestOnly = SEC.buildPlainTextSummary({
      suggestions: { overall_score: SAMPLE_SCORE, grade: 'B', next_step: 'Looks good.', suggestions: [] },
    });
    assert.match(suggestOnly, /Score: 78\/100 \(B\)/);
    assert.match(suggestOnly, /Next Step: Looks good\./);
  });

  // ZIP project payloads aggregate project score and file highlights.
  it('formats ZIP project analysis consistently without crashing on partial file metrics', () => {
    const zipResult = {
      provider: 'rule-based',
      model: 'qyverix-engine-v3',
      file_count: SAMPLE_LINE,
      overall_project_score: SAMPLE_SCORE,
      grade: 'B',
      summary: 'Analyzed 2 file(s). Overall project score: 78/100.',
      skipped_files: ['dist/bundle.min.js'],
      files: [
        { filename: 'src/app.py', language: 'Python', analysis: { debugging: { issues: [{ type: 'BareExcept' }] }, suggestions: { overall_score: SAMPLE_SCORE, grade: 'B' } } },
        { filename: 'src/util.py', language: 'Python', analysis: { debugging: { issues: [] }, suggestions: { overall_score: SAMPLE_SCORE, grade: 'B' } } },
      ],
    };

    const summary = SEC.buildPlainTextSummary(zipResult);
    assert.match(summary, /Mode: Project ZIP/);
    assert.match(summary, /Files Analyzed: 2 \(Skipped: 1\)/);
    assert.match(summary, /Overall Score: 78\/100 \(B\)/);
    assert.match(summary, /- src\/app\.py \(Python\): 78\/100 \(B\), 1 issue\(s\)/);
    assert.match(summary, /- src\/util\.py \(Python\): 78\/100 \(B\), 0 issue\(s\)/);
  });
});
