import { test, expect } from '@playwright/test';

test('account dialog signs up, loads dashboard data, and signs out', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('qyx_onboarding_completed', 'true');
  });

  await page.goto('/app/');
  await page.locator('#accountOpen').click();
  await expect(page.locator('#accountDialog')).toBeVisible();

  await page.locator('#accountSignupTab').click();
  const email = `browser-${Date.now()}@example.com`;
  await page.locator('#accountSignupEmail').fill(email);
  await page.locator('#accountSignupPassword').fill('browser-test-password');
  await page.locator('#accountSignupForm button[type="submit"]').click();

  await expect(page.locator('#accountSignedIn')).toBeVisible();
  await expect(page.locator('#accountEmail')).toContainText(email);
  await expect(page.locator('#accountHistoryCount')).toHaveText('0');
  await expect(page.locator('#accountFavoriteCount')).toHaveText('0');

  await page.locator('#accountLogout').click();
  await expect(page.locator('#accountSignedOut')).toBeVisible();
  await expect(page.locator('#accountStatus')).toContainText('Signed out');
});
