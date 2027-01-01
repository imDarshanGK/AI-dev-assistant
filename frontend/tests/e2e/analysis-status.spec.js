import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { readFileSync } from 'node:fs';

const analysis = JSON.parse(readFileSync(new URL('../fixtures/analysis-success.json', import.meta.url), 'utf8'));

test.beforeEach(async ({ page }) => {
  await page.route('**/history/**', route => route.abort());
});

test('surfaces idle, in-progress, completed, and failed analysis states clearly', async ({ page }) => {
  await page.goto('/app/');

  const banner = page.locator('#analysisStatusBanner');
  const badge = page.locator('#analysisStatusBadge');
  const text = page.locator('#analysisStatusText');
  const meta = page.locator('#analysisStatusMeta');
  const analyzeBtn = page.locator('#analyzeBtn');

  await expect(banner).toBeVisible();
  await expect(banner).toHaveAttribute('data-status', 'idle');
  await expect(badge).toHaveText('Idle');

  await page.locator('#codeEditor').fill(analysis.debugging.code);

  let releaseRequest;
  const gate = new Promise(resolve => {
    releaseRequest = resolve;
  });

  await page.route('/analyze/', async route => {
    await gate;
    await route.fulfill({ json: analysis });
  }, { times: 1 });

  await analyzeBtn.click();

  await expect(banner).toHaveAttribute('data-status', 'running');
  await expect(badge).toHaveText('Analyzing');
  await expect(text).toContainText('Running Full analysis');
  await expect(meta).toHaveText('Waiting for analysis provider');
  await expect(analyzeBtn).toHaveAttribute('aria-busy', 'true');
  await expect(analyzeBtn.locator('.btn-text')).toHaveText('Analyzing...');

  releaseRequest();

  await expect(banner).toHaveAttribute('data-status', 'success');
  await expect(badge).toHaveText('Completed');
  await expect(text).toContainText('Full analysis complete');
  await expect(meta).toBeVisible();
  await expect(analyzeBtn).toHaveAttribute('aria-busy', 'false');

  await page.route('/analyze/', route => route.fulfill({
    status: 503,
    json: { detail: 'Analysis backend unavailable' },
  }), { times: 1 });

  await analyzeBtn.click();

  await expect(banner).toHaveAttribute('data-status', 'error');
  await expect(badge).toHaveText('Failed');
  await expect(text).toContainText('Analysis backend unavailable');
  await expect(meta).toHaveText('Edit code or retry');

  const darkA11y = await new AxeBuilder({ page })
    .include('#analysisStatusBanner')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  expect(darkA11y.violations).toEqual([]);

  await page.locator('#themeToggle').click();
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter((animation) => animation.effect?.getTiming().iterations !== Infinity)
        .map((animation) => animation.finished.catch(() => {}))
    )
  );
  const lightA11y = await new AxeBuilder({ page })
    .include('#analysisStatusBanner')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  expect(lightA11y.violations).toEqual([]);
});

test('keeps analysis status indicator visible without overflow on mobile viewports', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/app/');

  const banner = page.locator('#analysisStatusBanner');
  await expect(banner).toBeVisible();

  const box = await banner.boundingBox();
  expect(box).not.toBeNull();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(375);
});
