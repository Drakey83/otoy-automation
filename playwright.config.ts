import { defineConfig } from '@playwright/test';
import fs from 'fs';
import path from 'path';

// HTTP Basic Auth credentials — read from the gitignored credentials.json
// (same file server.py/otoy_automation.py use), overridable via env vars.
// Never hardcode credentials here: this file is committed source.
function loadCredentials(): { username: string; password: string } | undefined {
  const user = process.env.OTOY_BASIC_AUTH_USER;
  const pass = process.env.OTOY_BASIC_AUTH_PASS;
  if (user && pass) return { username: user, password: pass };
  try {
    const raw = JSON.parse(
      fs.readFileSync(path.join(__dirname, 'credentials.json'), 'utf-8')
    );
    if (raw.basic_auth_username && raw.basic_auth_username !== 'YOUR_USERNAME_HERE') {
      return { username: raw.basic_auth_username, password: raw.basic_auth_password };
    }
  } catch { /* no credentials file — fall through to undefined */ }
  return undefined;
}

export default defineConfig({
  testDir: './specs',
  timeout: 90000,
  workers: 1,             // must be serial — all tests share browser_profile
  globalSetup: './specs/global-setup',
  outputDir: './test-results',
  use: {
    baseURL: 'https://dev.example.com',
    httpCredentials: loadCredentials(),
    headless: false,
  },
});
