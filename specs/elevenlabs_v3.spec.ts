import { test, expect } from '@playwright/test';

test.describe('ElevenLabs Eleven v3', () => {
  test('should fill DialogueBlock and enable Create button', async ({ page }) => {
    await page.goto('/text-to-audio');

    // Select the model
    const modelBtn = page.locator('button[aria-label*="Selected model"]').first();
    await modelBtn.waitFor({ state: 'visible', timeout: 15000 });
    await modelBtn.click();

    const search = page.locator('[role="dialog"] input[placeholder*="Search"]');
    await search.waitFor({ state: 'visible', timeout: 8000 });
    await search.fill('ElevenLabs - Eleven v3');
    await page.waitForTimeout(500);

    const modelCard = page.getByText('ElevenLabs - Eleven v3').first();
    await modelCard.click();
    await page.waitForTimeout(1000);

    // Find and click the DialogueBlock #1 button
    const dialogueBtn = page.getByRole('button', { name: /DialogueBlock/i }).first();
    await dialogueBtn.waitFor({ state: 'visible', timeout: 8000 });
    await dialogueBtn.click();
    await page.waitForTimeout(800);

    // Take a snapshot to see what appeared after clicking
    // The healer will inspect this to find the correct textarea
    const textareas = page.locator('textarea:visible');
    const count = await textareas.count();
    console.log(`Visible textareas after DialogueBlock click: ${count}`);

    // Fill the last visible textarea (the dialogue block's input)
    expect(count).toBeGreaterThan(0);
    await textareas.last().fill('The weather outside looks absolutely beautiful today.');
    await page.waitForTimeout(500);

    // Create button should now be enabled
    const createBtn = page.getByRole('button', { name: /Create|Generate/i }).last();
    await expect(createBtn).toBeEnabled({ timeout: 5000 });
  });
});
