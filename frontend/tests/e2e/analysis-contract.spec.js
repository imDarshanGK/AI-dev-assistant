import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

const analysis = JSON.parse(readFileSync(new URL('../fixtures/analysis-success.json', import.meta.url), 'utf8'));

test.beforeEach(async ({ page }) => {
  await page.route('**/history/**', route => route.abort());
  await page.goto('/app/');
  await page.locator('.lang-tab[data-lang="javascript"]').click();
  await page.locator('#codeEditor').fill(analysis.debugging.code);
});

test('Analyze posts the snippet and selected language and renders the API result', async ({ page }) => {
  await page.route('/analyze/', route => route.fulfill({ json: analysis }));
  const pendingRequest = page.waitForRequest('/analyze/');
  await page.locator('#analyzeBtn').click();

  const request = await pendingRequest;
  expect(request.method()).toBe('POST');
  expect(request.headers()['content-type']).toContain('application/json');
  expect(request.postDataJSON()).toMatchObject({
    code: analysis.debugging.code,
    language: 'javascript',
  });

  const summary = page.locator('#explainResult .explain-summary');
  await expect(summary).toBeVisible();
  await expect(summary).toHaveText(analysis.explanation.summary);
  await page.locator('#tab-suggest').click();
  await expect(page.locator('#suggestResult .score-num')).toHaveText(String(analysis.suggestions.overall_score));
});

test('Analyze shows the rate limit message and allows a successful retry', async ({ page }) => {
  const detail = 'Rate limit exceeded. Max 30 requests/minute.';
  await page.route('/analyze/', route => route.fulfill({ json: analysis }));
  await page.route('/analyze/', route => route.fulfill({
    status: 429,
    headers: { 'Retry-After': '1' },
    json: { detail },
  }), { times: 1 });

  const analyze = page.locator('#analyzeBtn');
  await analyze.click();
  const feedback = page.locator('#toastContainer .toast.error');
  await expect(feedback).toBeVisible();
  await expect(feedback).toContainText(detail);
  await expect(analyze).toBeEnabled();
  await expect(page.locator('#codeEditor')).toHaveValue(analysis.debugging.code);

  await analyze.click();
  const summary = page.locator('#explainResult .explain-summary');
  await expect(summary).toBeVisible();
  await expect(summary).toHaveText(analysis.explanation.summary);
});
