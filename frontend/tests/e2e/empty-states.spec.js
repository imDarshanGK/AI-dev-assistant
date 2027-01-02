import { test, expect } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.clear();
    localStorage.setItem('qyx_onboarding_completed', 'true');
  });
});

test('surfaces result empty states before any analysis', async ({ page }) => {
  await page.goto('/app/');

  const emptyExplain = page.locator('#emptyExplain');
  await expect(emptyExplain).toBeVisible();
  await expect(emptyExplain.locator('.empty-title')).toHaveText('No analysis yet');
  await expect(page.locator('#explainResult')).toBeHidden();

  await page.locator('#tab-debug').click();
  const emptyDebug = page.locator('#emptyDebug');
  await expect(emptyDebug).toBeVisible();
  await expect(emptyDebug.locator('.empty-title')).toHaveText('No bugs scanned');
  await expect(page.locator('#debugResult')).toBeHidden();

  await page.locator('#tab-suggest').click();
  const emptySuggest = page.locator('#emptySuggest');
  await expect(emptySuggest).toBeVisible();
  await expect(emptySuggest.locator('.empty-title')).toHaveText('No suggestions yet');
  await expect(page.locator('#suggestResult')).toBeHidden();
});

test('surfaces history and favorites empty states with no saved data', async ({ page }) => {
  await page.route('**/history/**', (route) => route.abort());
  await page.goto('/app/');

  await expect(page.locator('#historyList .list-empty')).toBeVisible();
  await expect(page.locator('#historyList .list-empty')).toHaveText(
    'No history yet. Run your first analysis.'
  );

  await expect(page.locator('#favList .list-empty')).toBeVisible();
  await expect(page.locator('#favList .list-empty')).toHaveText('Analyze code, then select the star to save a favorite.');
});

test('empty history action returns keyboard focus to the editor after clear', async ({ page }) => {
  await page.route('**/history/**', route => route.abort());
  await page.goto('/app/');
  const action = page.locator('#historyList a[href="#codeEditor"]');
  await expect(action).toBeVisible();
  await action.focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#codeEditor')).toBeFocused();
  await page.locator('#codeEditor').fill('print(42)');
  await page.locator('#analyzeBtn').click();
  await expect(page.locator('#historyList .history-item')).toHaveCount(1);
  await expect(action).toHaveCount(0);

  const search = page.locator('#historySearchInput');
  await search.fill('missing-query');
  await expect(page.locator('#historyList .list-empty')).toBeVisible();
  await expect(action).toHaveCount(0);
  await search.clear();
  await expect(page.locator('#historyList .history-item')).toHaveCount(1);

  page.once('dialog', dialog => dialog.accept());
  await page.locator('#clearHistoryBtn').click();
  await action.focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#codeEditor')).toBeFocused();
});

test('empty favorites guides saving and returns keyboard focus after clearing', async ({ page }) => {
  await page.route('**/history/**', route => route.abort());
  await page.goto('/app/');
  await expect(page.locator('#favList .list-empty')).toContainText('Analyze code, then select the star to save a favorite.');
  const action = page.locator('#favList a[href="#codeEditor"]');
  await expect(action).toBeVisible();
  await action.focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#codeEditor')).toBeFocused();
  await page.locator('#codeEditor').fill('print("favorite")');
  await page.locator('#analyzeBtn').click();
  await expect(page.locator('#favBtn')).toBeEnabled();
  await page.locator('#favBtn').click();
  await expect(page.locator('#favList .fav-item')).toHaveCount(1);
  page.once('dialog', dialog => dialog.accept());
  await page.locator('#clearFavsBtn').click();
  await page.locator('#langSelect').selectOption('fr');
  await expect(action).toHaveText('Activer l’éditeur');
  await expect(page.locator('#favList .list-empty')).toContainText('l’étoile');
  await expect(action).toBeVisible();
  await action.focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#codeEditor')).toBeFocused();
});
