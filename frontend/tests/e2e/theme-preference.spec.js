import { test, expect } from '@playwright/test';

test('System theme follows OS changes and explicit preferences persist', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto('/app/');

  const root = page.locator('html');
  const themeButton = page.locator('#themeToggle');
  await expect(root).toHaveAttribute('data-theme-preference', 'system');
  await expect(root).toHaveAttribute('data-theme', 'dark');
  await expect(themeButton).toHaveAttribute('aria-label', 'Theme: System. Next: Light.');

  await themeButton.click();
  await expect(root).toHaveAttribute('data-theme-preference', 'light');
  await expect(root).toHaveAttribute('data-theme', 'light');
  expect(await page.evaluate(() => localStorage.getItem('qyx_theme'))).toBe('light');

  await themeButton.click();
  await expect(root).toHaveAttribute('data-theme-preference', 'dark');
  await expect(root).toHaveAttribute('data-theme', 'dark');

  await themeButton.click();
  await expect(root).toHaveAttribute('data-theme-preference', 'system');
  await page.emulateMedia({ colorScheme: 'light' });
  await expect(root).toHaveAttribute('data-theme', 'light');

  await page.reload();
  await expect(root).toHaveAttribute('data-theme-preference', 'system');
  await expect(root).toHaveAttribute('data-theme', 'light');
});
