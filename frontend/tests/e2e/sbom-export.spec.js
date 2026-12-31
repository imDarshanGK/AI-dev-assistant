import { readFile } from 'node:fs/promises';
import { test, expect } from '@playwright/test';

test('exports the dependency inventory as a CycloneDX SBOM', async ({ page }) => {
  const sbom = {
    bomFormat: 'CycloneDX',
    specVersion: '1.5',
    serialNumber: 'urn:uuid:00000000-0000-4000-8000-000000000001',
    version: 1,
    metadata: { timestamp: '2026-12-30T00:00:00+00:00' },
    components: [
      {
        type: 'library',
        name: 'requests',
        version: '2.32.3',
        purl: 'pkg:pypi/requests@2.32.3',
      },
      {
        type: 'library',
        name: '<img src=x onerror=alert(1)>',
        version: '1.0.0',
        purl: 'pkg:npm/%3Cimg%20src=x%20onerror=alert(1)%3E@1.0.0',
      },
    ],
  };
  let auditRequest;
  await page.route('**/analyze/dependencies/audit', async route => {
    auditRequest = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        audited_count: 2,
        findings_count: 1,
        results: [
          {
            name: 'requests',
            version: '2.32.3',
            ecosystem: 'PyPI',
            advisories: [{
              id: 'GHSA-test-1234',
              summary: '<img src=x onerror=alert(1)>',
              severity: 'HIGH',
              aliases: [],
              url: 'https://osv.dev/vulnerability/GHSA-test-1234',
            }],
          },
          {
            name: '<img src=x onerror=alert(1)>',
            version: '1.0.0',
            ecosystem: 'npm',
            advisories: [],
          },
        ],
      }),
    });
  });
  await page.route('**/analyze/zip/', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      provider: 'rule-based',
      model: 'qyverix-engine-v3',
      file_count: 1,
      total_size_bytes: 10,
      overall_project_score: 80,
      grade: 'B',
      summary: 'Analyzed 1 file(s).',
      files: [{
        filename: 'src/app.py',
        language: 'Python',
        analysis: {
          explanation: {
            summary: 'A sample module.',
            line_count: 1,
            function_count: 0,
          },
          debugging: {
            issues: [],
            clean: true,
            error_count: 0,
            warning_count: 0,
            info_count: 0,
          },
          suggestions: { suggestions: [], overall_score: 80 },
        },
      }],
      repository_compass: {
        files: [{
          path: 'src/app.py',
          language: 'Python',
          size_bytes: 10,
          summary: 'A sample module.',
          score: 80,
          complexity: 1,
          issue_count: 0,
          entry_point_candidate: true,
        }],
        entry_points: ['src/app.py'],
        relationships: [],
        scope_note: 'Static map of analyzed files only. No uploaded code was executed.',
      },
      skipped_files: [],
      dependencies: [{
        name: 'requests',
        version: '2.32.3',
        ecosystem: 'PyPI',
        source_file: 'requirements.txt',
      }, {
        name: '<img src=x onerror=alert(1)>',
        version: '1.0.0',
        ecosystem: 'npm',
        source_file: 'package-lock.json',
      }],
      cyclonedx_sbom: sbom,
    }),
  }));

  await page.goto('/app/');
  await page.locator('#fileInput').setInputFiles({
    name: 'project.zip',
    mimeType: 'application/zip',
    buffer: Buffer.from('mock archive'),
  });
  await page.locator('#analyzeBtn').click();

  const exportButton = page.locator('#export-sbom-btn');
  await expect(exportButton).toBeVisible();
  await expect(page.locator('#repoCompassTitle')).toHaveText('Repo Compass');
  await expect(page.locator('.repo-compass')).toContainText('Filename-based entry-point candidates');
  const compassFile = page.locator('.compass-file[data-compass-path="src/app.py"]');
  await expect(compassFile).toContainText('complexity 1');
  const sourceCard = page.locator('#explainResult .zip-file-card[data-zip-file="src/app.py"]');
  await sourceCard.locator('summary').click();
  await expect(sourceCard).not.toHaveAttribute('open', '');
  await compassFile.click();
  await expect(sourceCard).toHaveAttribute('open', '');
  await expect(page.locator('.zip-file-card img')).toHaveCount(0);
  const dependencyCard = page.locator('.zip-file-card').filter({
    hasText: 'Dependency inventory',
  });
  await expect(dependencyCard).toContainText('requests@2.32.3');
  await dependencyCard.locator('summary').click();
  const auditButton = page.locator('#dependencyAuditBtn');
  await expect(auditButton).toBeVisible();
  await expect(page.locator('#dependencyAuditResults')).toBeEmpty();
  await expect(dependencyCard.locator('.zip-file-body')).toContainText(
    'package names, exact versions, and ecosystems to OSV.dev. Source code is not sent.',
  );
  expect(auditRequest).toBeUndefined();
  await auditButton.click();
  await expect(page.locator('#dependencyAuditResults')).toContainText('GHSA-test-1234');
  await expect(page.locator('#dependencyAuditResults img')).toHaveCount(0);
  expect(auditRequest).toEqual({
    dependencies: [
      { name: 'requests', version: '2.32.3', ecosystem: 'PyPI' },
      { name: '<img src=x onerror=alert(1)>', version: '1.0.0', ecosystem: 'npm' },
    ],
  });
  expect(auditRequest).not.toHaveProperty('code');
  expect(auditRequest.dependencies[0]).not.toHaveProperty('source_file');
  await expect(page.locator('#dependencyAuditResults a')).toHaveAttribute(
    'href',
    'https://osv.dev/vulnerability/GHSA-test-1234',
  );
  const downloadPromise = page.waitForEvent('download');
  await exportButton.click();
  const download = await downloadPromise;

  expect(download.suggestedFilename()).toBe('qyverixai-sbom.cdx.json');
  const downloadPath = await download.path();
  expect(downloadPath).toBeTruthy();
  const downloadedSbom = JSON.parse(await readFile(downloadPath, 'utf8'));
  expect(downloadedSbom.bomFormat).toBe('CycloneDX');
  expect(downloadedSbom.components).toHaveLength(2);
});
