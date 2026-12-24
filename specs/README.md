# specs/ — the second test harness

**This is not the main suite.** The main suite is Python, lives in `tests/`, is run by
`tests/run_all.py`, and gates every commit. Nothing in this folder does.

These are Playwright TypeScript specs for exploring the live site by hand — working out how a
model's form behaves before teaching the engine about it. They are kept because that exploration
is genuinely useful and rewriting the harness each time was worse.

## Running them

```text
npm install          :: once, at the repo root
npm test             :: headed (playwright.config.ts sets headless: false)
npm run test:heal    :: headed, so you can watch
```

Configured by `playwright.config.ts` at the repo root, not here.

## Before you run them

Three things, each of which has cost time:

1. **They hit a real environment.** `baseURL` is `https://dev.example.com` and the requests are
   real. Dev has unlimited credits; that is the only reason this is casual. Do not point them at
   Beta-Prod or Prod.
2. **They share `browser_profile/` with the app.** Workers are pinned to 1 for that reason, and
   the same rule applies as for the Python browser suites: **not while the app is open**, or they
   fight over one signed-in session and both lose.
3. **They need a signed-in session.** Credentials come from the gitignored `credentials.json`, or
   from `OTOY_BASIC_AUTH_USER` / `OTOY_BASIC_AUTH_PASS`. Never put them in a committed file —
   `playwright.config.ts` is source.

## What is here

| File | What it is |
|---|---|
| `all_models.spec.ts` | Walks the catalogue on the site |
| `elevenlabs_v3.spec.ts` | One model's form, as a worked example of the shape these take |
| `seed.spec.ts` | Sign-in / session seeding |
| `fixtures.ts` | Shared setup |
| `global-setup.ts` | Runs once before the specs |

If you are looking for the suite that proves the app works, it is `tests/`.
