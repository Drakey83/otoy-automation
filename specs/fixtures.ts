import { test as base, chromium, BrowserContext, Page } from '@playwright/test';
import path from 'path';

const PROFILE_DIR = path.resolve(__dirname, '..', 'browser_profile');

/**
 * Snap the Chromium window to the left half of the available screen.
 *
 * MUST be called AFTER the first page.goto() — Chrome applies its saved
 * session window_placement during navigation, overriding any CDP bounds set
 * before goto.  Calling this post-goto reliably wins every time.
 */
async function snapWindowLeft(context: BrowserContext, page: Page) {
  try {
    const session = await context.newCDPSession(page);
    const { windowId } = await session.send('Browser.getWindowForTarget');
    const sc = await page.evaluate(() => ({ aw: screen.availWidth, ah: screen.availHeight }));
    await session.send('Browser.setWindowBounds', {
      windowId,
      bounds: {
        left: 0,
        top: 0,
        width: Math.floor(sc.aw / 2),
        height: sc.ah,
        windowState: 'normal',
      },
    });
  } catch (_) {
    // Window positioning is best-effort — never block tests if CDP fails
  }
}

type Fixtures = { context: BrowserContext; page: Page };

export const test = base.extend<Fixtures>({
  context: async ({}, use) => {
    const ctx = await chromium.launchPersistentContext(PROFILE_DIR, {
      headless: false,
      viewport: null,
      args: ['--disable-blink-features=AutomationControlled'],
      httpCredentials: { username: 'charlietest', password: 'aigen2' },
    });
    await use(ctx);
    await ctx.close();
  },

  page: async ({ context }, use) => {
    const page = context.pages()[0] ?? await context.newPage();
    // Navigate FIRST — Chrome restores its saved window_placement during goto().
    // snapWindowLeft() is called AFTER so the CDP call wins over Chrome's restore.
    await page.goto('https://dev.example.com', { waitUntil: 'domcontentloaded' });
    await snapWindowLeft(context, page);
    await use(page);
  },
});

export { expect } from '@playwright/test';
