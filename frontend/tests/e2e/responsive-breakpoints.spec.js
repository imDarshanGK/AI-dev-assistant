import { test, expect } from '@playwright/test';

const DESKTOP_WIDTH = 1024;
const TABLET_WIDTH = 768;
const TABLET_HEIGHT = 1024;
const PORTRAIT_WIDTH = 375;
const PORTRAIT_HEIGHT = 812;
const LANDSCAPE_WIDTH = 667;
const LANDSCAPE_HEIGHT = 375;

/**
 * Verify layout stacking, readability, and zero horizontal overflow across viewports.
 */
test('workspace and bottom panels stack cleanly on tablet without horizontal overflow', async ({ page }) => {
  await page.route('**/history/**', (route) => route.abort());
  await page.setViewportSize({ width: TABLET_WIDTH, height: TABLET_HEIGHT });
  await page.goto('/app/');

  // Tablet 768px falls in 601-900px where both panels must share column 1 and stack vertically.
  const editorPanel = page.locator('#workspace > .panel').nth(0);
  const resultsPanel = page.locator('#workspace > .panel').nth(1);
  const editorBox = await editorPanel.boundingBox();
  const resultsBox = await resultsPanel.boundingBox();

  expect(editorBox).not.toBeNull();
  expect(resultsBox).not.toBeNull();
  expect(Math.abs(editorBox.x - resultsBox.x)).toBeLessThanOrEqual(2);
  expect(resultsBox.y).toBeGreaterThanOrEqual(editorBox.y + editorBox.height - 2);

  const overflow = await page.evaluate(() => (
    document.documentElement.scrollWidth - document.documentElement.clientWidth
  ));
  expect(overflow).toBeLessThanOrEqual(0);
});

test('portrait mobile, narrow desktop, and landscape phone viewports stay readable without horizontal scrolling', async ({ page }) => {
  await page.route('**/history/**', (route) => route.abort());

  // Check narrow desktop / tablet landscape, portrait phone, and landscape phone.
  const viewports = [
    { width: DESKTOP_WIDTH, height: TABLET_WIDTH },
    { width: PORTRAIT_WIDTH, height: PORTRAIT_HEIGHT },
    { width: LANDSCAPE_WIDTH, height: LANDSCAPE_HEIGHT },
  ];

  for (const vp of viewports) {
    await page.setViewportSize(vp);
    await page.goto('/app/');
    await expect(page.locator('#analyzeBtn')).toBeVisible();
    await expect(page.locator('#codeEditor')).toBeVisible();

    const overflow = await page.evaluate(() => (
      document.documentElement.scrollWidth - document.documentElement.clientWidth
    ));
    expect(overflow, `Unexpected horizontal overflow at ${vp.width}x${vp.height}`).toBeLessThanOrEqual(0);
  }

  // Short landscape viewports un-stick nav so header stays out of the editor workspace.
  const navPosition = await page.locator('nav').evaluate((el) => getComputedStyle(el).position);
  expect(navPosition).toBe('static');
});
