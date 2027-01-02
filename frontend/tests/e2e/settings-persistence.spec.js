import { test, expect } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.goto('/app/');
  await page.evaluate(() => {
    localStorage.clear();
    localStorage.setItem('qyx_onboarding_completed', 'true');
  });
  await page.reload();
});

test('persists selected language after page reload', async ({ page }) => {
  await page.locator('.lang-tab[data-lang="java"]').click();
  await page.reload();

  await expect(
    page.locator('.lang-tab[data-lang="java"]')
  ).toHaveAttribute('aria-pressed', 'true');
});

test('persists selected mode after page reload', async ({ page }) => {
  await page.locator('.mode-btn[data-mode="debug"]').click();
  await page.reload();

  await expect(
    page.locator('.mode-btn[data-mode="debug"]')
  ).toHaveAttribute('aria-pressed', 'true');
});

test('uses default settings when saved values are invalid', async ({ page }) => {
  await page.evaluate(() => {
    localStorage.setItem('qyx_selected_lang', 'invalid');
    localStorage.setItem('qyx_selected_mode', 'invalid');
  });

  await page.reload();

  await expect(
    page.locator('.lang-tab[data-lang="python"]')
  ).toHaveAttribute('aria-pressed', 'true');

  await expect(
    page.locator('.mode-btn[data-mode="analyze"]')
  ).toHaveAttribute('aria-pressed', 'true');
});