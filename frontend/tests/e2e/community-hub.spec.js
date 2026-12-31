import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const A11Y_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

async function mockCommunityData(page) {
  await page.route('https://avatars.githubusercontent.com/**', route => route.abort());
  await page.route('**/github/contributors', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify([
      { login: 'zara', avatar_url: 'https://avatars.githubusercontent.com/u/2?v=4', contributions: 200 },
      { login: 'aaron', avatar_url: 'https://avatars.githubusercontent.com/u/1?v=4', contributions: 400 },
    ]),
  }));
}

async function openCommunitySection(page, contributorCount = 2) {
  await page.goto('/app/');
  await page.locator('#community').scrollIntoViewIfNeeded();
  await expect(page.locator('#communityContributorsList > .community-contributor:not(.community-marquee-repeat)')).toHaveCount(contributorCount);
}

async function expectAccessibleCommunity(page) {
  const results = await new AxeBuilder({ page })
    .include('#community')
    .withTags(A11Y_TAGS)
    .analyze();
  expect(results.violations).toEqual([]);
}

test('community hub displays alphabetized contributors without issue or AI sections', async ({ page }) => {
  await mockCommunityData(page);
  await openCommunitySection(page);

  const originalContributors = page.locator('#communityContributorsList > .community-contributor:not(.community-marquee-repeat)');
  await expect(originalContributors.locator('.community-contributor-name')).toHaveText(['aaron', 'zara']);
  await expect(page.locator('#communityIssuesList')).toHaveCount(0);
  await expect(page.getByText('Optional, AI-powered')).toHaveCount(0);
  await expect(page.getByText('Understand an issue before you start')).toHaveCount(0);
  await expect(page.getByText('Choose an issue to get started')).toHaveCount(0);
  await expectAccessibleCommunity(page);

  await page.locator('#themeToggle').click();
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter((animation) => animation.effect?.getTiming().iterations !== Infinity)
        .map((animation) => animation.finished.catch(() => {}))
    )
  );
  await expectAccessibleCommunity(page);
});

test('community contributor rail loops and can be paused accessibly', async ({ page }) => {
  await mockCommunityData(page);
  await openCommunitySection(page);

  const track = page.locator('#communityContributorsTrack');
  const clone = page.locator('#communityContributorsClone');
  const motionToggle = page.locator('#communityMotionToggle');
  await expect(track).toHaveAttribute('data-ready', 'true');
  expect(await clone.evaluate(element => element.inert)).toBe(true);
  expect(await page.locator('#communityContributorsList > .community-marquee-repeat').count()).toBeGreaterThan(0);
  expect(await track.evaluate(element => getComputedStyle(element).animationName)).toBe('communityMarquee');

  await motionToggle.click();
  await expect(motionToggle).toHaveAttribute('aria-pressed', 'true');
  expect(await track.evaluate(element => getComputedStyle(element).animationName)).toBe('none');
  expect(await clone.evaluate(element => getComputedStyle(element).display)).toBe('none');

  await motionToggle.click();
  await expect(motionToggle).toHaveAttribute('aria-pressed', 'false');
});

test('community contributor rail respects reduced motion and fits mobile', async ({ page }) => {
  await mockCommunityData(page);
  await page.setViewportSize({ width: 320, height: 780 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await openCommunitySection(page);

  await expect(page.locator('#communityMotionToggle')).toBeDisabled();
  await expect(page.locator('html')).toHaveAttribute('data-community-motion', 'paused');
  expect(await page.locator('#communityContributorsTrack').evaluate(element => getComputedStyle(element).animationName)).toBe('none');
  expect(await page.locator('#communityContributorsClone').evaluate(element => getComputedStyle(element).display)).toBe('none');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await expectAccessibleCommunity(page);
});

test('community contributor loading requests every GitHub pagination page', async ({ page }) => {
  await page.route('https://avatars.githubusercontent.com/**', route => route.abort());
  await page.route('**/github/contributors', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify([
      ...Array.from({ length: 100 }, (_, index) => ({
        login: `contributor-${String(index + 1).padStart(3, '0')}`,
        avatar_url: `https://avatars.githubusercontent.com/u/${index + 1}?v=4`,
      })),
      {
        login: 'future-contributor',
        avatar_url: 'https://avatars.githubusercontent.com/u/101?v=4',
      },
    ]),
  }));

  await openCommunitySection(page, 101);
  await expect(page.locator('#communityContributorsStatus')).toContainText('101 public contributor profiles');
  await expect(page.locator('#communityContributorsList > .community-contributor:not(.community-marquee-repeat)')).toHaveCount(101);
});
