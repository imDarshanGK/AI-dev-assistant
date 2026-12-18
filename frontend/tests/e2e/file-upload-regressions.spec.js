
import { test, expect } from '@playwright/test';

test('keeps drag-and-drop feedback visible until all nested drag leaves finish', async ({ page }) => {
  await page.goto('/app/');

  const editorWrap = page.locator('#editorWrap');
  const dropOverlay = page.locator('#dropOverlay');

  // First drag enters the editor.
  await editorWrap.dispatchEvent('dragenter');
  await expect(editorWrap).toHaveClass(/drag-over/);
  await expect(dropOverlay).toHaveClass(/visible/);
  await expect(dropOverlay).toHaveAttribute('aria-hidden', 'false');

  // A nested drag enter must not prematurely hide the overlay.
  await editorWrap.dispatchEvent('dragenter');
  await editorWrap.dispatchEvent('dragleave');

  await expect(editorWrap).toHaveClass(/drag-over/);
  await expect(dropOverlay).toHaveClass(/visible/);

  // The final drag leave should reset the visual state.
  await editorWrap.dispatchEvent('dragleave');

  await expect(editorWrap).not.toHaveClass(/drag-over/);
  await expect(dropOverlay).not.toHaveClass(/visible/);
  await expect(dropOverlay).toHaveAttribute('aria-hidden', 'true');
});

test('an empty drop clears drag feedback without changing editor content', async ({ page }) => {
  await page.goto('/app/');

  const editorWrap = page.locator('#editorWrap');
  const dropOverlay = page.locator('#dropOverlay');
  const editor = page.locator('#codeEditor').first();

  const originalCode = 'def regression_test():\n    return True';

  await editor.fill(originalCode);

  await editorWrap.dispatchEvent('dragenter');

  await expect(dropOverlay).toHaveClass(/visible/);

  // Simulate dropping without any files.
  const dataTransfer = await page.evaluateHandle(() => new DataTransfer());

  await editorWrap.dispatchEvent('drop', { dataTransfer });

  await expect(editor).toHaveValue(originalCode);
  await expect(editorWrap).not.toHaveClass(/drag-over/);
  await expect(dropOverlay).not.toHaveClass(/visible/);
  await expect(dropOverlay).toHaveAttribute('aria-hidden', 'true');
});
