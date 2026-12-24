import { chromium } from '@playwright/test';
import path from 'path';

// Same dedicated profile the test fixtures use — completely separate from
// browser_profile (used by the main Python automation and the MCP server).
const PROFILE_DIR = path.resolve(__dirname, '..', 'browser_profile');

export default async function globalSetup() {
  console.log('\n──────────────────────────────────────────────');
  console.log('  Global setup: checking OTOY Studio session');
  console.log('  Profile: browser_profile');
  console.log('──────────────────────────────────────────────\n');

  const browser = await chromium.launchPersistentContext(PROFILE_DIR, {
    headless: false,
    viewport: null,
    args: ['--disable-blink-features=AutomationControlled'],
    httpCredentials: { username: 'charlietest', password: 'aigen2' },
  });

  const page = browser.pages()[0] || await browser.newPage();

  // Navigate FIRST — Chrome restores its saved window_placement during goto().
  // The CDP snap below must happen AFTER so it overrides Chrome's own restore.
  await page.goto('https://dev.example.com', { waitUntil: 'domcontentloaded' });

  // Snap window to left half via CDP (post-navigation — wins over Chrome restore)
  try {
    const session = await browser.newCDPSession(page);
    const { windowId } = await session.send('Browser.getWindowForTarget');
    const sc = await page.evaluate(() => ({ aw: screen.availWidth, ah: screen.availHeight }));
    await session.send('Browser.setWindowBounds', {
      windowId,
      bounds: { left: 0, top: 0, width: Math.floor(sc.aw / 2), height: sc.ah, windowState: 'normal' },
    });
  } catch (_) {}

  // Poll for login — waits up to 5 minutes
  const TIMEOUT_MS = 5 * 60 * 1000;
  const POLL_MS = 3000;
  const start = Date.now();
  let loggedIn = false;

  while (Date.now() - start < TIMEOUT_MS) {
    const credits = await page.locator('button[aria-label*="credits available"]').count();
    if (credits > 0) { loggedIn = true; break; }
    console.log('  ⚠️  Not logged in — please log in to OTOY Studio in the browser window.');
    console.log('  Tests will resume automatically once you are logged in.\n');
    await page.waitForTimeout(POLL_MS);
  }

  if (!loggedIn) {
    await browser.close();
    throw new Error('Login timeout: did not log in within 5 minutes.');
  }

  const creditsLabel = await page.locator('button[aria-label*="credits available"]').getAttribute('aria-label');
  console.log(`  ✅ Logged in to OTOY Studio. ${creditsLabel}`);
  console.log('  Starting tests...\n');

  await browser.close();
}
