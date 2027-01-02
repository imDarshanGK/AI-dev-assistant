import { test, expect } from '@playwright/test';

test('skipping onboarding stays dismissed after reload', async ({ page }) => {
  await page.addInitScript(() => {
    if (sessionStorage.getItem('reset-onboarding-once')) return;
    localStorage.removeItem('qyx_onboarding_completed');
    sessionStorage.setItem('reset-onboarding-once', 'true');
  });
  await page.goto('/app/');

  const overlay = page.locator('.onboarding-overlay');
  await expect(overlay).toBeVisible();
  await overlay.getByRole('button', { name: 'Skip tour' }).click();

  await expect(overlay).toHaveCount(0);
  await expect.poll(() => page.evaluate(
    () => localStorage.getItem('qyx_onboarding_completed'),
  )).toBe('true');

  await page.reload();
  await expect(page.locator('.onboarding-overlay')).toHaveCount(0);
});
