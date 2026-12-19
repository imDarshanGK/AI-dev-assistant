import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { loadSecurityUtils } from './helpers.mjs';

const SEC = loadSecurityUtils();

// Fixed reference timestamp for deterministic 7-day expiry assertions.
const BASE_NOW_MS = Date.parse('2026-12-15T12:00:00Z');
const ONE_HOUR_MS = 3600000;
const ONE_DAY_MS = 86400000;

/**
 * Unit tests for shared-link token parsing, expiry calculation, and summary rendering.
 */
describe('extractShareToken', () => {
  // Accept raw tokens, ?share= query URLs, and /share/{token} paths while rejecting invalid input.
  it('parses valid tokens from raw strings, query URLs, and paths', () => {
    assert.equal(SEC.extractShareToken('aB3_xY-9'), 'aB3_xY-9');
    assert.equal(SEC.extractShareToken('https://qyverixai.onrender.com/app/?share=tok_123'), 'tok_123');
    assert.equal(SEC.extractShareToken('?share=tok_456'), 'tok_456');
    assert.equal(SEC.extractShareToken('https://example.org/share/tok_789'), 'tok_789');
  });

  // Reject empty strings, short tokens, and path traversal characters.
  it('returns empty string for unsafe or malformed share inputs', () => {
    assert.equal(SEC.extractShareToken(''), '');
    assert.equal(SEC.extractShareToken(null), '');
    assert.equal(SEC.extractShareToken('ab'), '');
    assert.equal(SEC.extractShareToken('../admin'), '');
    assert.equal(SEC.extractShareToken('https://example.org/app/?share=<script>'), '');
  });
});

describe('computeShareExpiry', () => {
  // Active links within 7 days report remaining days and hours.
  it('reports active, expiring, expired, and unknown states accurately', () => {
    const activeIso = new Date(BASE_NOW_MS - 2 * ONE_DAY_MS).toISOString();
    const active = SEC.computeShareExpiry(activeIso, BASE_NOW_MS);
    assert.equal(active.expired, false);
    assert.equal(active.statusKind, 'active');
    assert.match(active.statusLabel, /Active · 5d 0h left/);

    const expiringIso = new Date(BASE_NOW_MS - 6 * ONE_DAY_MS - 18 * ONE_HOUR_MS).toISOString();
    const expiring = SEC.computeShareExpiry(expiringIso, BASE_NOW_MS);
    assert.equal(expiring.expired, false);
    assert.equal(expiring.statusKind, 'expiring');
    assert.match(expiring.statusLabel, /Expires in 6h/);

    const expiredIso = new Date(BASE_NOW_MS - 8 * ONE_DAY_MS).toISOString();
    const expired = SEC.computeShareExpiry(expiredIso, BASE_NOW_MS);
    assert.equal(expired.expired, true);
    assert.equal(expired.statusKind, 'expired');

    const unknown = SEC.computeShareExpiry('not-a-date', BASE_NOW_MS);
    assert.equal(unknown.statusKind, 'unknown');
  });
});

describe('buildShareSummaryData and buildShareSummaryHtml', () => {
  // Single-file share payloads extract language, score, issue summary, and safe HTML.
  it('builds escaped summary metadata and handles XSS payloads safely', () => {
    const xssPayload = '<img src=x onerror="alert(1)">';
    const record = {
      id: 'share_99',
      action: xssPayload,
      created_at: new Date(BASE_NOW_MS - ONE_DAY_MS).toISOString(),
      code: 'def divide(a, b):\n    return a / b\n',
      result: {
        provider: 'rule-based',
        explanation: { language: 'Python', summary: xssPayload },
        debugging: { summary: 'Found 1 issue.', issues: [{ type: 'ZeroDivisionError' }] },
        suggestions: { overall_score: 75, grade: 'B' },
      },
    };

    const data = SEC.buildShareSummaryData(record, BASE_NOW_MS);
    assert.equal(data.id, 'share_99');
    assert.equal(data.score, 75);
    assert.equal(data.grade, 'B');
    assert.equal(data.expiry.statusKind, 'active');

    const html = SEC.buildShareSummaryHtml(data);
    assert.ok(!html.includes('<img'), 'XSS markup must be escaped');
    assert.match(html, /&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt;/);
    assert.match(html, /75\/100 \(B\)/);
  });

  // ZIP share payloads surface project score and file count cleanly.
  it('formats ZIP share records cleanly', () => {
    const zipSummary = SEC.buildShareSummaryData(
      {
        id: 'zip_1',
        action: 'analyze',
        created_at: new Date(BASE_NOW_MS).toISOString(),
        code: '',
        result: {
          overall_project_score: 90,
          grade: 'A',
          file_count: 3,
          summary: 'Analyzed 3 file(s).',
          files: [{ filename: 'a.py' }],
        },
      },
      BASE_NOW_MS,
    );
    assert.equal(zipSummary.language, 'Project ZIP');
    assert.equal(zipSummary.score, 90);
    assert.equal(zipSummary.issueSummary, '3 file(s) analyzed');
  });
});
