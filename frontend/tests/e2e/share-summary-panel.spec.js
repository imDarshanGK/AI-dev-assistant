import { test, expect } from '@playwright/test';

const TWO_DAYS_MS = 2 * 86400000;
const SAMPLE_SCORE = 88;
const ACTIVE_SHARE = {
  id: 'demo123',
  user_id: 7,
  action: 'analyze',
  code: 'def greet(name):\n    return "hi " + name\n',
  created_at: new Date(Date.now() - TWO_DAYS_MS).toISOString(),
  result: {
    provider: 'rule-based',
    model: 'qyverix-engine-v3',
    explanation: {
      language: 'Python',
      summary: 'Returns a greeting <img src=x onerror="window.__shareXss=1"> string.',
      key_points: ['Defines function greet.'],
      complexity: 'Beginner',
      line_count: 2,
      function_count: 1,
      class_count: 0,
      cyclomatic_complexity: 1,
      complexity_risk: 'Low',
    },
    debugging: {
      summary: 'Found 0 issues.',
      clean: true,
      error_count: 0,
      warning_count: 0,
      info_count: 0,
      issues: [],
      code: 'def greet(name):\n    return "hi " + name\n',
    },
    suggestions: {
      overall_score: SAMPLE_SCORE,
      grade: 'B',
      next_step: 'Add type annotations.',
      suggestions: [],
    },
  },
};

// Verify active share summary previews metadata, neutralizes XSS, and opens full report.
test('shared link summary panel inspects metadata and opens full report safely', async ({ page }) => {
  await page.route('**/share/demo123', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(ACTIVE_SHARE),
    }),
  );

  await page.goto('/app/');
  await page.locator('#shareInspectorBtn').click();
  await expect(page.locator('#shareSummaryPanel')).toBeVisible();

  // Inspect by full share URL containing ?share=demo123.
  await page.locator('#shareTokenInput').fill('https://qyverixai.onrender.com/app/?share=demo123');
  await page.locator('#shareInspectBtn').click();

  await expect(page.locator('#shareSummaryCard .share-expiry-active')).toContainText('Active');
  await expect(page.locator('#shareSummaryCard')).toContainText('88/100 (B)');
  await expect(page.locator('#shareSummaryCard img')).toHaveCount(0);
  expect(await page.evaluate(() => window.__shareXss)).toBeUndefined();

  // Confirm Open Full Report populates both editor and results panel.
  await page.locator('#openSharedReportBtn').click();
  await expect(page.locator('#codeEditor')).toHaveValue(/def greet\(name\)/);
  await expect(page.locator('#explainResult .explain-summary')).toBeVisible();
});

// Verify expired or missing share tokens surface a clear error without loading stale data.
test('shared link summary panel shows error status for expired share links', async ({ page }) => {
  await page.route('**/share/expired99', (route) =>
    route.fulfill({
      status: 404,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Shared result expired' }),
    }),
  );

  await page.goto('/app/');
  await page.locator('#shareInspectorBtn').click();
  await page.locator('#shareTokenInput').fill('expired99');
  await page.locator('#shareInspectBtn').click();
  await expect(page.locator('#shareStatusMsg')).toContainText('Shared result expired');
});
