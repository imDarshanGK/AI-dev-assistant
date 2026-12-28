import { test, expect } from '@playwright/test';

const MARKUP_PAYLOAD = '<img src=x onerror="window.__historyXss=1">';
const ATTRIBUTE_PAYLOAD = 'x" onmouseover="window.__labelXss=1';

const entries = [
  {
    id: 1,
    code_hash: 'deadbeef',
    language: MARKUP_PAYLOAD,
    score: 90,
    issue_count: 1,
    timestamp: '2026-01-02 03:04:05',
    code_preview: 'print(1)',
  },
  {
    id: 2,
    code_hash: 'cafebabe',
    language: ATTRIBUTE_PAYLOAD,
    score: 80,
    issue_count: 0,
    timestamp: '2026-01-03 04:05:06',
    code_preview: 'print(2)',
  },
];

test('stored history language cannot inject markup or event handlers', async ({ page }) => {
  await page.route(/\/history\/\?/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        items: entries,
        meta: { total: entries.length, limit: 20, offset: 0, sort_by: 'timestamp', order: 'desc' },
      }),
    }),
  );

  await page.goto('/app/');

  const languages = page.locator('#historyList .history-lang');
  await expect(languages.nth(0)).toHaveText(MARKUP_PAYLOAD);
  await expect(languages.nth(1)).toHaveText(ATTRIBUTE_PAYLOAD);
  await expect(page.locator('#historyList img')).toHaveCount(0);

  const loadButtons = page.locator('#historyList .item-load-btn');
  await expect(loadButtons.nth(0)).not.toHaveAttribute('onmouseover');
  await expect(loadButtons.nth(1)).not.toHaveAttribute('onmouseover');

  const target = loadButtons.nth(1);
  await target.evaluate((button) => {
    button.addEventListener('mouseover', () => {
      button.dataset.mouseoverSeen = 'true';
    }, { once: true });
  });
  await target.hover();
  await expect(target).toHaveAttribute('data-mouseover-seen', 'true');

  const state = await page.evaluate(() => ({
    markup: window.__historyXss,
    attribute: window.__labelXss,
  }));
  expect(state.markup).toBeUndefined();
  expect(state.attribute).toBeUndefined();
});
