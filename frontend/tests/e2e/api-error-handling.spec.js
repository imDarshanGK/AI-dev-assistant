import { test, expect } from '@playwright/test';

const BAD_GATEWAY_STATUS = 502;

/**
 * End-to-end tests verifying resilient API and persistence error handling.
 */
test('boots cleanly even when localStorage holds corrupted JSON payloads', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  // Seed malformed localStorage values before page scripts initialize.
  await page.addInitScript(() => {
    localStorage.setItem('qyx_history', '{corrupt-json');
    localStorage.setItem('qyx_favorites', 'not-valid-json');
  });

  await page.route('**/history/**', (route) => route.abort());
  await page.goto('/app/');

  // Empty-state fallbacks should render with zero uncaught page errors.
  await expect(page.locator('#historyList .list-empty')).toBeVisible();
  await expect(page.locator('#favList .list-empty')).toBeVisible();
  expect(pageErrors).toEqual([]);
});

test('handles non-JSON 502 HTML gateway errors safely across analyze and subscribe', async ({ page }) => {
  await page.route('**/history/**', (route) => route.abort());
  await page.goto('/app/');

  // Simulate an upstream proxy returning HTML instead of JSON on /analyze/.
  await page.route('/analyze/', (route) => route.fulfill({
    status: BAD_GATEWAY_STATUS,
    contentType: 'text/html',
    body: '<html><body><h1>502 Bad Gateway</h1><p>Traceback details</p></body></html>',
  }), { times: 1 });

  await page.locator('#codeEditor').fill('print(1)');
  await page.locator('#analyzeBtn').click();

  const analyzeToast = page.locator('#toastContainer .toast.error').last();
  await expect(analyzeToast).toBeVisible();
  await expect(analyzeToast).toContainText('HTTP 502');
  await expect(analyzeToast).not.toContainText('<html>');
  await expect(page.locator('#analyzeBtn')).toBeEnabled();

  // Simulate HTML 502 on /subscribe/ so response parsing never throws SyntaxError.
  await page.route('/subscribe/', (route) => route.fulfill({
    status: BAD_GATEWAY_STATUS,
    contentType: 'text/html',
    body: '<html><body>Bad Gateway</body></html>',
  }), { times: 1 });

  await page.locator('#digestEmail').fill('dev@example.com');
  await page.locator('#digestBtn').click();

  const subToast = page.locator('#toastContainer .toast.error').last();
  await expect(subToast).toContainText('Subscription failed (HTTP 502)');
  await expect(page.locator('#digestBtn')).toBeEnabled();
});
