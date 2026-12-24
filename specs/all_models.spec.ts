import { test, expect } from './fixtures';
import path from 'path';

// ── Local test assets — resolved relative to this spec so the project is
// portable across machines/checkouts (specs/ lives one level below root) ──────
const ROOT = path.join(__dirname, '..');
const BASE = path.join(ROOT, 'media_upload');
const IMG  = path.join(BASE, 'images', '1.png');
const VID  = path.join(BASE, 'videos', '1.mp4');
const AUD  = path.join(BASE, 'audio',  '1.mp3');
const DRAGON_FRONT = path.join(ROOT, 'reference_images', 'dragon', 'front.jpg');

// ── Helpers ───────────────────────────────────────────────────────────────────

async function ensureLoggedIn(page: any) {
  // Verify session is active — if expired mid-run, pause up to 3 minutes.
  const creditsBtn = page.locator('button[aria-label*="credits available"]');
  const isLoggedIn = await creditsBtn.count() > 0;
  if (!isLoggedIn) {
    console.log('\n  ⚠️  Session lost — please log back in to OTOY Studio in the browser window.');
    console.log('  Tests will resume automatically once you are logged in.\n');
    await creditsBtn.waitFor({ state: 'visible', timeout: 180000 });
    console.log('  ✅ Logged in, resuming.\n');
  }
}

// Fire before every test — catches session loss even before selectModel runs.
test.beforeEach(async ({ page }) => {
  await ensureLoggedIn(page);
});

async function selectModel(page: any, modelName: string) {
  await ensureLoggedIn(page);
  const modelBtn = page.locator('button[aria-label*="Selected model"]').first();
  await modelBtn.waitFor({ state: 'visible', timeout: 15000 });
  await modelBtn.click();
  const search = page.locator('[role="dialog"] input[placeholder*="Search"]');
  await search.waitFor({ state: 'visible', timeout: 8000 });
  await search.fill(modelName);
  await page.waitForTimeout(800);
  // Scope to inside the dialog — the model name also appears in the history panel
  // behind the backdrop and would intercept clicks if not scoped.
  const card = page.locator('[role="dialog"]').getByText(modelName, { exact: true }).first();
  await card.waitFor({ state: 'visible', timeout: 8000 });
  await card.click();
  await page.waitForTimeout(1000);
}

async function fillPrompt(page: any) {
  const ta = page.locator('textarea[placeholder*="prompt"], textarea[placeholder*="Prompt"]').first();
  if (await ta.count() > 0) {
    await ta.fill('A beautiful mountain landscape at sunset with golden light reflecting off a still lake');
  }
}

async function clickCreate(page: any) {
  const btn = page.getByRole('button', { name: /^(Create|Generate)$/i }).last();
  await expect(btn).toBeEnabled({ timeout: 10000 });
  await btn.click();
}

// Upload via the hidden file input — bypasses the platform browser dialog entirely.
// The React input is hidden; Playwright's setInputFiles works without clicking it.
async function uploadImage(page: any, filePath = IMG, nth = 0) {
  // Click the upload zone to expose the file input (some models need this)
  const dropzone = page.locator('[class*="upload"], [class*="drop"]').nth(nth);
  if (await dropzone.count() > 0) await dropzone.click({ trial: true }).catch(() => {});

  const input = page.locator('input[type="file"]').nth(nth);
  await input.waitFor({ state: 'attached', timeout: 8000 });
  await input.setInputFiles(filePath);
  await page.waitForTimeout(600);

  // Dismiss "Edit Uploaded File" modal if it appears
  const ok = page.locator('[role="dialog"] button').filter({ hasText: /^(OK|Ok)$/ }).first();
  if (await ok.count() > 0) { await ok.click(); await page.waitForTimeout(400); }
}

