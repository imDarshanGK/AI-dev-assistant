import { test, expect } from '@playwright/test';

test('startup ping stays quiet and manual Ping reports API readiness', async ({ page }) => {
  let healthCalls = 0;
  let readinessCalls = 0;
  await page.route('**/health', async route => {
    healthCalls += 1;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ status: 'ok' }),
    });
  });
  await page.route('**/healthz/ready', async route => {
    readinessCalls += 1;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'ok',
        checks: { database: { ok: true, elapsed_ms: 2 } },
      }),
    });
  });

  await page.goto('/app/');
  await expect(page.locator('#apiStatusText')).toHaveText('Connected');
  await expect(page.locator('#apiDiagnostics')).toContainText('API responded in');
  expect(readinessCalls).toBe(0);
  await expect(page.locator('#toastContainer .toast')).toHaveCount(0);

  await page.locator('#pingBtn').click();
  await expect(page.locator('#apiDiagnostics')).toContainText('database ready (2 ms)');
  await expect(page.locator('#toastContainer .toast')).toContainText('API is reachable');
  expect(healthCalls).toBeGreaterThanOrEqual(2);
  expect(readinessCalls).toBe(1);
});

test('manual Ping reports degraded readiness without rendering remote error markup', async ({ page }) => {
  await page.route('**/health', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ status: 'ok' }),
  }));
  await page.route('**/healthz/ready', route => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({
      status: 'degraded',
      checks: {
        database: {
          ok: false,
          elapsed_ms: 1.2,
          error: 'OperationalError: <img src=x onerror=alert(1)>',
        },
      },
    }),
  }));

  await page.goto('/app/');
  await expect(page.locator('#apiStatusText')).toHaveText('Connected');
  await page.locator('#pingBtn').click();

  await expect(page.locator('#apiDiagnostics')).toContainText(
    'database not ready: OperationalError: <img src=x onerror=alert(1)>',
  );
  await expect(page.locator('#apiDiagnostics img')).toHaveCount(0);
  await expect(page.locator('#toastContainer .toast')).toContainText(
    'backend readiness check failed',
  );
  await expect(page.locator('#toastContainer img')).toHaveCount(0);
});
