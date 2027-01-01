import { test, expect } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.clear();
    localStorage.setItem('qyx_onboarding_completed', 'true');
  });
  await page.goto('/app/');
});

test('opens with Ctrl+K, filters commands, and runs the selected action', async ({ page }) => {
  const editor = page.locator('#codeEditor');
  await editor.focus();
  await page.keyboard.press('Control+k');

  const palette = page.locator('#commandPalette');
  const search = page.locator('#commandSearch');
  await expect(palette).toBeVisible();
  await expect(search).toBeFocused();

  await search.fill('sample');
  const commands = page.locator('#commandList .command-item');
  await expect(commands).toHaveCount(1);
  await expect(commands).toContainText('Load sample code');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');

  await expect(palette).toBeHidden();
  await expect(editor).not.toHaveValue('');
});

test('shows an empty state and restores focus after Escape', async ({ page }) => {
  const opener = page.locator('#commandPaletteOpen');
  await opener.click();

  const palette = page.locator('#commandPalette');
  await page.locator('#commandSearch').fill('no command matches this');
  await expect(page.locator('#commandEmpty')).toBeVisible();
  await expect(page.locator('#commandList .command-item')).toHaveCount(0);

  await page.keyboard.press('Escape');
  await expect(palette).toBeHidden();
  await expect(opener).toBeFocused();
});

test('supports keyboard navigation and toggles the theme', async ({ page }) => {
  const theme = page.locator('html');
  const initialTheme = await theme.getAttribute('data-theme');
  await page.locator('#commandPaletteOpen').click();
  await page.locator('#commandSearch').fill('theme');
  await expect(page.locator('#commandList .command-item')).toHaveCount(1);

  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect(theme).not.toHaveAttribute('data-theme', initialTheme);
});
