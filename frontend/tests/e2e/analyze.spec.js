import { test, expect } from '@playwright/test';
import { sampleFixturePath } from '../helpers.js';

test('uploads a sample file and renders analysis results', async ({ page }) => {
  await page.goto('/app/');

  const editor = page.locator('#codeEditor').first();
  const analyzeButton = page.locator('#analyzeBtn').first();

  const fileChooserPromise = page.waitForEvent('filechooser');
  await page.getByRole('button', { name: 'Upload source or project ZIP' }).click();
  await (await fileChooserPromise).setFiles(sampleFixturePath());
  await expect(editor).toHaveValue(/def add\(a, b\):/);

  await analyzeButton.click();

  const summary = page.locator('#explainResult .explain-summary');
  await expect(summary).toBeVisible();
  await expect(summary).toHaveText(
    'A short Python snippet (3 lines) that performs a focused task. Good starting point for learners.'
  );
});

for (const failure of ['timeout', 'offline']) {
  test(`keeps the editor text and allows a retry after an analysis ${failure}`, async ({ page }) => {
    if (failure === 'timeout') {
      await page.addInitScript(() => {
        const timeout = AbortSignal.timeout.bind(AbortSignal);
        let firstAnalysis = true;
        AbortSignal.timeout = (milliseconds) => {
          if (milliseconds !== 30000 || !firstAnalysis) return timeout(milliseconds);
          firstAnalysis = false;
          return timeout(250);
        };
      });
    }

    await page.goto('/app/');
    const code = 'def add(a, b):\n    return a + b\n';
    const editor = page.locator('#codeEditor');
    const analyzeButton = page.getByRole('button', { name: 'Analyze Code' });
    await editor.fill(code);

    // Leave the timeout request pending so the browser can abort it.
    await page.route('**/analyze/', (route) => {
      if (failure === 'offline') return route.abort('internetdisconnected');
    });
    try {
      await analyzeButton.click();
      const error = page.getByText(/Analysis failed:/);
      await expect(error).toBeVisible();
      if (failure === 'timeout') await expect(error).toContainText(/timed out/i);
      await expect(editor).toHaveValue(code);
      await expect(analyzeButton).toBeEnabled();
    } finally {
      await page.unroute('**/analyze/');
    }

    await analyzeButton.click();
    await expect(page.locator('#explainResult .explain-summary')).toBeVisible();
    await expect(editor).toHaveValue(code);
  });
}

test('drag-and-drop upload auto-selects the detected language tab', async ({ page }) => {
  await page.goto('/app/');

  const editor = page.locator('#codeEditor').first();
  const javaTab = page.locator('.lang-tab[data-lang="java"]').first();
  const activeTab = page.locator('.lang-tab.active').first();

  await javaTab.click();
  await expect(activeTab).toHaveAttribute('data-lang', 'java');

  const dataTransfer = await page.evaluateHandle(() => {
    const transfer = new DataTransfer();
    transfer.items.add(
      new File(['const answer: number = 42;\n'], 'sample.ts', {
        type: 'text/typescript',
      })
    );
    return transfer;
  });

  await page.locator('.editor-wrap').dispatchEvent('drop', { dataTransfer });

  await expect(editor).toHaveValue('const answer: number = 42;\n');
  await expect(activeTab).toHaveAttribute('data-lang', 'typescript');
});
