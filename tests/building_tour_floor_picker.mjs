// Run tests/serve_room_walkthrough_preview.py --port 8006 first.
import { chromium, expect } from '@playwright/test';
import { mkdir } from 'node:fs/promises';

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
  await expect(page.locator('.mini-building-floor')).toHaveCount(5);
  await expect(page.locator('.mini-building-room')).toHaveCount(25);
  await expect(page.locator('[data-mini-floor="1"]')).toHaveClass(/is-current/);
  await expect(page.locator('[data-mini-room="A505"]')).toBeVisible();
  await mkdir('test-results', { recursive: true });
  await page.screenshot({ path: 'test-results/mini-building-5-floors.png' });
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
    await expect(page.locator(`[data-mini-floor="${floor}"]`)).toHaveClass(/is-current/);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator('[data-mini-floor="5"]')).toBeVisible();
  await expect(page.locator('[data-mini-floor="1"]')).toBeVisible();
  const miniMap = await page.locator('.mini-map').boundingBox();
  expect(miniMap.x).toBeGreaterThanOrEqual(0);
  expect(miniMap.y).toBeGreaterThanOrEqual(0);
  expect(miniMap.x + miniMap.width).toBeLessThanOrEqual(390);
  expect(miniMap.y + miniMap.height).toBeLessThanOrEqual(844);
  const floorPicker = await picker.boundingBox();
  expect(floorPicker.y + floorPicker.height).toBeLessThan(miniMap.y);
  await page.screenshot({ path: 'test-results/mini-building-5-floors-mobile.png' });
  console.log('All five floors and 25 rooms stay visible in the mini map; current floor follows floor changes.');
} finally {
  await browser.close();
}
