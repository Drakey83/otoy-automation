# The HTTP API

**Generated from `server.py` — do not hand-edit.** `tests/test_api_reference.py` rebuilds
this file and fails if it differs, so a route added, renamed or removed shows up here as a
failing test rather than as a document that quietly stops being true. Regenerate with:

```text
python -X utf8 tests/test_api_reference.py --write
```

Everything is served on `http://localhost:8765` by default. `OTOY_PORT` and
`OTOY_BASE_DIR` override the port and the data directory; nothing sets them in normal
operation — they exist so a test can start a real server on a spare port against copies of
the data rather than the live files.

**Under `/api`, every answer is JSON**, including errors, which are `{"error": "…"}` — with
two exceptions the tables mark: `/api/failure-writeup` answers a `text/plain` attachment and
`/api/claude-chat-stream` a `text/event-stream`.
A malformed request body is a **400**; an unknown `/api` route is a **404**; a genuine
server-side failure is a **500**. Success is **200** with the shape each route's row
describes; `/api/status` and the other read routes answer an object, never a bare list.

**`/api/status` is not a pure read.** It reads and deletes `discovery_result.json` and
`sync_result.json` in one step (the server's `_result_lock` guards exactly that), so a second
poller sees a scan's result at most once; the interface latches what it saw.

**Outside `/api` it is not JSON.** Anything the tables below do not name falls through to
static file serving, and a miss there is Python's own **HTML** 404 page. Code that talks to
this server should not assume it can parse every response body it gets.

**There is no authentication, and that is safe only because of where it listens.** The
server binds `127.0.0.1` explicitly, so nothing off this machine can reach it. Change that
bind address and every route above becomes open to the network — there is no second line
of defence behind it.

**CORS.** `OPTIONS` on any path answers 200 with `GET, POST, OPTIONS` and echoes an allowed
origin — the app itself on 8765 and the Vite dev server on 5173. That is what lets `npm run
dev` talk to a normally-started app.

Every route below is exercised by `tests/test_every_endpoint_answers.py`, which starts a
real server rather than importing one — with ONE exception, stated there rather than
hidden: `/api/open-recordings-folder` is only asserted to exist, because calling it would
open a file-manager window on whoever is running the tests.

## GET

| Route | What it answers | Shape |
|-------|-----------------|-------|
| `/api/model-catalog` | Return the catalog for the ACTIVE environment — what the React app's useModels.ts actually needs to render Catalog/Dashboard. | — |
| `/api/all-models` | Return ALL models (active and inactive) from models_discovered.json. | `models` |
| `/api/status` | Whether anything is running right now — a run, a discovery scan, a sync, the edit round — plus the flags the interface uses to decide what to enable. | `discovery_running`, `automation_running`, `automation_draining`, `sync_running`, `credentials_refused`, `discovery_result`, `sync_result`, `tray_hidden` |
| `/api/get-ui-prefs` | Arbitrary small UI preferences (e.g. default output view), stored separately from dashboard_prefs.json so they survive window-bounds writes. | — |
| `/api/environments` | GET: the full environment config (labels/URLs/is_master) plus which one is currently active — everything the environment selector UI needs to render its 3 buttons and prefill the Edit-URL fields. | `environments`, `active`, `order`, `has_credentials` |
| `/api/scan-progress` | GET: live progress for whichever of the 4 scan triggers (env switch, Update New Models, Update All Models, Sync Popular & Favorites) is currently running — powers the bottom ScanProgressBar on both Dashboard and Catalog. | `active` |
| `/api/claude-conversations` | GET — the list of saved conversations, or one conversation's turns with ?id=. | `conversations`, `id`, `turns` |
| `/api/failure-writeup` | The newest end-of-run failure write-up, as a plain text file to save or read. | — |
| `/api/model-costs` | {model_name: {estimated, measured_at}} — the CURRENTLY ACTIVE environment's cost cache, read fresh from disk (no in-memory staleness) for the pre-run cost estimate. | — |
| `/api/source-counts` | GET /api/source-counts?env=<key> — how many models each schedule source would run IN THAT ENVIRONMENT. | `env`, `scanned`, `counts` |
| `/api/env-models` | GET /api/env-models?env=<key> — the model LIST for that environment, trimmed. | `env`, `scanned`, `models` |
| `/api/schedules` | GET: this machine's scheduled runs + whether Slack is set up. | `schedules`, `slack`, `report_hosting`, `claude` |

## POST

The **Body** column says what happens when the request has none: *required* answers 400,
*optional* proceeds with defaults. The distinction is not cosmetic — `/api/save-models`
takes the set of active models from the body, so treating an absent body as `{}` would
deactivate the whole catalogue.

| Route | Body | Keys it reads | What it does |
|-------|------|---------------|--------------|
| `/api/save-models` | required | `active`, `order` | Set exactly which models are active, from `{"active": [names]}`. |
| `/api/delete-model` | required | `name` | Delete one model everywhere — see _delete_names_everywhere. |
| `/api/delete-models` | required | `names` | Delete a batch of models everywhere — see _delete_names_everywhere. |
| `/api/toggle-model` | required | `active`, `name`, `order` | Set a single model's active flag without touching any other model. |
| `/api/claude-command` | required | `text` | Turn one plain-English sentence into one queue action, and apply it. |
| `/api/run-discovery` | none | — | Scan the site for models not already in the catalogue — "Update New Models". |
| `/api/run-discovery-full` | none | — | Re-scan every category from scratch — "Update All Models". |
| `/api/run-automation` | optional | `editRound` | Start a run of the active queue. |
| `/api/run-edit-test` | optional | `models` | Phase 2 (edit-verification) on demand: POST {models: [name, ...]}. |
| `/api/minimize-tray` | none | — | Drop the tray-minimize signal file. |
| `/api/flash-taskbar` | none | — | Drop the flash-taskbar signal file, so the desktop shell lights this app's taskbar button. |
| `/api/claude-test` | none | — | Ask Claude one trivial question now, and answer with the refreshed status. |
| `/api/claude-sign-in` | none | — | Open a terminal already running `claude`, for the case where it really is the sign-in. |
| `/api/open-recordings-folder` | none | — | Show this run's screen recordings in the file manager. |
| `/api/open-url` | optional | `url` | Open a URL in the user's real default browser. |
| `/api/open-generation` | optional | `edit`, `generation_id`, `search`, `thumb`, `url` | Open a result IN OUR OWN BROWSER, with the generation already open on screen. |
| `/api/prewarm-viewer` | none | — | Start the result viewer ahead of the first click, hidden, with the site loaded. |
| `/api/sync-popular-favorites` | none | — | Refresh which models the site currently marks popular, and which this account has favourited. |
| `/api/cancel-automation` | none | — | Ask whichever job owns `flag_name` to stop, and MAKE it stop if asking doesn't work. |
| `/api/cancel-discovery` | none | — | Cancel a running discovery / Update New / Update All / environment- switch scan. |
| `/api/cancel-sync` | none | — | Ask whichever job owns `flag_name` to stop, and MAKE it stop if asking doesn't work. |
| `/api/my-favorites` | required | the whole body | Replace this machine's starred-model list with the array in the body. |
| `/api/clear-run-log` | none | — | Delete run_log.json so the dashboard resets to show the current queue. |
| `/api/reorder-models` | required | `order` | Reorder active models in models_discovered.json to match the drag-drop sequence. |
| `/api/reclassify-profiles` | none | — | Re-run the profile classifier on every model in the ACTIVE environment's catalog. |
| `/api/save-ui-prefs` | required | the whole body | Merge posted keys into ui_prefs.json (read-merge-write) rather than overwriting the whole file, so unrelated prefs added later don't clobber each other. |
| `/api/switch-environment` | required | `env`, `scan` | Switch the active environment, then trigger its reconcile scan by reusing the EXACT SAME launch path as the 'Update New Models' button — discover_models.py is fully environment-aware (reads the activeEnvironment we just set) and runs the Dev-as-master reconcile automatically. |
| `/api/set-environment-url` | required | `env`, `url` | POST {env, url} — the 'Edit URL' control. |
| `/api/save-credentials` | required | `password`, `username` | POST {username, password} — save the dev HTTP Basic Auth login to THIS user's own credentials.json. |
| `/api/save-schedule` | required | `id` | POST a single schedule object — upserts by `id` (same id = edit in place, new id = append). |
| `/api/delete-schedule` | required | `id` | POST {id} — remove one schedule. |
| `/api/clear-schedules` | none | — | Remove EVERY schedule, and every Windows task behind them. |
| `/api/save-slack-config` | required | `bot_token`, `channel_id` | POST {bot_token, channel_id} — save THIS machine's own Slack credentials (see slack_notify.py: per-user by design, never bundled). |
| `/api/save-report-hosting` | required | `github_token`, `repo` | POST {github_token, repo} — save THIS machine's report-hosting credentials. |
| `/api/claude-conversation` | optional | `action`, `id`, `title` | POST {action: 'new' \| 'rename' \| 'delete' \| 'clear', id, title} — the saved conversations. |
| `/api/claude-chat` | required | `history`, `message` | POST {message, history} — ask Claude a question about this app, and answer it. |
| `/api/claude-chat-stream` | required | `conversation_id`, `history`, `message` | POST {message, history} — the same answer, written out as it arrives. |
| `/api/save-claude-config` | required | `api_key` | POST {api_key} — save THIS machine's own Anthropic key. |
| `/api/test-slack` | optional | `bot_token`, `channel_id` | POST — send a real test message so the user gets immediate proof their token/channel work, instead of finding out days later when a scheduled run's report silently never arrived. |

## Not under `/api`

| Route | What it answers |
|-------|-----------------|
| `/` | Redirects to `/_ui/index.html`, the React interface. |
| `/run_log.json` | The live run log, with an ETag and gzip. A **404** here is normal: it means no run has happened yet, and the interface reads it that way. |
| anything else | Served as a static file from the app directory. |
