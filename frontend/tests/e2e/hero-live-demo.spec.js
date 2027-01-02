import { test, expect } from '@playwright/test';

test('hero demo runs the real analysis API and shows its finding', async ({ page }) => {
  const analysisResponse = page.waitForResponse(response => {
    const request = response.request();
    return new URL(response.url()).pathname === '/analyze/' && request.method() === 'POST';
  });

  await page.goto('/app/');
  await page.locator('#heroDemoButton').click();

  const response = await analysisResponse;
  expect(response.status()).toBe(200);
  await expect(page.locator('#heroDemoFeedback')).toHaveAttribute('data-state', 'finding-error');
  await expect(page.locator('#heroDemoHeadline')).toContainText('ZeroDivisionError');
  await expect(page.locator('#analysisStatusBadge')).toHaveText('Completed');
});
