// Run tests/serve_room_walkthrough_preview.py --port 8006 first.
import { chromium, expect } from '@playwright/test';

const origin = process.env.WALKTHROUGH_TEST_ORIGIN || 'http://127.0.0.1:8006';
const browser = await chromium.launch({ channel: 'msedge', headless: true, args: ['--enable-unsafe-swiftshader'] });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.goto(`${origin}/phong/a1010000-0000-4000-8000-000000000001/tham-quan/`);
  if (await page.locator('[name="username"]').count()) {
    await page.locator('[name="username"]').fill('walkthrough-preview');
    await page.locator('[name="password"]').fill('local-preview-only');
    await page.locator('button[type="submit"]').click();
  }
  const config = JSON.parse(await page.locator('#tour-config').textContent());
  expect(config.floors).toEqual([1, 2, 3, 4, 5]);
  expect(config.rooms).toHaveLength(25);
  await expect(page.locator('#room-tour')).toHaveAttribute('data-ready', 'true', { timeout: 60000 });
  await page.locator('#tour-start').click();
  const picker = page.locator('#tour-elevator');
  await expect(picker).toBeVisible();
  for (const floor of [2, 3, 4, 5, 1]) {
    await expect(picker).toContainText(`${floor === 1 ? 5 : floor - 1}/5`);
    await picker.click();
    await expect(page.locator('#tour-elevator-dialog')).toBeVisible();
    await expect(page.locator('[data-elevator-floor]')).toHaveCount(5);
    await page.locator(`[data-elevator-floor="${floor}"]`).click();
    await expect(page.locator('#room-tour')).toHaveAttribute('data-floor', String(floor), { timeout: 15000 });
    await expect(page.locator('#map-player')).toHaveAttribute('data-floor', String(floor));
    await expect(picker).toContainText(`${floor}/5`);
  }
  console.log('All five floors are available through the visible floor picker.');
} finally {
  await browser.close();
}