async function uploadVideo(page: any, filePath = VID, nth = 0) {
  const input = page.locator('input[type="file"]').nth(nth);
  await input.waitFor({ state: 'attached', timeout: 8000 });
  await input.setInputFiles(filePath);
  await page.waitForTimeout(600);
  const ok = page.locator('[role="dialog"] button').filter({ hasText: /^(OK|Ok)$/ }).first();
  if (await ok.count() > 0) { await ok.click(); await page.waitForTimeout(400); }
}

async function uploadAudio(page: any, filePath = AUD, nth = 0) {
  const input = page.locator('input[type="file"]').nth(nth);
  await input.waitFor({ state: 'attached', timeout: 8000 });
  await input.setInputFiles(filePath);
  await page.waitForTimeout(600);
}

// ──────────────────────────────────────────────────────────────────────────────
// T2I — text only, no upload needed
// ──────────────────────────────────────────────────────────────────────────────

test('FLUX.2 - (LoRA) HDR Style — T2I', async ({ page }) => {
  await page.goto('/text-to-image');
  await selectModel(page, 'FLUX.2 - (LoRA) HDR Style');
  await fillPrompt(page);
  await clickCreate(page);
});

test('FLUX.2 [Pro] — T2I', async ({ page }) => {
  await page.goto('/text-to-image');
  await selectModel(page, 'FLUX.2 [Pro]');
  await fillPrompt(page);
  await clickCreate(page);
});

// ──────────────────────────────────────────────────────────────────────────────
// I2I — image upload required
// ──────────────────────────────────────────────────────────────────────────────

test('FLUX [Dev] Redux — I2I', async ({ page }) => {
  await page.goto('/image-to-image');
  await selectModel(page, 'FLUX [Dev] Redux');
  await uploadImage(page);
  await fillPrompt(page);
  await clickCreate(page);
});

test('Bria (Background removal) — I2I', async ({ page }) => {
  await page.goto('/image-to-image');
  await selectModel(page, 'Bria (Background removal)');
  await uploadImage(page);
  await clickCreate(page);
});

// ──────────────────────────────────────────────────────────────────────────────
// T2V — text only
// ──────────────────────────────────────────────────────────────────────────────

test('Bytedance - Seedance v1 [Pro] — T2V', async ({ page }) => {
  await page.goto('/text-to-video');
  await selectModel(page, 'Bytedance - Seedance v1 [Pro]');
  await fillPrompt(page);
  await clickCreate(page);
});

test('Kling Video v3 [Standard] — T2V', async ({ page }) => {
  await page.goto('/text-to-video');
  await selectModel(page, 'Kling Video v3 [Standard]');
  await fillPrompt(page);
  await clickCreate(page);
});

// ──────────────────────────────────────────────────────────────────────────────
// I2V — image upload required
// ──────────────────────────────────────────────────────────────────────────────

test('Bytedance Seedance 2.0 Reference To Video — I2V', async ({ page }) => {
  await page.goto('/image-to-video');
  await selectModel(page, 'Bytedance Seedance 2.0 Reference To Video');
  await uploadImage(page);
  await fillPrompt(page);
  await clickCreate(page);
});

test('Kling Video v2.5 [Pro] Turbo — I2V', async ({ page }) => {
  await page.goto('/image-to-video');
  await selectModel(page, 'Kling Video v2.5 [Pro] Turbo');
  await uploadImage(page);
  await fillPrompt(page);
  await clickCreate(page);
});

// ──────────────────────────────────────────────────────────────────────────────
// V2V — video upload required
// ──────────────────────────────────────────────────────────────────────────────

test('Wan v2.2 - Vace Fun : A14B (Pose) — V2V', async ({ page }) => {
  await page.goto('/video-to-video');
  await selectModel(page, 'Wan v2.2 - Vace Fun : A14B (Pose)');
  await uploadVideo(page);               // slot 0: video
  await uploadImage(page, IMG, 1);       // slot 1: pose image
  await fillPrompt(page);
  await clickCreate(page);
});

