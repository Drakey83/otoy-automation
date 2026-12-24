# OTOY Automation

A Windows desktop app that automatically exercises every AI generation model on OTOY
Studio, so the team can tell each day which models are broken.

The site hosts roughly 1,100 models — text-to-image, image-to-video, video-to-video,
text-to-audio, 3D mesh, lipsync, upscalers — each with its own form and its own required
inputs. Checking them by hand is impossible. The app drives a real Chrome browser through
the site: picks a model, fills every field with something valid, uploads whatever media
that model needs, presses Create, and records whether the generation actually succeeded.
The result is a pass/fail picture of the whole catalogue, posted to Slack.

![The dashboard: every queued model as a card, with run totals across the top](docs/screenshots/dashboard-dark.png)

## Features

- **Scans the site into a catalogue.** Discovery opens every model page and records its controls,
  required fields, help text and input schema, so the app knows what each form needs.
- **Fills any form without per-model scripting.** Prompts, sliders, dropdowns and toggles are
  randomized within the limits the form states; secondary text boxes are filled by what their
  label says they are (lyrics, tags, a negative prompt, a size).
- **Supplies the right media.** Models that need an image, video, audio clip, mask or mesh get
  one from local pools or hosted files, measured and trimmed to the model's limits with ffmpeg.
- **Confirms the real outcome.** Pressing Create is not success. A second, hidden browser watches
  Usage History and only records a pass or fail after seeing the same result twice.
- **Retries and learns.** A model gets three attempts. When the site rejects a value and says
  why, the limit is saved and respected on the next run.
- **Optionally tests the Edit form too.** A second pass re-runs every confirmed success through
  its Edit form.
- **Works across environments.** Each environment keeps its own catalogue, costs and learned
  hints, and one sign-in is shared between the run browser and the scan browser.
- **Runs unattended.** Schedules are registered with Windows Task Scheduler and run with the app
  closed.
- **Reports to Slack.** One end-of-run report with what passed, what failed and why.
- **Estimates cost before it spends.** Each card shows the model's expected credits, and the run
  button shows the queue size.
- **Answers questions about a run.** The Claude tab reads the run log and catalogue and answers
  in plain words; it cannot change anything.
- **Ships as a desktop app.** A Tauri window around a React dashboard, with a tray icon, light
  and dark themes, and an NSIS installer that bundles Python and the browsers.

## A look around

**Dashboard.** The run queue as a grid of cards, one per model, each showing its type, its
estimated credit cost and its live status. Totals for started, confirmed, failed and remaining sit
across the top; quick groups, environments, the schedule calendar and the Slack switch sit down
the left.

| Dark | Light |
| --- | --- |
| ![Dashboard, dark theme](docs/screenshots/dashboard-dark.png) | ![Dashboard, light theme](docs/screenshots/dashboard-light.png) |

**Catalog.** Every model the scan found on the active environment, searchable and filterable by
type (T2I, I2I, T2V, I2V, V2V, I23D, T2A, A2A). Click a card to put it in the run queue.

| Dark | Light |
| --- | --- |
| ![Catalog, dark theme](docs/screenshots/catalog-dark.png) | ![Catalog, light theme](docs/screenshots/catalog-light.png) |

**Adding models, scheduling, and asking about a run.**

| Add models to the queue | Scheduled runs | Ask Claude |
| --- | --- | --- |
| ![Add-models panel with search and type filters](docs/screenshots/add-models.png) | ![Schedule calendar](docs/screenshots/schedule.png) | ![Assistant tab with suggested questions](docs/screenshots/claude-tab.png) |

## How it works

```mermaid
flowchart LR
    UI["Dashboard<br/>React + Tauri"] <--> S["server.py<br/>local API on :8765"]
    S --> D["discover_models.py<br/>scan the site"]
    D --> C[("Catalogue<br/>JSON on disk")]
    S --> E["otoy_automation.py<br/>+ 33 oa_* modules"]
    C --> E
    E -->|"pick model, fill form,<br/>upload media, press Create"| B["Chrome<br/>via Playwright"]
    E --> W["Hidden watcher<br/>reads Usage History"]
    W -->|"pass / fail, seen twice"| L[("Run log")]
    L --> UI
    L --> K["Slack report"]
```

For each model in the queue the engine opens the model's category page, selects the model, fills
the prompt and every other field, checks that nothing required is empty, and presses Create. It
does not wait for the result: it moves to the next model as long as the account is under the
site's concurrent-job limit. The watcher confirms each generation separately, matching jobs by
name, category and timestamp.

**Success is checked twice.** A model is marked **started (1 of 2)** once the job is confirmed submitted, and
**confirmed (2 of 2)** only once a background watcher sees it finish on the site's own
history page. That is why the Status Key reads the way it does. A job that submits fine but
fails during generation is caught by the second stage rather than being reported a success.

## It learns as it goes

When the site turns a submission down, it usually says why. The app reads that message, works out
which field it is about, puts in a valid value and tries again:

| The site says | The app does |
| --- | --- |
| "must be between 81 and 129" | Picks a value in range and remembers the range for next time |
| "please choose WebP or PNG" | Picks one of the formats the site listed |
| That voice or style isn't available | Picks from the valid set in the message |
| The spoken text is too short for the video | Lengthens the text or shortens the video |
| That file type isn't accepted | Tries another format and remembers what the model takes |

It only corrects its own input. When a model is broken on the site's side, the failure is reported.

## Scheduled runs and reports

Pick a day on the calendar, an environment and a set of models. Windows Task Scheduler starts the
run even when the app is closed, then the app posts one Slack report and puts everything back the
way it was. Overlapping runs wait their turn.

| Report color | Meaning |
| --- | --- |
| Green | Every model in the run succeeded |
| Red | At least one model failed, or the run crashed |
| Grey | Stopped, cancelled or nothing to run |

## Getting started

You need Windows, Python 3.12, Node 22 or newer, and [ffmpeg](https://ffmpeg.org) on your PATH.

```text
pip install -r requirements.txt
python -m playwright install chromium
cd frontend && npm install && cd ..
build.bat
run.bat
```

1. **Point it at a site.** The addresses in this repository are `example.com` placeholders. Set
   yours from the arrow beside each environment on the dashboard.
2. **Scan the site.** Open the Catalog and choose **Update New Models** to build your model list.
   A first full scan can take a few hours.
3. **Add input media.** Put sample images, video and audio in `media_upload/` for models that need
   an input file. [PACKAGING.md](PACKAGING.md) lists the folders.
4. **Start a run.** Press **Start Run** and sign in when the browser opens. Your session is kept on
   your machine.

`build_shell.bat` builds the native desktop window and needs [Rust](https://rustup.rs). Without it,
the same interface opens in your browser.

## Built with

| Part | Technology |
| --- | --- |
| Engine and scans | Python, Playwright |
| Local server | Python standard library, JSON API |
| Interface | React 19, TypeScript, Tailwind CSS v4 |
| Desktop window | Tauri, Rust |
| Installer | NSIS |

## Learn more

- [How the engine works](AUTOMATION_BLUEPRINT.md)
- [The local API](API.md)
- [The interface](frontend/README.md)
- [Building the installer](PACKAGING.md)