test('BiRefNet v2 — V2V', async ({ page }) => {
  await page.goto('/video-to-video');
  await selectModel(page, 'BiRefNet v2');
  await uploadVideo(page);
  await clickCreate(page);
});

// ──────────────────────────────────────────────────────────────────────────────
// I23D — image upload required
// ──────────────────────────────────────────────────────────────────────────────

test('Meshy v5 (Multi) — I23D', async ({ page }) => {
  await page.goto('/image-to-3d');
  await selectModel(page, 'Meshy v5 (Multi)');
  await uploadImage(page, IMG, 0);
  await uploadImage(page, IMG, 1);
  await clickCreate(page);
});

test('Hunyuan3d v2 (Multi-view) — I23D', async ({ page }) => {
  await page.goto('/image-to-3d');
  await selectModel(page, 'Hunyuan3d v2 (Multi-view)');
  const fileInputs = page.locator('input[type="file"]');
  await fileInputs.first().waitFor({ state: 'attached', timeout: 8000 });
  const count = await fileInputs.count();
  for (let i = 0; i < count && i < 4; i++) {
    await fileInputs.nth(i).setInputFiles(DRAGON_FRONT);
    await page.waitForTimeout(400);
    const ok = page.locator('[role="dialog"] button').filter({ hasText: /^(OK|Ok)$/ }).first();
    if (await ok.count() > 0) { await ok.click(); await page.waitForTimeout(400); }
  }
  await clickCreate(page);
});

// ──────────────────────────────────────────────────────────────────────────────
// T2A — text only (special DialogueBlock UI for Eleven v3)
// ──────────────────────────────────────────────────────────────────────────────

test('ElevenLabs - Eleven v3 — T2A', async ({ page }) => {
  await page.goto('/text-to-audio');
  await selectModel(page, 'ElevenLabs - Eleven v3');

  // DialogueBlock #1 is PRE-LOADED on model select — do NOT click its header,
  // that collapses the block. Both TEXT and VOICE must be filled to enable Create.
  const textField = page.locator('textarea[placeholder="Enter text here"]');
  await textField.waitFor({ state: 'visible', timeout: 8000 });
  // pressSequentially (not fill) — fill() doesn't fire React onChange so the server
  // receives empty Inputs and rejects with "Missing value for field Inputs".
  await textField.click();
  await textField.pressSequentially('Hello, this is a test of ElevenLabs Eleven v3.', { delay: 5 });

  const voiceField = page.locator('textarea[placeholder="Aria"]');
  if (await voiceField.count() > 0) {
    if (!await voiceField.inputValue()) await voiceField.fill('Aria');
  }

  await clickCreate(page);
});

test('Dia TTS — T2A', async ({ page }) => {
  await page.goto('/text-to-audio');
  await selectModel(page, 'Dia TTS');
  await fillPrompt(page);
  await clickCreate(page);
});

// ──────────────────────────────────────────────────────────────────────────────
// A2A — audio upload required
// ──────────────────────────────────────────────────────────────────────────────

test('ElevenLabs - Voice Changer — A2A', async ({ page }) => {
  await page.goto('/audio-to-audio');
  await selectModel(page, 'ElevenLabs - Voice Changer');
  await uploadAudio(page);
  await clickCreate(page);
});

test('ElevenLabs - Dubbing — A2A', async ({ page }) => {
  await page.goto('/audio-to-audio');
  await selectModel(page, 'ElevenLabs - Dubbing');
  await fillPrompt(page);
  await uploadAudio(page, AUD, 0);   // slot 0: audio file
  await uploadVideo(page, VID, 1);   // slot 1: video file (required by Dubbing)
  // Target Lang is required — pressSequentially (not fill) triggers React onChange correctly
  const targetLang = page.getByRole('textbox', { name: 'es' }).first();
  await targetLang.waitFor({ state: 'visible', timeout: 5000 });
  await targetLang.pressSequentially('es', { delay: 50 });
  await page.waitForTimeout(500);
  await clickCreate(page);
});
