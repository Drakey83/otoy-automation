"""The run log, and everything the dashboard reads out of it.

One object holds the state of a run — which models are queued, what each one did, how long it
took, what it cost, and a link to its result. It writes run_log.json after every change, and
the interface polls that file. There is no live connection between the two; the file IS the
protocol.

WHY THE WRITES ARE CAREFUL. The interface reads this file while the run writes it, so a
half-written file is a dashboard showing nonsense. And a run that dies must leave a log that
still describes what happened up to that point, because on the next start the app decides what
to show from exactly this.

Also here: fetching the thumbnail for a finished generation, which is slow, best-effort, and
deliberately runs AFTER the results are final so a stuck preview can never delay a report.
"""
import asyncio
import atexit as _atexit
import csv
import io as _io
import json
import os as _os
import re
import shutil as _shutil

import oa_tools as _tools
import struct as _struct
import time
from datetime import datetime

import environment_config as _env_cfg
from oa_navigation import start_crash_watchdog
from oa_current_model import last_uploaded_image
from oa_cancel import _stop_requested, _sleep_unless_stopped
from oa_model_knowledge import BASE_URL, load_model_costs
from oa_phase import PHASE
import urllib.parse as _up


DASHBOARD_LOG_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "run_log.json")

# The engine's own one-paragraph write-up of the run just finished, beside the run log.
RUN_DIGEST_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                "run_digest_last.txt")


def read_run_digest():
    """That paragraph, or None. Never raises.

    ONE COPY, IN THE MODULE THAT OWNS THE PATH. This was written out twice — once in the engine
    and once in the scheduled-run script — and the two copies did not even agree on how to find
    the file: one derived the directory from DASHBOARD_LOG_FILE, the other from its own
    __file__, which ignores the base-directory override every other reader honours. Both copies
    also sat BELOW their own `if __name__ == "__main__":` block, so neither existed when the
    run that needed them called for one, and three Slack reports died on

        NameError: name '_read_run_digest' is not defined

    A helper two scripts both need belongs under both of them, not written twice above neither.
    """
    try:
        text = _io.open(RUN_DIGEST_FILE, encoding="utf-8").read().strip()
        return text or None
    except Exception:
        return None


# The parsed catalogue, keyed by the file it came from and that file's timestamp.
#
# load_models() is called once per model in the main loop — deliberately, so a live reorder or
# a newly-queued model is picked up mid-run. What was not deliberate is that it re-read and
# re-parsed a 4 MB JSON file every time, twice per model in practice (the "Source: … 1147
# total, 67 active" line appears twice per model in the log). That is pure dead time BETWEEN
# models, when the browser is sitting there doing nothing — which is exactly what it looks
# like from outside.
#
# Keyed on the file's modification time, so the live-reorder behaviour is untouched: the moment
# the file changes, the next call re-reads it. Nothing else can go stale, because nothing else
# writes that file.
# MOVED DOWN to environment_config, and kept here under its own name so nothing that already
# calls it had to change. Four lazy builders parse this same 5.9MB file and only this one could
# reach the cache: oa_dashboard imports oa_model_knowledge, so the other three could not import
# it back without making the module graph a cycle. See environment_config.read_catalog.
_read_catalog = _env_cfg.read_catalog


_FINISHED = ("success", "failed")

# A "failure" that is really OUR browser dying, not the model. A page whose renderer has
# crashed answers every subsequent call this way within milliseconds, so a run that loses its
# page marks whatever it touches next as failed at 0.0s — those models were never tried, and
# a resume that treats them as finished would silently drop them (2026-08-25). Deliberately
# narrow: these strings are Playwright's own words for a dead target, never a site refusal.
_NEVER_REALLY_TRIED = re.compile(
    r"page crashed|target crashed|target closed|browser has been closed|"
    r"browser has been disconnected", re.I)


def is_a_finished_verdict(rec):
    """Did this record really reach a verdict? THE one definition — both halves of resume ask
    it, and they must never disagree: the queue filter and the board seed reading the rule
    differently is how a model could be queued AND carried over as a result (caught by
    tests/test_a_resumed_run_is_one_run.py while this was being written)."""
    return (isinstance(rec, dict) and rec.get("status") in _FINISHED
            and not _NEVER_REALLY_TRIED.search(str(rec.get("error") or "")))


def finished_names_in(run_log_path):
    """The models that already reached a verdict in an interrupted run's run_log.json.

    Anything still 'waiting', 'running' or 'success_pending' when the process died is NOT
    finished: a job that was mid-flight may or may not have completed on the site, and
    re-running it is the honest answer (dev credits are unlimited; a guess is not). Never
    raises — an unreadable file resumes nothing, which is the same as a fresh run.
    """
    try:
        with open(run_log_path, encoding="utf-8") as f:
            data = json.load(f)
        return {name for name, rec in (data.get("results") or {}).items()
                if is_a_finished_verdict(rec)}
    except (OSError, ValueError):
        return set()


def load_models():
    base = _os.path.dirname(_os.path.abspath(__file__))

    # An explicit queue wins over the catalog's active flags. Entries are matched
    # back to the FULL catalog by `name` so each model still carries its real
    # settings/type/url_path — the file only decides WHICH models run, never what
    # is known about them.
    # A NAMED QUEUE FILE THAT DOES NOT EXIST IS A REFUSAL, NOT A FALLBACK. This fell through
    # to the active flags and ran the WHOLE 25-model active queue when a caller passed a path
    # that was never written — measured on 22 August, where an "audio/video verification" of
    # four models silently became a full run. Harmless on dev; on prod that is a credits fire
    # started by a typo. Whoever names a queue means THAT queue.
    if PHASE.queue_file_override and not _os.path.exists(PHASE.queue_file_override):
        print(f"  REFUSING to run: --queue-file names {PHASE.queue_file_override!r} and no such "
              f"file exists. Running the active flags instead would be a different run than the "
              f"one asked for.")
        return None
    if PHASE.queue_file_override and _os.path.exists(PHASE.queue_file_override):
        try:
            with open(PHASE.queue_file_override, encoding="utf-8") as f:
                wanted = json.load(f)
            names = wanted.get("models") if isinstance(wanted, dict) else wanted
            names = [n for n in (names or []) if isinstance(n, str)]
            if names:
                cat = _read_catalog(_env_cfg.models_file_path())
                by_name = {m.get("name"): m for m in cat.get("models", [])}
                picked, missing = [], []
                for n in names:
                    m = by_name.get(n)
                    # A hidden model can't run here either (same rule as the
                    # active-flag path below).
                    if m and not m.get("hidden"):
                        picked.append(m)
                    else:
                        missing.append(n)
                print(f"  Source: queue file {_os.path.basename(PHASE.queue_file_override)} "
                      f"({len(picked)} of {len(names)} resolved)")
                if missing:
                    print(f"  Queue file: {len(missing)} not runnable in this "
                          f"environment (hidden or unknown): {', '.join(missing[:5])}"
                          f"{'…' if len(missing) > 5 else ''}")
                # SAID AGAIN AT THE END, which is the owner's decision (2026-09-02): carry on
                # with whatever is left, and report what was asked for and not found once the
                # run is over. A line at the START of a run is read by nobody — a request for
                # four models became a hundred-and-fifty-four model run and the only warning
                # was in the first screen of output. The names are kept here so the summary
                # can name them; it is the summary the owner actually reads.
                PHASE.queue_file_missing = list(missing)
                if picked:
                    return picked
                print("  Queue file resolved to nothing — falling back to the active flags")
        except Exception as e:
            print(f"  Queue file unreadable ({e}) — falling back to the active flags")
    # Loads the ACTIVE environment's own catalog (dev's models_discovered.json
    # by default; betaprod/prod each get their own reconciled subset file —
    # see environment_config.py). The CSV fallback below is a single shared
    # last-resort, not split per environment.
    discovered_path = _env_cfg.models_file_path()
    csv_path = _os.path.join(base, "models_config.csv")

    # Prefer the active environment's discovered-models file if it exists
    if _os.path.exists(discovered_path):
        data = _read_catalog(discovered_path)
        # A hidden model (not currently live on this environment — see
        # discover_models.py's reconcile) never runs even if it's still
        # flagged active from before it went hidden: the active flag is left
        # untouched so it resumes being queued automatically once the model
        # is live again, but it can't actually run while hidden.
        active = [m for m in data.get("models", []) if m.get("active") and not m.get("hidden")]
        if active and PHASE.resume_from:
            # CONTINUING AN INTERRUPTED RUN: whatever already reached a verdict in the run
            # being resumed is not queued again. Read fresh on every pass, like the flags
            # themselves, so the filter cannot go stale mid-run.
            done = finished_names_in(PHASE.resume_from)
            before = len(active)
            active = [m for m in active if m.get("name") not in done]
            print(f"  Resuming: {before - len(active)} model(s) already finished in the "
                  f"interrupted run are carried over; {len(active)} still to run")
        if active:
            print(f"  Source: {_os.path.basename(discovered_path)} "
                  f"({len(data['models'])} total, {len(active)} active)")
            return active

    # Fall back to the CSV
    if not _os.path.exists(csv_path):
        print("  No active models found and models_config.csv is missing — nothing to run.")
        return []
    models = []
    with open(csv_path, newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            if row['active'].strip().upper() == 'YES':
                models.append(row)
    print("  Source: models_config.csv")
    return models


def _update_run_log_balance(balance, env_key):
    """Safely refresh JUST the balance fields in run_log.json, leaving
    everything else untouched — used by scripts that aren't running a real
    generation (sync_popular_favorites.py's environment-switch chain) so the
    credit widget reflects the CURRENT environment right after a sync,
    instead of staying stale until the next actual run. Read-merge-write,
    atomic replace (same pattern as Dashboard._save_log). Creates a minimal
    valid file if run_log.json doesn't exist yet — the frontend's RunLogData
    fields are all still present, just empty, so nothing crashes reading it."""
    data = {}
    if _os.path.exists(DASHBOARD_LOG_FILE):
        try:
            with open(DASHBOARD_LOG_FILE, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    data.setdefault('start_time', '')
    data.setdefault('end_time', '')
    data.setdefault('results', {})
    data.setdefault('edit_results', {})
    data.setdefault('phase', 'main')
    data.setdefault('log', [])
    data.setdefault('model_list', [])
    data.setdefault('model_types', {})
    data.setdefault('costs', {})
    if data.get('credit_balance_start') is None:
        data['credit_balance_start'] = balance
    data['credit_balance'] = balance
    data['credit_balance_env'] = env_key
    tmp = DASHBOARD_LOG_FILE + '.tmp'
    with open(tmp, 'w', encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    # Same retry-with-backoff as Dashboard._save_log(): os.replace can raise
    # PermissionError on Windows when something else (server.py's static-
    # file handler, antivirus) has run_log.json open at that instant — the
    # lock is virtually always transient. Best-effort overall (this is a
    # freshness nicety, not critical state), so give up quietly after retries
    # rather than raising into the caller's own flow.
    for _attempt in range(6):
        try:
            _os.replace(tmp, DASHBOARD_LOG_FILE)
            return
        except PermissionError:
            if _attempt == 5:
                return
            time.sleep(0.25 * (_attempt + 1))


# ─────────────────────────────────────────────
# DASHBOARD STATE
# ─────────────────────────────────────────────
class Dashboard:
    def __init__(self, models):
        # WHAT MAKES A COALESCED WRITE SAFE. Saves are batched to once a second, so a run that
        # ends a moment after its last status update has something outstanding. Registering the
        # flush here means every normal exit — the run finishing, Cancel, the app closing the
        # process tree — writes it, and the last thing that happened is on disk. A kill -9 is
        # not covered, and never was: the file was mid-rewrite for a slice of every second
        # before this change too.
        self._log_dirty = False
        self._last_log_write = 0.0
        _atexit.register(self.flush_log)
        self.models = models
        self.results = {m['name']: {'status': 'waiting', 'error': None, 'duration': None}
                        for m in models}
        # Where each model's SUBMIT time went, keyed by name — see oa_timing and
        # record_timing() below. Separate from `results` because these are recorded when the
        # generation is SUBMITTED, minutes before the result entry is written.
        self.timings = {}
        # Model type by name, so the preview check can tell a picture model from an audio
        # one. Audio and 3D have nothing to show by nature and must never be flagged.
        self.model_types = {m['name']: (m.get('type') or '') for m in models}
        # Phase-2 (edit-verification) results are tracked in a SEPARATE dict,
        # not merged into `results` — so an edit-test rerun of a model never
        # overwrites/conflates with that model's original result. Same
        # {status, error, duration} shape, same update semantics.
        self.edit_results = {}
        # Set by the edit round to the number of models it queued (see _save_log).
        self.edit_total = 0
        # WHAT BECAME OF THIS RUN'S SCREEN RECORDINGS. Filled in at the end of the run, once it
        # is known whether anything failed: {"kept": n, "deleted": n, "folder": "..."}. The
        # interface reads it to tell the operator, which nothing did before — the recordings were
        # made and deleted in complete silence.
        self.videos = {}
        # Whether an edit-verification round will run after this one finishes. Set by a
        # scheduled run whose schedule asked for it, so the dashboard can hold its
        # completion popup for the second half without having to guess from a UI toggle
        # that a scheduled run never touches.
        self.edit_round_follows = _os.environ.get("OTOY_EDIT_ROUND_FOLLOWS") == "1"
        # main -> draining -> complete -> edit_running -> edit_draining ->
        # edit_complete. This is the frontend's signal for when Phase 1 is
        # genuinely done (queue AND its confirmation drain, not just the
        # queue) and when Phase 2 is running, not just an arbitrary flag.
        self.run_phase = 'main'
        # Signed-in account's credit balance. `credit_balance` is the LATEST
        # known reading (updated at run start AND again at run end);
        # `credit_balance_start` is FROZEN on the first-ever reading and never
        # changes again. The run's real "credits spent" = start - latest — the
        # actual balance drop, which sidesteps the unit mismatch between the
        # per-model "CREDITS REQUIRED" estimate and the per-generation billed
        # cost (which the site reports in USD, a different unit — see
        # watch_pending_confirmations' comment on the now-removed per-model
        # actual-cost attempt). Both None until first read.
        self.credit_balance = None
        self.credit_balance_start = None
        # Filled in once per run from the site's own footer — see read_the_site_build.
        self.site_build = None
        # The balance as the EDIT round began, so its own spend can be reported
        # separately from the main run's rather than only as one combined total.
        self.edit_credit_start = None
        # WHICH environment credit_balance was read from (e.g. "dev") — Dev/
        # Beta-Prod/Production can be separate accounts with independent
        # credit pools, so a raw number with no environment tag would be
        # silently misleading (fixed 2026-07-10, see project_otoy_feature_
        # backlog memory). Surfaced to the frontend so the balance display is
        # always honest about which environment it applies to.
        self.credit_balance_env = None
        self.start_time = datetime.now()
        self.log_entries = []
        # Names carried over from an interrupted run (see seed_from_interrupted). They are
        # not in self.models — nothing will run them — but the board must keep showing them
        # and the totals must keep counting them, or a resumed run reads as a small new one.
        self.carried_over = []

    def seed_from_interrupted(self, run_log_path):
        """Carry an interrupted run's finished verdicts onto this board, so the run CONTINUES.

        A Windows restart killed a 1,135-model run 613 successes in (2026-08-25). The only
        options were 'start over' or 'run the leftovers as a separate small run' — both
        threw away the picture of one run. This is the third option: the finished results,
        their pictures, their timings and the original start time come across; only the
        unfinished models are queued (load_models filters them); the board and the counters
        read as one run that paused. Never raises — a resume that cannot read its source
        behaves as a fresh run, and says so.
        """
        try:
            with open(run_log_path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            print(f"  Resume: could not read {run_log_path!r} ({e}) — starting fresh instead")
            return 0
        prior = data.get("results") or {}
        types = data.get("model_types") or {}
        queued = {m["name"] for m in self.models}
        carried = 0
        for name, rec in prior.items():
            if not is_a_finished_verdict(rec):
                continue
            if name in queued:
                continue                      # queued again after all — its new verdict wins
            self.results[name] = dict(rec)
            if name not in self.model_types and types.get(name) is not None:
                self.model_types[name] = types[name]
            self.carried_over.append(name)
            carried += 1
        for key in ("timings", "videos"):
            src = data.get(key) or {}
            if isinstance(src, dict):
                mine = getattr(self, key)
                for k, v in src.items():
                    if k in self.carried_over or k not in mine:
                        mine.setdefault(k, v)
        try:
            self.start_time = datetime.fromisoformat(data["start_time"])
        except (KeyError, TypeError, ValueError):
            pass
        for key in ("credit_balance_start", "credit_balance_env"):
            if getattr(self, key, None) is None and data.get(key) is not None:
                setattr(self, key, data.get(key))
        print(f"  Resume: carried {carried} finished result(s) over from the interrupted run "
              f"started {data.get('start_time', '?')[:16]}; {len(self.models)} model(s) queued")
        return carried

    def update(self, name, status, error=None, duration=None):
        # THE SAME FAILURE, RECORDED ONCE.
        #
        # Two places write the terminal failure for one event: the submit path records it and
        # re-raises so the caller can diagnose, and the retry loop that catches it records it
        # again. Both are reasonable on their own and neither knows about the other, so every
        # 'Could not click Create' arrived on the card TWICE, at the same second, with the same
        # duration - three real failures reading as six, which is most of why this one keeps
        # being reported as "a ton of errors".
        #
        # Matched on status, error AND duration together. A model that genuinely fails twice the
        # same way has a different duration and a different moment, so it still gets both
        # entries; only a literal re-record of one event is dropped. Coalescing here rather than
        # in either caller means a third writer cannot reintroduce it.
        prev = self.results.get(name)
        if (prev and prev.get('status') == status == 'failed'
                and prev.get('error') == error and prev.get('duration') == duration):
            return
        self.results[name] = {'status': status, 'error': error, 'duration': duration}
        entry = {
            'time': datetime.now().strftime('%H:%M:%S'),
            'model': name,
            'status': status,
            'error': error,
            'duration': duration,
            'phase': 'main',
        }
        self.log_entries.append(entry)
        self._print_status(entry)
        self._save_log()

    def update_edit(self, name, status, error=None, duration=None):
        """Mirrors update(), but for Phase-2 edit-test results — see
        `self.edit_results` docstring above for why this is a separate dict
        instead of overloading update()'s `results`."""
        self.edit_results[name] = {'status': status, 'error': error, 'duration': duration}
        entry = {
            'time': datetime.now().strftime('%H:%M:%S'),
            'model': name,
            'status': status,
            'error': error,
            'duration': duration,
            'phase': 'edit',
        }
        self.log_entries.append(entry)
        self._print_status(entry)
        self._save_log()

    def record_timing(self, name, phases):
        """Where this model's submit time actually went — see oa_timing.

        Stored beside the result rather than in the log stream, because it is a property OF
        the model rather than an event: one entry per model, overwritten on retry, so a run
        can be totalled afterwards without re-parsing the console.

        Never raises: this is a diagnostic, and a diagnostic that can fail a run is worse
        than no diagnostic. Held separately from `results` because timings are recorded at
        SUBMIT time and the result entry is not written until the generation finishes."""
        try:
            self.timings[name] = phases
            self._save_log()
        except Exception:
            pass

    def set_queue_id(self, name, queue_id, phase='main'):
        """Remember which queued job a result came from, and SAVE it.

        This is the one field that says WHICH generation is ours, which matters for any model
        whose variants share a name on the site. It used to be written straight into the
        results dict, so it lived in memory and nowhere else: the end-of-run backfill could
        see it, but a restarted app could not, and neither could anyone reading the log to
        work out why a success had no picture.
        """
        store = self.edit_results if phase == 'edit' else self.results
        if not queue_id or name not in store:
            return
        if store[name].get('queue_id') == queue_id:
            return
        store[name]['queue_id'] = queue_id
        self._save_log()

    def set_generation_id(self, name, generation_id, phase='main'):
        """Record the SITE's generationId for a confirmed-success model. Phase 2
        (edit verification) uses this to open the EXACT generation's Edit form
        via its unique ID instead of matching /history rows by model name —
        the API is authoritative about WHICH generation we made, so we never
        depend on fragile name/text matching to find the right one. Stored on
        the existing results entry (so it persists via _save_log with no schema
        change) and only ever set AFTER update() has written that entry."""
        store = self.edit_results if phase == 'edit' else self.results
        if generation_id and name in store:
            store[name]['generation_id'] = generation_id
            self._save_log()

    _PREVIEW_CHECKED = set()

    def check_preview_asset(self, name, url, phase='main'):
        """Confirm the site's preview file can actually be SHOWN, and record why when
        it can't.

        Two real cases, both found on a live run where the card sat blank while the
        model had plainly succeeded:
          * the link returned 404 — the site handed out a URL for a file it did not
            keep (Sora v2 (Characters));
          * the file was a QuickTime .mov, which no browser will draw a frame from,
            while every model that previewed fine returned .mp4 (LTX 2.3 : 22B).
        Neither is an automation failure, and both used to be invisible: the card just
        showed nothing, which reads exactly like something went wrong.

        Fetches 32 bytes with a Range request — enough to identify the format from its
        magic number, without pulling a video down. Never raises and never fails a
        model: a preview is cosmetic.
        """
        if not url or url in self._PREVIEW_CHECKED:
            return
        self._PREVIEW_CHECKED.add(url)
        # OFF THE EVENT LOOP. This is a synchronous urlopen with a 12-second timeout, and it is
        # reached from an asyncio task — the watcher's result grab — running on the SAME loop as
        # the model-filling loop. Every second it spends waiting is a second in which nothing
        # fills a form, nothing presses Create and no generation gets confirmed. It fires once
        # per successful generation, so a full run pays it about 1,147 times; one hung asset
        # costs the whole engine the full twelve seconds in a single hit.
        #
        # The fetch goes to a thread and the verdict comes back to the loop, so the parts that
        # touch shared state still run where everything else does. With no loop running — a
        # script, a test — it stays synchronous and behaves exactly as before.
        try:
            _loop = asyncio.get_running_loop()
        except RuntimeError:
            _loop = None
        if _loop is not None:
            async def _later():
                head, err = await asyncio.to_thread(self._read_preview_head, url)
                self._record_preview_verdict(name, url, head, err, phase)
            _loop.create_task(_later())
            return
        head, err = self._read_preview_head(url)
        self._record_preview_verdict(name, url, head, err, phase)

    @staticmethod
    def _read_preview_head(url):
        """The first 32 bytes, or the error that stopped us. Blocking; never raises."""
        try:
            import urllib.request as _ur
            req = _ur.Request(url, headers={'Range': 'bytes=0-31'})
            with _ur.urlopen(req, timeout=12) as r:
                return r.read(32), None
        except Exception as e:                        # noqa: BLE001 - handed to the judge
            return None, e

    def _record_preview_verdict(self, name, url, head, err, phase='main'):
        """Turn 32 bytes (or a failure) into what the card should say."""
        ok, note = True, ''
        try:
            if err is not None:
                raise err
            if head[:3] == b'\xff\xd8\xff' or head[:8] == b'\x89PNG\r\n\x1a\n' \
                    or head[:3] == b'GIF' or (head[:4] == b'RIFF' and head[8:12] == b'WEBP'):
                pass                                  # a still image — always fine
            # VECTOR ART IS A PICTURE. Every Recraft Vector model was marked "no card preview"
            # here, because the list of signatures above is a list of RASTER formats and an SVG
            # matches none of them — so it fell through to "the site returned something we do
            # not recognise". An <img> draws SVG natively, at any size, which is the point of it.
            elif b'<svg' in head.lower() or head.lstrip()[:5] == b'<?xml':
                pass                                  # vector art — an <img> draws it natively
            elif head[4:8] == b'ftyp':
                brand = head[8:12].decode('ascii', 'replace').strip()
                # isom/mp4x/avc1/dash are the MP4 family and play everywhere; 'qt'
                # is a QuickTime container, which browsers won't decode.
                if brand.lower().startswith('qt'):
                    ok, note = False, ("the site returned a QuickTime .mov, which no "
                                       "browser can draw a preview frame from")
            elif head[:4] == b'\x1a\x45\xdf\xa3':
                pass                                  # WebM/Matroska — plays fine
            else:
                ok, note = False, f"the site returned {_describe_bytes(head)}"
        except Exception as e:
            code = getattr(e, 'code', None)
            if code == 404:
                ok, note = False, ("the site's preview link returns 404 — the file it "
                                   "points at isn't there")
            elif code == 403:
                ok, note = False, "the site's preview link is expired or forbidden (403)"
            else:
                # Could not check (offline, timeout). Say nothing rather than blame
                # the asset for our own network trouble.
                return
        store = self.edit_results if phase == 'edit' else self.results
        if name in store:
            store[name]['thumbnail_ok'] = ok
            if note:
                store[name]['thumbnail_note'] = note
            self._save_log()
        if not ok:
            print(f"  [preview] {name}: no card preview — {note}")

            # A 3D RESULT WHOSE PREVIEW IS THE MESH FILE is left to fall to its icon here, and
            # the input photo is NOT promoted in its place.
            #
            # It used to be, the moment this check found the .glb undrawable. That was written
            # when the input photo was the best a 3D card could ever get. It is not any more —
            # the site's own render is fetched now — so promoting the photo the instant a
            # result appears puts the wrong picture on the card and then visibly swaps it for
            # the right one a few seconds later. Reported exactly that way: "the upload images
            # are showing up first and then switching to the generated mesh thumbnails."
            #
            # The photo is still the fallback, just at the END, once every attempt at a real
            # render has been made — see _fall_back_to_what_we_uploaded, which uses the file we
            # uploaded rather than the site's copy of it and so does not need the site to have
            # produced a record at all. One fallback, at one moment, in one direction.

            # THE RUN-LOG ENTRY IS NOT WRITTEN HERE ANY MORE — see
            # _flag_missing_result_previews, which does it once, at the end of the run.
            #
            # This verdict is real but it is early. A preview that cannot be drawn right now
            # still has attempts coming: a video poster can arrive a minute later, and a mesh
            # render is read off a live page and retried. Reporting from here named models that
            # were about to be fine, and reporting from both places named the same model twice.
            #
            # What stays here is the DATA — thumbnail_ok and a plain-English reason, recorded
            # above — which is exactly what the end-of-run pass reads.

    def set_result_url(self, name, result_url, thumbnail_url=None, phase='main'):
        """EXPERIMENTAL (result links): store a confirmed success's result +
        thumbnail URL on its results entry so the dashboard can show a 'View
        result' link + fill the card with its thumbnail. Only set AFTER update()
        wrote the entry; persists via _save_log with no schema change.
        phase='edit' targets edit_results so Phase-2 (edit-test) cards get their
        thumbnail too — otherwise the edit view shows green cards with no image."""
        store = self.edit_results if phase == 'edit' else self.results
        if name in store and (result_url or thumbnail_url):
            if result_url:
                store[name]['result_url'] = result_url
            if thumbnail_url:
                store[name]['thumbnail_url'] = thumbnail_url
            self._save_log()
            # Confirm the preview can actually be displayed, so a blank card carries a
            # reason instead of silently looking like a failure.
            if thumbnail_url:
                self.check_preview_asset(name, thumbnail_url, phase=phase)

    def set_local_thumb(self, name, local_url, phase='main'):
        """Store the LOCAL cached thumbnail path ("/_thumb_cache/<key>.jpg") for a
        success so the card renders a lightweight local still image — instant on
        toggle (no network re-fetch) and smooth to animate (no embedded <video>).
        See _cache_thumbnail_local. Only set AFTER update() wrote the entry."""
        store = self.edit_results if phase == 'edit' else self.results
        if name in store and local_url:
            local_url = _the_name_must_match_the_bytes(local_url, name)
            _bound_the_cached_still(local_url)
            store[name]['local_thumb'] = local_url
            self._save_log()

    def mark_no_thumbnail(self, name, note, phase='main'):
        """Say, on this one card, that no picture is coming — before the run is over.

        THE SAME TWO FIELDS the end-of-run pass writes (_flag_missing_result_previews), set from
        the one place that can know it sooner: the mesh-render hunt, once its own attempts are
        spent. The card already knows what to do with them — it shows the file icon the site
        itself shows for a mesh, instead of an empty square.

        WHY IT COULD NOT WAIT FOR THE END OF THE RUN. That was the rule, and it followed from a
        real instruction — "I only want to see that as a very last resort" — but per-RUN is the
        wrong grain: a 3D card confirmed ten minutes into a two-hour run sat blank for the
        remaining hour and fifty. Last resort means this model's attempts are spent, not the
        whole queue's.

        Never overwrites a picture: a render that arrives late still wins, because it is set on
        a different field and the card prefers it.
        """
        store = self.edit_results if phase == 'edit' else self.results
        rec = store.get(name)
        if not rec or rec.get('local_thumb'):
            return
        rec['no_thumbnail'] = True
        rec['thumbnail_note'] = note
        self._save_log()

    def set_local_clip(self, name, local_url, phase='main'):
        """Store the LOCAL hover clip ("/_thumb_cache/<key>.mp4") for a video success.

        A card plays its video while the pointer is on it, and it was streaming a signed
        remote url that nothing had touched yet — seconds of nothing before the first frame.
        This is the opening slice of the same video sitting next to the still, so hovering
        plays from disk. Optional everywhere: with no clip the card streams the remote url
        exactly as it did. Only set AFTER update() wrote the entry."""
        store = self.edit_results if phase == 'edit' else self.results
        if name in store and local_url:
            store[name]['local_clip'] = local_url
            self._save_log()

    def set_phase(self, phase):
        self.run_phase = phase
        self._save_log(force=True)  # the server reads this to start the edit round

    def set_balance(self, n):
        """Record the account's current credit balance (int) and persist it to
        run_log.json for the dashboard. Ignores None (a failed read).
        `credit_balance_start` is set ONLY on the first-ever successful
        reading and frozen after that — see the field comment in __init__.
        Also tags which environment this reading came from (credit_balance_env)
        — this run only ever executes in ONE environment (fixed for the life
        of the process, like HINTS_FILE/COSTS_FILE above), so it's safe to
        read the active key fresh each call rather than freezing it once."""
        if n is not None:
            if self.credit_balance_start is None:
                self.credit_balance_start = n
            self.credit_balance = n
            try:
                self.credit_balance_env = _env_cfg.get_active_environment_key()
            except Exception:
                pass
            self._save_log()

    def _print_status(self, entry):
        icon = {'running': '→', 'success_pending': '~', 'success': 'OK', 'failed': 'FAIL', 'waiting': '.'}.get(entry['status'], '?')
        dur = f" . {entry['duration']:.1f}s" if entry['duration'] else ''
        err = f" . {entry['error']}" if entry['error'] else ''
        tag = ' [edit]' if entry.get('phase') == 'edit' else ''
        print(f"[{entry['time']}] {icon} {entry['model']}{tag}{dur}{err}")

    # HOW OFTEN THE WHOLE FILE IS REWRITTEN, and it was every single time anything changed.
    #
    # Ten call sites, roughly eight per model: a status, a timing, a generation id, a thumbnail
    # note, a thumbnail url, a local thumb, a local clip. Each one re-serialised EVERYTHING —
    # every result, every log line, the model list, the type map and a costs lookup per model —
    # at indent=2. On a 1,147-model run that file ends up around 1.9 MB, so the writes are
    # roughly nine thousand of them, growing, on the engine's own thread. It is also the file
    # the interface downloads every two seconds, so the two collide, which is what the
    # PermissionError retry below exists to survive.
    #
    # COALESCED, NOT DROPPED. A save now marks the log dirty and writes at most once a second;
    # anything that arrives in between is folded into the next write. Nothing is lost, because
    # every write serialises current state rather than a delta — the only thing that changes is
    # how often the same picture is painted. The interface polls at 2s, so it cannot tell.
    #
    # WHAT MUST NOT WAIT. A phase change is how the server decides whether to start the edit
    # round, and the end of a run is the last chance to write anything at all, so both force an
    # immediate write. So does interpreter exit, which is what makes a coalesced tail safe: if
    # the process ends a moment after a status update, the flush still happens.
    _COALESCE_S = 1.0

    def _save_log(self, force=False):
        self._log_dirty = True
        now = time.time()
        if not force and (now - getattr(self, "_last_log_write", 0.0)) < self._COALESCE_S:
            return
        self._last_log_write = now
        self._log_dirty = False
        self._write_log_now()

    def flush_log(self):
        """Write immediately if anything is outstanding. Safe to call when nothing is."""
        if getattr(self, "_log_dirty", False):
            self._save_log(force=True)

    def _write_log_now(self):
        # Atomic write: truncate-then-write would corrupt on mid-write kill.
        _tmp = DASHBOARD_LOG_FILE + '.tmp'

        with open(_tmp, 'w', encoding="utf-8") as f:
            json.dump({
                'start_time': self.start_time.isoformat(),
                # Timestamp of this save, i.e. the last model-status update —
                # while a run is active this keeps advancing with each
                # update() call; once the run finishes, nothing calls
                # update() again, so it naturally freezes at the last real
                # activity. The dashboard uses this instead of "now" to
                # compute elapsed time for a finished run, so the readout
                # doesn't keep climbing forever after completion.
                'end_time': datetime.now().isoformat(),
                'results': self.results,
                'edit_results': self.edit_results,
                # How many models the edit round SET OUT to run. Without this the
                # dashboard could only count results as they landed, so "Edit Total"
                # read 1 while nine models were queued — it climbed as the round
                # progressed instead of stating the size of the job up front.
                'edit_total': self.edit_total,
                'videos': self.videos,
                'edit_round_follows': self.edit_round_follows,
                'phase': self.run_phase,
                'log': self.log_entries,
                'timings': self.timings,
                # A resumed run's carried-over models come first: they ARE this run's
                # earlier half, and the interface counts totals off this list.
                'model_list': list(self.carried_over) + [m['name'] for m in self.models],
                'model_types': {**{n: self.model_types.get(n) for n in self.carried_over},
                                **{m['name']: m['type'] for m in self.models}},
                # Credits-awareness data (foundation): current balance + per-model
                # cost cache (estimated/actual/result_url) for the queued models.
                'credit_balance': self.credit_balance,
                'credit_balance_start': self.credit_balance_start,
                'edit_credit_start': self.edit_credit_start,
                'credit_balance_env': self.credit_balance_env,
                # THE SITE'S OWN BUILD NUMBER, so the bug write-up stops asking for it.
                # Every ticket carried ">>> ADD THIS BEFORE SENDING — the app does not
                # know it <<<", and the app CAN know it: the site prints it in its own
                # footer on every page. Read once per run and kept with the run.
                'site_build': self.site_build,
                'costs': {m['name']: load_model_costs().get(m['name'], {}) for m in self.models},
            # COMPACT: nothing reads this file but code. The interface downloads it every
            # two seconds and the engine rewrites it once a second for the length of a
            # run, so the indentation was paid for on both sides and read by nobody.
            # Measured on a real run log: 70% faster to serialise and 22% smaller.
            }, f, indent=None, separators=(',', ':'))
        # FIX: os.replace can raise PermissionError on Windows when something
        # else (server.py's static-file handler, antivirus, cloud sync) has
        # run_log.json open at that instant — the lock is virtually always
        # transient (milliseconds), but an unhandled crash here used to take
        # down the entire automation run. Retry with backoff before giving up;
        # only then let it propagate.
        for _attempt in range(6):
            try:
                _os.replace(_tmp, DASHBOARD_LOG_FILE)
                return
            except PermissionError:
                if _attempt == 5:
                    raise
                time.sleep(0.25 * (_attempt + 1))

    def print_summary(self):
        total = len(self.results)
        # SUCCESS_PENDING IS COUNTED SEPARATELY, and the comment that used to be here is the
        # reason it needs saying. It read: "only a rare 60-min give-up straggler would still be
        # pending rather than confirmed" — which is true, and is precisely the case worth being
        # honest about. The watcher asked the site for an hour and never got an answer; folding
        # that into the success count means the one model nobody could verify is reported as
        # verified.
        succeeded = sum(1 for r in self.results.values() if is_a_confirmed_success(r))
        unconfirmed = sum(1 for r in self.results.values() if is_unconfirmed(r))
        failed = sum(1 for r in self.results.values() if r['status'] == 'failed')
        # NEVER TRIED IS ITS OWN OUTCOME, and leaving it out is how a run that stopped 277
        # models short still printed "RUN COMPLETE" (2026-08-25). A model with no verdict is
        # neither a success nor a failure, and the headline must not imply the list was
        # worked through when it was not.
        never_tried = sum(1 for r in self.results.values() if r['status'] == 'waiting')
        elapsed = (datetime.now() - self.start_time).seconds
        print(f"\n{'='*50}")
        print(f"RUN {'ENDED EARLY' if never_tried else 'COMPLETE'} — {total} models")
        print(f"  OK Succeeded: {succeeded}")
        if unconfirmed:
            print(f"  ?? Unconfirmed: {unconfirmed}  "
                  f"(started, but the site never confirmed they finished)")
        print(f"  FAIL Failed:    {failed}")
        if never_tried:
            print(f"  ?? NEVER TRIED: {never_tried}  "
                  f"(no verdict of any kind — the run did not get to them)")
        print(f"  Time:        {elapsed}s")
        # WHERE IT ALL WENT, said by the thing that says everything else about the run. This
        # was printed by the engine's report helper, one line away from the summary it belongs
        # to — and a summary that does not say where its own log is makes the reader hunt.
        print(f"  Full log:    {DASHBOARD_LOG_FILE}")
        # WHAT WAS ASKED FOR AND NOT FOUND, at the end where it is read. A --queue-file naming
        # models this environment does not have runs the active queue instead, which is the
        # owner's choice — but it is only a safe choice if the run SAYS so afterwards. Four
        # models were asked for and a hundred and fifty-four ran; the only notice was one line
        # in the first screen of output, hours earlier.
        if getattr(PHASE, "queue_file_missing", None):
            _miss = PHASE.queue_file_missing
            print(f"  NOTE: {len(_miss)} model(s) you asked for were not in this "
                  f"environment's list, so the run used the active queue instead:")
            for _n in _miss[:10]:
                print(f"          {_n}")
            if len(_miss) > 10:
                print(f"          …and {len(_miss) - 10} more")
        print(f"{'='*50}")
        if failed > 0:
            print("\nFailed models:")
            for name, r in self.results.items():
                if r['status'] == 'failed':
                    print(f"  • {name}: {r['error']}")


def _describe_bytes(head):
    """Say what a file IS, in words, from the first few bytes.

    The card used to read: "unrecognised preview format (starts b'Kaydara ')" — which is the
    raw start of the file printed at whoever is reading the card. Asked about directly, and
    fairly: Kaydara is the company that invented FBX, and every FBX file begins with
    "Kaydara FBX Binary". It means "this is a 3D model file, not a picture" — so that is what
    it should say.

    Falls back to naming the extension-less mystery rather than pretending to know."""
    sigs = (
        (b"Kaydara",              "an FBX 3D model file"),
        (b"glTF",                 "a glTF/GLB 3D model file"),
        (b"ply\n",                "a PLY point-cloud / mesh file"),
        (b"PK\x03\x04",           "a zip archive"),
        (b"%PDF",                 "a PDF"),
        (b"OggS",                 "an Ogg audio file"),
        (b"ID3",                  "an MP3 audio file"),
        (b"fLaC",                 "a FLAC audio file"),
        (b"\x00\x00\x00 ftypqt",  "a QuickTime video"),
        (b"<?xml",                "an XML document"),
        (b"<!DOCTYPE",            "a web page, not a file"),
        (b"<html",                "a web page, not a file"),
        (b"{",                    "a JSON response, not a file"),
    )
    for magic, human in sigs:
        if head.startswith(magic) or magic in head[:12]:
            return f"{human}, which no browser can draw a preview from"
    if head[:4] == b"RIFF":
        return "a WAV/RIFF audio file, which has no picture to show"
    printable = "".join(chr(b) if 32 <= b < 127 else "." for b in head[:8])
    return (f"a file it could not identify as an image or video (it begins '{printable}'), "
            f"so nothing can be drawn from it")


# Every container the site hands back for a mesh result. Checked against the OUTPUT FILE
# rather than the model's name: TripoSR is called "otoy-studio/triposr" with no "3d" in it,
# and Rodin (.fbx) and Triposplat (.ply) are not gltf — a name test misses all three.
_MESH_EXTENSIONS = {"glb", "gltf", "obj", "ply", "usdz", "usd", "fbx", "stl", "splat", "3mf"}


# The generations record's own id for the result we just matched, kept by model name. The
# history page tags each tile with it (data-generation-id), which is how a 3D result is tied
# to the site's own render of it — exactly, not by name, prompt or position. Mutated in
# place, never rebound.
_LAST_RECORD_ID = {}

# Every result's id, mesh or not — see the note where it is filled. Read by generation_id_for.
_ANY_RECORD_ID = {}

# THE SITE'S OWN VERDICT on the record we last matched, keyed the same way.
#
# Qwen Image v3 finished a run as "unconfirmed — started, but the site never confirmed it
# finished". The site had confirmed it: every attempt sat queued for SIXTEEN MINUTES and then
# failed with "We're having trouble processing your request". The watcher gave up long before
# that, correctly — it cannot hold a run open for a quarter of an hour per model — but the
# end-of-run pass then went and fetched that very record for its thumbnail and read everything
# on it EXCEPT the part that said it had failed. So the card carried a picture from a failed
# generation and called itself unconfirmed.
#
# Filled where the record is already in hand, so it costs no extra request.
_SITE_VERDICT = {}


def site_verdict_for(search_name, queue_id=None):
    """The site's failureMessage for the last record matched, or None if it did not fail."""
    if queue_id and str(queue_id) in _SITE_VERDICT:
        return _SITE_VERDICT[str(queue_id)]
    return _SITE_VERDICT.get(str(search_name))


def generation_id_for(search_name, queue_id=None):
    """The site's own id for the result we last matched, preferring the queue job."""
    if queue_id and _ANY_RECORD_ID.get(str(queue_id)):
        return _ANY_RECORD_ID[str(queue_id)]
    return _ANY_RECORD_ID.get(str(search_name))


# The suffixes DISCOVERY ITSELF appends, and nothing else. Measured across every catalog on
# this machine by taking each name minus its platform_name: exactly these seven, never anything
# else. Written as an explicit set rather than a wildcard for the reason below.
_OUR_TYPE_SUFFIXES = ("I2V", "V2V", "I2I", "T2V", "A2A", "T2A", "I23D",
                      # Not currently present in any catalog, but discovery can emit them and a
                      # missing one silently sends our internal name to the site's search.
                      "T2I", "T23D", "A2V", "V2A", "T2T", "I2A")
_OUR_SUFFIX_RE = re.compile(r'\s*\[(?:' + '|'.join(_OUR_TYPE_SUFFIXES) + r')\]\s*$', re.I)


def _site_search_term(name):
    """What to put in the site's ?search= box for a model of ours.

    Our catalogue names carry an input-type suffix — "Meshy v6 (Multi Image) [I23D]" — that the
    website has never shown anywhere. Sending it to the site's own search matches nothing, so a
    filtered link would land on an empty gallery and, worse, the mesh capture would find no tile
    to read its render out of. Stripped HERE rather than at each caller because three of them
    reach this file and two can fall back to the raw internal name.

    ONLY OUR OWN SUFFIX IS STRIPPED. This used to remove ANY trailing bracket, and plenty of
    real site names end in one: "FLUX.2 [Dev]", "FLUX [Schnell]", "Bytedance - Seedance v2
    [Mini]", "Stable Audio 3 [Medium]". Measured on the live catalogs, 67 real names were being
    truncated. Caught by a live run: a successful FLUX.2 [Dev] generation stored its card link
    as ?search=FLUX.2, which filters the history to every FLUX.2 variant at once instead of the
    one that ran.

    It is the same mistake as the model matcher's, which collapsed 43 name families and
    accepted 1,522 wrong-model pairs — a bracket is only ours if it is one of the codes
    discovery actually emits.
    """
    return _OUR_SUFFIX_RE.sub('', str(name or '')).strip()


async def _fetch_generation_result_url(page, search_name, queue_id=None, fetch=None):
    """EXPERIMENTAL (result links): find THIS generation's record in
    /api/account/generations and return (link, thumbnail_url).

    `link` is the site's /history page — that's where a generation's detail
    panel lives, and the site keeps that panel in memory, not the URL, so
    there's no per-generation deep-link; /history lands the user on the right
    page (newest generations first) rather than downloading the raw file.

    Matching is EXACT when `queue_id` (the completed queue job's id, 'job_…') is
    given: the generation record's `meta.generation_history.queue_id` equals it,
    so each card gets ITS OWN generation. This is critical for models whose
    input-type variants share ONE site name (e.g. every "XAI - Grok Imagine
    (Edit)" variant), where a plain "newest for this name" hands several cards
    the SAME picture. Returns (link, None) when the exact record is found but its
    thumbnail hasn't rendered yet (video posters lag), so the caller keeps
    retrying just for the thumbnail. Without a queue_id it falls back to the
    newest record that already has a thumbnail. Best-effort — never raises."""
    if not search_name:
        return (None, None)

    async def _get_json(path):
        """One GET, through the page when there is one, else through `fetch` - the
        watcher's plain-HTTP site fetch. A success confirmed WITHOUT a browser used to
        reach here with page=None; every attempt raised, was swallowed, and the twelve
        backoffs slept 159 s per success and recorded nothing (A25, 2026-09-10)."""
        if page is None:
            return await fetch(path) if fetch is not None else None
        resp = await page.request.get(f"{BASE_URL}{path}", timeout=10000)
        return (await resp.json()) if resp.status == 200 else None

    try:
        import urllib.parse as _up
        q = _up.quote(search_name or "")
        data = await _get_json(
            f"/api/account/generations?search={q}&sort_direction=desc&page=1&record_limit=30")
        if data is None:
            return (None, None)
        recs = data.get("data") if isinstance(data, dict) else data
        recs = recs or []
        rec = None
        if queue_id:
            for r in recs:
                if not isinstance(r, dict):
                    continue
                gh = (r.get("meta") or {}).get("generation_history") or {}
                if isinstance(gh, dict) and gh.get("queue_id") == queue_id:
                    rec = r
                    break
            if rec is None:
                # THE NAME IS NOT ALWAYS HOW THE SITE FILES IT. Variant models answer to
                # their display name on the FORM — "FLUX 3 (First Last Frame)", "Bria -
                # Background Removal v3" — but their HISTORY records can be filed under the
                # family's name, so the site's search returns ZERO rows for the exact name
                # on the card and this returned (None, None) through all twelve retries:
                # "the site returned NO history records for the name we searched"
                # (2026-08-25 — the same two confirmed-but-blank cards, two runs running).
                # The queue id does not care what a record is called: sweep the newest
                # records UNFILTERED and match on it. One extra request, miss path only.
                data2 = await _get_json(
                    "/api/account/generations?sort_direction=desc&page=1&record_limit=100")
                if data2 is not None:
                    recs2 = (data2.get("data") if isinstance(data2, dict) else data2) or []
                    for r in recs2:
                        if not isinstance(r, dict):
                            continue
                        gh = (r.get("meta") or {}).get("generation_history") or {}
                        if isinstance(gh, dict) and gh.get("queue_id") == queue_id:
                            rec = r
                            print(f"  [thumb] '{search_name}': the history files this "
                                  f"generation under a different name — found it by its "
                                  f"queue id instead")
                            break
            if rec is None:
                return (None, None)   # our exact generation isn't in history yet — caller retries
        else:
            for r in recs:            # no id to match on → newest record that already has a thumbnail
                if isinstance(r, dict) and (r.get("meta") or {}).get("thumbnail_url"):
                    rec = r
                    break
            if rec is None and recs and isinstance(recs[0], dict):
                rec = recs[0]
        if rec is None:
            return (None, None)
        meta = rec.get("meta") or {}
        th = meta.get("thumbnail_url")
        # THE SITE'S OWN RENDER OF THE MESH, when it has one.
        #
        # This used to throw the site's thumbnail away for every 3D result and substitute the
        # INPUT image — the photo we uploaded to generate from. The comment justifying it said
        # 3D outputs are .glb files with no poster image and that the site renders them live in
        # a viewer. That is not what the site does: its history page shows a static grey shaded
        # render of each mesh, and it hands that image over like any other.
        #
        # Reported directly, looking at the cards: "you are using the uploaded image file that
        # is used to make the 3d file, not what is generated." Correct — the 3D cards were
        # showing a mitten, a potted plant and an astronaut helmet, which are the photos that
        # went IN.
        #
        # So the site's thumbnail is used when present, exactly as for every other type. The
        # input image stays as the FALLBACK for when there is none — a text-to-3D result has no
        # input picture either, and then the card falls back to the 3D icon as before.
        # 3D: THE SITE'S thumbnail_url IS THE MESH ITSELF, not a picture of it.
        #
        # Measured, after guessing wrong in both directions. The site's history page shows a
        # grey shaded render of every mesh, so it plainly HAS one — but the thumbnail_url it
        # hands us for a 3D job serves a .glb: the bytes start with the glTF magic number, and
        # the preview check reports "unrecognised preview format (starts b'glTF...')" for every
        # single one. Those renders are drawn in the browser from that same file, or come from
        # a field not yet found.
        #
        # Preferring it therefore made things WORSE than the input image it replaced: an
        # undrawable URL leaves the card on a cube icon, where before it at least showed the
        # photo that went in.
        #
        # So take it, but keep the input image alongside as a fallback the preview check can
        # promote the moment it finds the primary undrawable. That way a card is never blank,
        # and if the site ever starts returning a real render here it is used automatically.
        # IS THIS RESULT A MESH? Ask the FILE, not the name.
        #
        # This used to test the model's slug for "3d", and TripoSR is the counter-example that
        # was sitting in the run: `otoy-studio/triposr` contains no "3d", so its card was the
        # only 3D one left without a render. Names are not a specification — Rodin returns
        # .fbx and Triposplat returns .ply, so "3d" in the slug was never what mattered either.
        #
        # The output file is authoritative: a job that produced a mesh has no picture to
        # download, whatever it happens to be called. The slug stays as a secondary signal for
        # the case where the site reports no file metadata at all.
        _attrs = rec.get("attributes") or {}
        _cp = str((_attrs.get("creationParams") or {}).get("model") or "").lower()
        _fm = _attrs.get("fileMetadata") or {}
        _ext = str(_fm.get("file_extension") or "").lower().lstrip(".")
        _ct = str(_fm.get("content_type") or "").lower()
        _is_mesh = (_ext in _MESH_EXTENSIONS or _ct.startswith("model/")
                    or "gltf" in _ct or "3d" in _cp)
        # The site's copy of OUR input photo used to be collected here and used as the card's
        # picture whenever a mesh had no drawable preview. It no longer is, in either place:
        # substituting it the moment a result appears is what made the card show the wrong
        # picture and then visibly swap it once the real render arrived. The photo is still
        # the fallback, but only at the END of the run and from our own copy of the file —
        # see _fall_back_to_what_we_uploaded.
        # Keyed by the QUEUE JOB as well as the name. A model that ran twice in one session —
        # its main run and its edit-test — shares one name, and keying by name alone would let
        # the second lookup hand the first card the other run's render. The queue id is unique
        # per job, so it is preferred; the name is kept for the case where there isn't one.
        _rid = rec.get("id") if _is_mesh else None
        _LAST_RECORD_ID[str(search_name)] = _rid
        if queue_id:
            _LAST_RECORD_ID[str(queue_id)] = _rid
        # THE ID OF EVERY RESULT, not just meshes. The dict above is deliberately mesh-only —
        # it drives the render capture, and a non-mesh id in it would send that capture hunting
        # for a picture that is not there. But the id itself is worth having for ANY result: it
        # is what lets a card open the EXACT generation instead of the newest tile for its
        # model, which is wrong for a model that ran twice in a session (main run and edit
        # test, where the newest is the edit test). Same double keying, same reason.
        _any = rec.get("id")
        _ANY_RECORD_ID[str(search_name)] = _any
        if queue_id:
            _ANY_RECORD_ID[str(queue_id)] = _any
        # AND WHETHER THE SITE SAYS IT FAILED, from the record already in hand. Same double
        # keying, same reason. See _SITE_VERDICT.
        _fm = (rec.get("attributes") or {}).get("failureMessage")
        _fm = str(_fm).strip() if _fm else None
        _SITE_VERDICT[str(search_name)] = _fm
        if queue_id:
            _SITE_VERDICT[str(queue_id)] = _fm
        # Link lands on the site's /history page, PRE-FILTERED to this model.
        #
        # The site now reads its gallery search and filters from the URL, so ?search= arrives
        # with the box already filled and the list already narrowed. That turns a link which
        # used to dump you at the top of a thousand generations into one that shows the model
        # you clicked. Verified against dev: ?search=Meshy renders 8 tiles with "Meshy" in the
        # search box, and a name that matches nothing renders none.
        #
        # Still /history rather than a per-generation deep link, because there still isn't one.
        # Checked properly rather than assumed (2026-08-11): opening a generation does not change
        # the address, the panel does not survive a reload, and /history/<id>, /generation/<id>,
        # /generations/<id>, /share/<id> and /g/<id> all 404. The site's own PR for this covers
        # the LIST filters only — search, status, category — so this is as close as it allows.
        #
        # MERGED, BUT LIVE ON DEV ONLY so far (measured 2026-08-11 on all three): Beta-Prod and
        # Production have not picked up the deploy and ignore the parameter, rendering the
        # ordinary unfiltered page — which is exactly the behaviour this replaced. So it is safe
        # on every environment today and simply improves as the deploy reaches them. Nothing here
        # needs an environment gate, and adding one would only have to be removed again.
        return (f"{BASE_URL}/history?search={_up.quote(_site_search_term(search_name))}", th)
    except Exception:
        pass
    return (None, None)


_THUMB_CACHE_DIR = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "_thumb_cache")


_FFMPEG_PATH = None  # resolved once, lazily (None = not yet looked up, "" = not found)


def _find_ffmpeg():
    """Locate ffmpeg - the one shared answer (oa_tools.find_tool, E12); kept under this name
    for its four callers here."""
    return _tools.find_tool("ffmpeg")


def _safe_key(key):
    """The filename a cached picture is stored under, derived from the result's key.

    One definition, because three places built this same name independently and any drift
    between them means a file written under one spelling and looked for under another —
    which reads as "the picture never arrived" and is impossible to see in a diff."""
    return re.sub(r'[^A-Za-z0-9_.-]', '_', str(key))[:80] or "thumb"


# A still whose JPEG comes out smaller than this has essentially nothing in it. Measured on
# the case that reported this: LTX 2.3 : 22B (Reference) opens on a fade-in from black, so
# frame one encoded to 3,176 bytes of near-solid black while a real frame from the same run
# weighed 458,253. Drawn at half opacity on a dark card that is indistinguishable from a card
# with no picture at all — the model succeeded and looked like it had produced nothing.
_BLANK_JPEG_BYTES = 6000
# How many frames the `thumbnail` filter looks at before choosing. It picks the one least like
# the average of the batch, which is exactly the "don't hand me the black fade-in" rule. Sixty
# is roughly the opening two seconds, so it costs no more of the source than before.
_THUMB_SAMPLE_FRAMES = 60
# Where to look again when the opening really is blank, in seconds. Two extra looks only, and
# only when the first came out blank — a video that opens on a picture never pays for these.
_LATER_LOOKS = (3, 8)
# THE HOVER CLIP. A video card plays while the pointer is on it, and it was reaching across
# the network for a signed R2 url that nothing had touched yet, so it sat there for seconds
# before the first frame appeared. This is the opening slice of the same video, kept next to
# the still, so hovering plays from disk and starts immediately.
_CLIP_SECONDS = 6
# The backstop: anything bigger than this was not worth keeping at all (an intraframe codec in
# a .mov can weigh tens of megabytes a second), so it is thrown away and the card falls back to
# the remote url exactly as before.
_CLIP_MAX_BYTES = 12_000_000
# AND A MUCH TIGHTER ONE FOR THE STREAM COPY, which is the fix for "the videos still take a
# second to start playing on hover" — reported live, after the move to a local clip had already
# made the download instant.
#
# The download was never the remaining problem. Measured against a real run's cache: the whole
# 9 MB comes off localhost in 12-76 ms. The delay was the DECODER. A stream copy keeps the
# original stream exactly as it is, and the originals are 2560x1440 at 13 Mbit/s — so hovering a
# 196-pixel card was asking the browser to stand up a 1440p decoder and decode a 13 Mbit stream
# before it could show one frame.
#
# 12 MB was generous enough that a full-resolution copy always fit, so the small re-encode below
# it — the one that scales to 512px — never ran. It does now for anything big, and the same
# 2560x1440 clip comes out at 123 KB, 78 times smaller, for 0.8 s of ffmpeg. A copy is still
# taken for free when the result is genuinely small, which is most of the cheapness the copy
# path was there for in the first place.
_CLIP_COPY_MAX_BYTES = 1_200_000


async def _ffmpeg(args, timeout_s):
    """Run ffmpeg, silently, with a hard ceiling on how long it may take.

    Two flags matter for a signed R2 url: -rw_timeout, so a stalled connection cannot hang
    the run, and no -headers, because the signature travels in the query string.

    IT FINDS FFMPEG ITSELF RATHER THAN TRUSTING A CALLER TO HAVE DONE IT. The lookup used to
    happen in exactly one place far above this, so anything else that called down here — a
    second code path, a test — got `None` handed to the process launcher and a
    `TypeError: expected str, bytes or os.PathLike object, not NoneType` from deep inside
    asyncio, which says nothing about ffmpeg at all. That is most of the reason none of this
    had a test: the functions could not be called on their own. Resolved once and cached, so
    asking here costs nothing after the first time."""
    global _FFMPEG_PATH
    if _FFMPEG_PATH is None:
        _FFMPEG_PATH = _find_ffmpeg() or ""
    if not _FFMPEG_PATH:
        return                      # no ffmpeg on this machine; the caller keeps the remote url
    p = await asyncio.create_subprocess_exec(
        _FFMPEG_PATH, "-y", "-rw_timeout", "15000000", *args,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        await asyncio.wait_for(p.wait(), timeout=timeout_s)
    except Exception:
        try: p.kill()
        except Exception: pass


async def _one_frame(source, dest, timeout_s, seek=None, representative=True):
    """Write ONE frame to `dest` and report its size in bytes (0 = nothing came out).

    ffmpeg reads only as much of the source as it needs, so a 152 MB video costs a couple of
    megabytes rather than all of it — `-frames:v 1` is what makes it stop."""
    args = []
    if seek:
        args += ["-ss", str(seek)]      # BEFORE -i: skips ahead by reading only what it must,
                                        # rather than decoding everything up to that point
    args += ["-i", source]
    if representative:
        args += ["-vf", f"thumbnail={_THUMB_SAMPLE_FRAMES}"]
    args += ["-frames:v", "1", "-q:v", "3", dest]
    # CLEAR THE DESTINATION FIRST, or this reports someone else's picture as its own. The size
    # of the file at `dest` is the only signal there is that ffmpeg produced anything, and the
    # later looks below write to the SAME path one after another — so an attempt that produced
    # nothing (seeking past the end of a short video is the ordinary case) would read back the
    # previous attempt's frame, call it its own result, and could then move it over the still
    # in the belief it was a better look. Nothing would be visibly wrong; the reasoning would
    # simply be about a frame that was never taken.
    try: _os.remove(dest)
    except OSError: pass
    await _ffmpeg(args, timeout_s)
    try:
        return _os.path.getsize(dest)
    except OSError:
        return 0


async def grab_representative_frame(source, out_jpg, timeout_s, label=""):
    """A still that actually SHOWS something, not merely frame number one.

    THE BUG THIS FIXES, reported against a green card that looked empty. This took the literal
    first frame, and a great many generated videos open on a fade from black — so the card was
    handed a black rectangle, drew it at half opacity over a dark card, and looked exactly like
    a model that had succeeded and produced nothing. Nothing errored and nothing warned: as far
    as every check went, the picture was there. Measured on the case that reported it, LTX 2.3 :
    22B (Reference): 3,176 bytes of near-solid black, against 458,253 for a real frame from the
    same run.

    So: ask ffmpeg's own `thumbnail` filter to pick the most distinctive frame of the opening
    batch, which is precisely a "not the blank fade-in" rule and costs no more of the source
    than one frame did (measured on a 6s fade-in: 1,757 bytes the old way, 15,939 this way).
    Then, only if what came back is STILL essentially empty, look again a few seconds in and
    keep whichever look has the most in it. A video that opens on a picture pays for none of
    that, and a later look can only ever replace a blanker frame with a fuller one.

    Every step falls back rather than failing: an ffmpeg build without the filter still gets
    the plain first frame, which is exactly what shipped before."""
    best = await _one_frame(source, out_jpg, timeout_s)
    if not best:
        # The filter is unavailable, or the batch could not be decoded — take the plain first
        # frame, exactly as this did before.
        best = await _one_frame(source, out_jpg, timeout_s, representative=False)
    if not best or best >= _BLANK_JPEG_BYTES:
        return best > 0
    probe = out_jpg + ".try"
    try:
        for seek in _LATER_LOOKS:
            got = await _one_frame(source, probe, timeout_s, seek=seek)
            if got > best:
                _os.replace(probe, out_jpg)
                best = got
                if best >= _BLANK_JPEG_BYTES:
                    break
        if best < _BLANK_JPEG_BYTES:
            print(f"  [thumb] {label}: this video looks near-black wherever it is sampled — "
                  f"keeping the fullest frame found")
    finally:
        try: _os.remove(probe)
        except OSError: pass
    return best > 0


async def remux_preview_clip(source, out_mp4, timeout_s):
    """The opening seconds of a video, kept locally so hovering its card plays at once.

    REMUXED, NEVER RE-ENCODED — `-c:v copy` rewraps the original packets, so there is no decode
    and no encode. Measured at about 50ms per clip on real files, .mov sources included, which
    is what makes it affordable for every video result instead of lengthening the end-of-run
    wait that was already complained about. The only real cost is reading a few more seconds of
    the source than the still needed.

    AND A RE-ENCODE WHEN THE PACKETS WILL NOT FIT. Measured on this run: the site returned
    LTX 2.3 : 22B (Reference) as ProRes 4444 inside a .mov, and ProRes has no place in an .mp4
    container, so the copy fails outright — "codec not currently supported in container". That
    is not a rare corner: it is the same family of result the site already flags as one no
    browser can draw a frame from, so those cards would be the only ones left with no preview
    at all, which is precisely backwards. They are the ones that need a local copy most.

    So the cheap path is tried first and the expensive one only when it cannot work. Ordinary
    h264 results — nearly all of them — still cost nothing.

    Entirely optional throughout: a failure, or a slice too big to be worth keeping, leaves no
    clip behind and the card streams the remote url exactly as it does today. Returns True only
    when a usable clip is on disk."""
    async def _attempt(args, limit=_CLIP_MAX_BYTES):
        # Never leave a half-written file to be judged, or the size check below reads the
        # previous attempt's output. ffmpeg does create the file before discovering it cannot
        # write the header — the ProRes case leaves exactly that, a zero-byte .mp4.
        try: _os.remove(out_mp4)
        except OSError: pass
        await _ffmpeg(args, timeout_s)
        try:
            return 0 < _os.path.getsize(out_mp4) <= limit
        except OSError:
            return False

    head = ["-i", source, "-t", str(_CLIP_SECONDS), "-an"]
    # The copy is kept only when it is ALREADY small enough to decode instantly. A big one is
    # not a clip worth having — see _CLIP_COPY_MAX_BYTES — so it falls through to the scale-down
    # below rather than being kept because it happened to fit a generous ceiling.
    if await _attempt([*head, "-c:v", "copy", "-movflags", "+faststart", out_mp4],
                      limit=_CLIP_COPY_MAX_BYTES):
        return True
    # Bounded on every axis so this can never become the expensive thing in a run: a few
    # seconds of video, no bigger than a card can show, and a preset that trades file size for
    # speed. yuv420p because 4:2:2 and 4:4:4 are what browsers refuse to decode.
    if await _attempt([*head, "-vf", "scale='min(512,iw)':-2",
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
                       "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_mp4]):
        return True
    try: _os.remove(out_mp4)
    except OSError: pass
    return False


def local_clip_for(key):
    """The local hover clip for a cached result, or None if there isn't one.

    Derived from the key rather than remembered, so there is no second piece of state that
    can fall out of step with the still it sits beside."""
    safe = _safe_key(key)
    p = _os.path.join(_THUMB_CACHE_DIR, f"{safe}.mp4")
    try:
        return f"/_thumb_cache/{safe}.mp4" if _os.path.getsize(p) > 0 else None
    except OSError:
        return None


def _clear_thumb_cache():
    """Wipe the local thumbnail cache — called at run start so it only ever holds
    the CURRENT run's thumbnails ("temporary until the next run", per the user)."""
    try:
        import shutil as _shutil
        if _os.path.isdir(_THUMB_CACHE_DIR):
            _shutil.rmtree(_THUMB_CACHE_DIR, ignore_errors=True)
    except Exception:
        pass


_MESH_PAGE = {}   # one dedicated tab, kept across captures. Mutated in place, never rebound.

# ONE CAPTURE AT A TIME on that tab.
#
# Measured after six of sixteen 3D cards came back without a render: the renders themselves
# are not slow — timing every mesh tile on the history page showed almost all of them already
# drawn at the first look, so waiting longer would have fixed nothing.
#
# The cause is that captures run CONCURRENTLY. Each finished job fires its own background grab,
# the run keeps ten jobs in flight, and several 3D models finish within moments of each other —
# so multiple captures were driving one shared tab at once, scrolling it, reloading it and
# stealing each other's tile mid-lookup. That reads exactly like a flaky, intermittent miss,
# which is what it looked like.
_MESH_LOCK = asyncio.Lock()


def _flag_missing_result_previews(dashboard):
    """Say so when a generation succeeded and the site produced no thumbnail for it.

    THE EVIDENCE THAT PROMPTED THIS: the site's OWN history list showed a broken image where
    Hyper3D - Rodin's render should be. The job succeeded, and the site never made a picture of
    it. Our card, meanwhile, showed the input photo and looked entirely normal.

    "I would like to list these as a message on the card, have the card turn tan, and have the
    message say that there might be something wrong with the website generation since it didn't
    create a thumbnail, also mention these in the run log."

    MIGHT, not IS — which is the whole design. The run did everything correctly and the site
    said yes, so this is never a failure and never counted as one. And a mesh genuinely may not
    get a render: some do not, which is why the wording commits to nothing stronger than worth
    a look.

    WHO IS EXCLUDED, and why it matters more than who is included. Audio has no thumbnail by
    nature — a music-note icon is the correct, finished state for it — and flagging those is
    what made the first version of this useless: ten cards were reported and every one was
    Kokoro, Zonos, Dia TTS or ElevenLabs, all of which had worked perfectly.

    WHY IT RUNS AT THE END. This is the only moment the answer is known. Mid-run there is
    always another look coming: a video poster can lag a minute behind, a mesh render is read
    off a live page and retried three times. Deciding earlier reports models that were about to
    be fine.

    Runs BEFORE the input-photo fallback deliberately — that fallback puts a picture on the
    card, and asking "does this card have a picture?" afterwards would answer yes for every
    single one."""
    warned = []
    for store, phase in ((dashboard.results, 'main'), (dashboard.edit_results, 'edit')):
        for name, rec in list((store or {}).items()):
            if not isinstance(rec, dict) or rec.get('local_thumb'):
                continue
            if rec.get('status') not in ('success', 'success_pending'):
                continue
            _t = (dashboard.model_types.get(name) or '').upper()
            # Audio only. Everything else — image, video and 3D — is expected to be lookable
            # at, and 3D is included precisely because the site DOES normally render a mesh.
            if _t.startswith('T2A') or _t.startswith('A2A'):
                continue
            # TWO DIFFERENT THINGS, and the difference is worth stating. Measured on a real
            # run: "Meshy v6" and "Meshy v6 (Multi Image)" both reported success, and neither
            # appears anywhere in the site's own history — checked against 170 generations by
            # queue id. The job completed and produced NOTHING, which is a stronger claim than
            # a picture that would not draw, so it is worded as such.
            if not rec.get('result_url') and not rec.get('thumbnail_url'):
                note = ("the site has no record of this generation at all — nothing for it "
                        "appears in its own history")
            else:
                note = rec.get('thumbnail_note') or "the site produced no thumbnail for it"
            rec['no_thumbnail'] = True
            rec['thumbnail_note'] = note
            warned.append((name, phase, note))
    if not warned:
        return
    for name, phase, note in warned:
        # Its own status, never 'failed': the run did what it was told and the site accepted
        # and completed the job. Filing it as a failure would be false and would corrupt the
        # counts the team reads.
        dashboard.log_entries.append({
            'time': datetime.now().strftime('%H:%M:%S'),
            'model': name,
            'status': 'no_output',
            'error': f"Succeeded, but no thumbnail was produced — there may be a problem with "
                     f"the site's generation ({note})",
            'duration': None,
            'phase': phase,
        })
        print(f"  [preview] {name}: succeeded with no thumbnail — flagged as a possible site "
              f"problem")
    dashboard._save_log()


async def _fall_back_to_what_we_uploaded(dashboard):
    """Last resort before the icon: show the picture we SENT to the model.

    The order a card should try is render, then the photo that went in, then the icon. The
    middle step used to come from the SITE's copy of our input, read off the generation record
    — so it only existed once that record did. "Meshy v6 (Multi Image) Preview" finished as
    started-but-never-confirmed: no record, therefore no render, no photo, and a blank card.

    We know exactly what we uploaded — it is a file on this machine, remembered as it was sent
    (oa_upload.record_uploaded_image). Copying it into the thumbnail cache makes the fallback
    unconditional and immediate, with no dependency on the site having caught up.

    Runs once, at the very end, over anything still without a picture — so it can never
    pre-empt a real render. Never raises."""
    _os.makedirs(_THUMB_CACHE_DIR, exist_ok=True)
    for store, phase in ((dashboard.results, 'main'), (dashboard.edit_results, 'edit')):
        for name, rec in list((store or {}).items()):
            try:
                if not isinstance(rec, dict) or rec.get('local_thumb'):
                    continue
                if rec.get('status') not in ('success', 'success_pending'):
                    continue
                src = last_uploaded_image(name)
                if not src or not _os.path.exists(src):
                    continue
                safe = _safe_key(f"input_{phase}_{name}")
                dst = _os.path.join(_THUMB_CACHE_DIR, f"{safe}.jpg")
                if not (_os.path.exists(dst) and _os.path.getsize(dst) > 0):
                    _shutil.copyfile(src, dst)
                dashboard.set_local_thumb(name, f"/_thumb_cache/{safe}.jpg", phase=phase)
                print(f"  [thumb] {name}: no result preview — showing the image we sent")
            except Exception:
                continue


async def _mesh_page(page):
    """A tab of our own for reading mesh renders, so nothing else has to move.

    The render only exists once a browser has drawn it: no endpoint serves it, and the history
    page fetches placeholder.svg?type=mesh for meshes it has not drawn yet. So a page has to
    sit on /history in grid view — and the page we are handed cannot be that page. The watcher
    polls /history in LIST view every cycle and scrapes rows from it; navigating it or flipping
    it to grid mid-cycle would break a scrape that is looking for a row.

    A second tab in the same browser costs one page and shares the signed-in session. It is
    created the first time a 3D result appears, reused after that, and re-made if it is ever
    closed. Falls back to the caller's page if a tab cannot be opened — the end-of-run backfill
    is the only caller then, and by that point nothing else is using the page."""
    try:
        pg = _MESH_PAGE.get("page")
        if pg is not None and not pg.is_closed():
            return pg
        pg = await page.context.new_page()
        # Same reasoning as the watcher's tab: no checkpoints ever look here, so the watchdog
        # is the only recovery this tab has.
        start_crash_watchdog(pg, where="on the mesh-render tab")
        _MESH_PAGE["page"] = pg
        return pg
    except Exception:
        return page


async def close_mesh_page():
    """Shut the mesh tab at the end of a run. Never raises."""
    try:
        pg = _MESH_PAGE.pop("page", None)
        if pg is not None and not pg.is_closed():
            await pg.close()
    except Exception:
        pass


async def capture_mesh_thumbnail_now(page, dashboard, name, search_name, queue_id,
                                     phase='main', saw=None):
    """Give a 3D card its mesh render AS SOON AS the job finishes, not at the end of the run.

    Without this the picture only arrived in the end-of-run backfill, so for the whole length
    of a run every finished 3D card showed the PHOTO THAT WENT IN — which is exactly what it
    looked like: nothing had changed.

    Reads the render off our own tab (see _mesh_page) so the watcher's page is untouched.
    Silent and best-effort: a card that misses out here still gets its picture in the backfill.
    Never raises."""
    try:
        gid = _LAST_RECORD_ID.get(str(queue_id)) or _LAST_RECORD_ID.get(str(search_name))
        if not gid:
            return False
        _os.makedirs(_THUMB_CACHE_DIR, exist_ok=True)
        safe = _safe_key(queue_id or name)
        out_jpg = _os.path.join(_THUMB_CACHE_DIR, f"{safe}.jpg")
        rel = f"/_thumb_cache/{safe}.jpg"
        if not (_os.path.exists(out_jpg) and _os.path.getsize(out_jpg) > 0):
            if not await _capture_3d_render(await _mesh_page(page), gid, out_jpg,
                                            search_hint=search_name, saw=saw):
                return False
        dashboard.set_local_thumb(name, rel, phase=phase)
        print(f"  [3d-thumb] {name}: the site's own render is on the card")
        return True
    except Exception as e:
        print(f"  [3d-thumb] {name}: could not fetch the render now ({str(e)[:70]})")
        return False


def what_the_tile_is_showing(srcs):
    """Which of the site's three answers a history tile is giving, from its <img> sources.

    None means there was no tile at all. Otherwise one of:

        {'state': 'render', 'src': <data uri>}   it drew a render
        {'state': 'file-icon', 'kind': 'zip'}    it shows a FILE ICON for this container, and
                                                 offers Download rather than View Mesh
        {'state': 'placeholder'}                 a mesh it has NOT drawn a render for
        {'state': 'waiting'}                     a tile with nothing recognisable in it yet

    MEASURED ON THE EIGHT BLANK CARDS of the 21 August 3D run, and the strings below are the
    site's own:

        data:image/jpeg;base64,...              a render, 2-17 KB
        /placeholder.svg?type=mesh&id=<gid>     3076 bytes, byte-identical for every mesh with
                                                no render — seven were still showing this an
                                                hour after the run ended
        /mediainfo/zip-image.png                the site's own zip icon

    THIS IS THE PART THAT REPLACED A GUESS. The app used to decide from the OUTPUT FORMAT, using
    a hand-kept list of containers believed never to render. The list was wrong — Tripo3d h3.1
    returns an FBX and has a render, Tripo3d h3.1 (t2-3d) returns an FBX and has none — and
    being wrong about it left five cards blank that had pictures waiting for them. The format is
    not the axis. This is, and it is decided per generation.

    In Python rather than in the page so it can be exercised against the real strings without a
    browser. The page only collects; nothing is decided in there.
    """
    if srcs is None:
        return None
    icon = ""
    placeholder = False
    for raw in srcs or []:
        src = str(raw or "")
        # LENGTH AS WELL AS PREFIX. A tiny inline SVG spacer is also a data: uri, and one of
        # those cached as a model's result is exactly the kind of thing that looks fine and is
        # not.
        if src.startswith("data:image") and len(src) > 800:
            return {"state": "render", "src": src}
        if "/placeholder.svg" in src:
            placeholder = True
        m = re.search(r"/mediainfo/([A-Za-z0-9]+)-image\.(?:png|svg|jpg|jpeg|webp)", src)
        if m:
            icon = m.group(1).lower()
    if icon:
        return {"state": "file-icon", "kind": icon}
    if placeholder:
        return {"state": "placeholder"}
    return {"state": "waiting"}


async def nudge_the_site_to_draw_it(page, generation_id, search_hint=None, hold_s=20):
    """Open this mesh in the site's own viewer once, which is what makes it draw the render.

    MEASURED, after "this should work" was written on five blank 3D cards in a row and, on a
    sixth, "this is the only one that should be a zip or a 3d icon". Both halves were right, and
    neither matched what the app believed.

    What the site actually does, read off its own history page an hour after the run finished:

        tile shows data:image/jpeg;base64,...       it has a render
        tile shows /placeholder.svg?type=mesh&id=   it has NOT drawn one — and does not draw one
                                                    on its own; seven were still placeholders an
                                                    hour after the run ended
        tile shows /mediainfo/zip-image.png         it shows a FILE ICON for this container, and
                                                    offers Download rather than View Mesh

    And then the thing worth knowing: pressing the tile's own "Click to View Mesh" button makes
    the site draw the render and keep it. Four of six placeholders flipped to a real render
    within a minute of being opened once; the two that did not are the two largest files, which
    is how long their viewer takes to load rather than a different outcome. The zip has no View
    Mesh button at all — which is exactly why its card should show an icon.

    So this is the site's own mechanism, used the way a person uses it: open the mesh once, let
    the viewer load it, close it. Nothing is faked and nothing is drawn by us.

    Returns True if the viewer was opened. Never raises — this is a picture, not a result.
    """
    if not generation_id:
        return False
    async with _MESH_LOCK:
        try:
            want = f"{BASE_URL}/history"
            if search_hint:
                want += f"?search={_up.quote(_site_search_term(search_hint))}"
            if want not in (page.url or ""):
                await page.goto(want, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(1200)
            await page.evaluate("""() => {
                const b = [...document.querySelectorAll('button[aria-label]')].find(
                    x => /grid|gallery/i.test(x.getAttribute('aria-label') || ''));
                if (b && b.getAttribute('aria-pressed') !== 'true') b.click();
            }""")
            await page.wait_for_timeout(700)
            opened = await page.evaluate("""(gid) => {
                const t = document.querySelector('[data-generation-id="' + gid + '"]');
                if (!t) return 'no-tile';
                t.scrollIntoView({block: 'center'});
                const b = [...t.querySelectorAll('button')].find(
                    x => /view mesh/i.test(x.innerText || ''));
                if (!b) return 'no-viewer';    // a zip, say — the site offers Download instead
                b.click();
                return 'opened';
            }""", generation_id)
            if opened != "opened":
                return False
            # LET THE VIEWER ACTUALLY LOAD THE MESH. The render comes from what the viewer
            # loads, so closing it early is the same as never opening it — and the two meshes
            # that had not flipped at 43 seconds in the measurement are the two biggest files.
            for _ in range(int(max(1, hold_s))):
                if _stop_requested():
                    break
                await page.wait_for_timeout(1000)
            try:
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(800)
            except Exception:
                pass
            return True
        except Exception as e:
            print(f"  [3d-thumb] could not open the mesh viewer: {str(e)[:70]}")
            return False


async def _capture_3d_render(page, generation_id, out_jpg, search_hint=None, saw=None):
    """Take the site's OWN render of a mesh, which it keeps inline in the history page.

    WHAT WAS ACTUALLY GOING ON — established by asking the page instead of guessing a fourth
    time. Every URL the API offers for a 3D job serves the .glb: meta.thumbnail_url and
    meta.download_url are the same presigned link, and the preview check reported
    "unrecognised preview format (starts b'glTF...')" for every one. Walking the whole
    generations record confirms there is no image field anywhere in it.

    But the history page draws a grey shaded render of each mesh, and those renders are plain
    <img> elements holding a base64 JPEG inline — data:image/jpeg;base64,..., about 400px wide
    and 4-15 KB. Not a canvas: the page reports zero canvases while showing six renders. (The
    earlier reading of the right-click menu was wrong. There was no "Save image as..." because
    the pointer was over the "Click to View Mesh" overlay that covers the picture, not because
    there was no picture.)

    So the render exists, it is a real JPEG, and it is already in the page — it just never
    travels through an URL we could fetch. Reading it out of the DOM is the whole job.

    HOW THE RIGHT TILE IS FOUND. Each tile carries data-generation-id, and that value is the
    generations record's own id — verified equal for the record we matched by queue_id. So the
    tile is addressed exactly, never by position, name or prompt, and a model that ran several
    times cannot be handed a sibling's picture.

    Grid view, because list view shows no render. The watcher forces list view for its own
    checks and does so on every cycle, so leaving the page in grid costs it nothing.

    Returns True when a real JPEG was written. Never raises — a missing thumbnail must never
    fail a result that succeeded.
    """
    if not generation_id:
        return False
    async with _MESH_LOCK:
        return await _capture_3d_render_locked(page, generation_id, out_jpg, search_hint,
                                               saw=saw)


async def _capture_3d_render_locked(page, generation_id, out_jpg, search_hint=None, saw=None):
    """The body of _capture_3d_render, with the tab guaranteed to be ours alone."""
    try:
        # NARROWED TO THIS MODEL, using the site's own URL filters.
        #
        # The grid is paginated and lazy, so finding one tile used to mean scrolling — and
        # scrolling is exactly where a capture could give up and leave a card without its mesh
        # render. Asking for ?search=<model> puts the handful of generations for that model on
        # the first page, so the tile is usually there before anything has to scroll at all.
        # The search is by NAME, so it narrows rather than identifies; the tile is still matched
        # by data-generation-id, which is exact.
        _want = f"{BASE_URL}/history"
        if search_hint:
            _want += f"?search={_up.quote(_site_search_term(search_hint))}"
        if _want not in (page.url or ""):
            await page.goto(_want, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(1200)

        # GRID VIEW, RE-ASSERTED BEFORE EVERY LOOK — not once, which is what broke it.
        #
        # Measured, after Tripo3d - Triposplat came back with a full-resolution input photo on
        # its card while the site plainly had a render:
        #
        #   * LIST view contains ZERO result tiles — no [data-generation-id] anywhere. The
        #     renders exist only in grid view, so a lookup done in list view finds nothing and
        #     looks exactly like "the site has no render for this".
        #   * The choice of view is SHARED BETWEEN TABS. Setting list in one tab and then
        #     opening a brand-new tab gives list again, so the site persists it per browser,
        #     not per page.
        #
        # And the watcher forces /history into LIST view on every one of its ~40-second cycles,
        # for its own row-scraping. So asserting grid once, on navigation, was not enough: the
        # watcher flips it back underneath us, and this function's own reload then reloads INTO
        # list. Asserting it before each attempt costs one cheap evaluate and cannot be undone
        # by anything happening in another tab.
        async def _ensure_grid():
            try:
                await page.evaluate("""() => {
                    const b = [...document.querySelectorAll('button[aria-label]')].find(
                        x => /grid|gallery/i.test(x.getAttribute('aria-label') || ''));
                    if (b && b.getAttribute('aria-pressed') !== 'true') { b.click(); return true; }
                    return false;
                }""")
                await page.wait_for_timeout(700)
            except Exception:
                pass

        await _ensure_grid()

        # The grid is lazy and virtualised: a tile that is far down has not rendered yet, so
        # scroll until it appears rather than concluding it is absent. And when this runs the
        # moment a job finishes, the page in hand was loaded BEFORE that job existed — so a
        # tile that never turns up gets one reload before being given up on.
        data_uri = None
        reloaded = False
        for _attempt in range(8):
            # Twelve seconds per model with nothing asking whether Cancel was pressed,
            # run once per 3D result during the end-of-run backfill.
            if _attempt and _stop_requested():
                return False
            if _attempt:
                await _ensure_grid()   # the watcher may have flipped it back since last look
            # WHAT THE SITE IS SHOWING. The page only COLLECTS; what it means is decided in
            # what_the_tile_is_showing, so the decision is a thing that can be exercised against
            # the site's real strings without a browser.
            srcs = await page.evaluate("""(gid) => {
                const tile = document.querySelector('[data-generation-id="' + gid + '"]');
                if (!tile) return null;
                tile.scrollIntoView({block: 'center'});
                return [...tile.querySelectorAll('img')].map(
                    im => im.currentSrc || im.getAttribute('src') || '');
            }""", generation_id)
            seen = what_the_tile_is_showing(srcs)
            state = (seen or {}).get("state")
            if isinstance(saw, dict) and seen:
                saw.clear()
                saw.update(seen)
            if state == "render":
                data_uri = seen.get("src")
                break
            # A FILE ICON IS A FINISHED ANSWER, not a slow one. The site has decided this
            # container gets an icon rather than a picture — waiting changes nothing, and every
            # second spent waiting is a second the card sits blank.
            if state == "file-icon":
                return False
            data_uri = None if seen is None else ""
            # '' means keep waiting on this tile; None means it is not in the DOM at all —
            # scroll for it, and once, reload in case the page predates the generation.
            if data_uri is None:
                if _attempt >= 2 and not reloaded:
                    reloaded = True
                    try:
                        await page.goto(_want, wait_until="domcontentloaded", timeout=30000)
                        await page.wait_for_timeout(1500)
                        await _ensure_grid()   # a reload comes back in the SAVED view, i.e. list
                    except Exception:
                        pass
                else:
                    await page.mouse.wheel(0, 1400)
            await page.wait_for_timeout(900)

        if not data_uri:
            return False

        import base64 as _b64
        head, _, payload = data_uri.partition(",")
        raw = _b64.b64decode(payload)
        # Only accept an actual JPEG/PNG. An inline SVG placeholder or a 1px spacer would
        # otherwise be cached as this model's result and look like a real render.
        if not (raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n") or len(raw) < 600:
            print(f"  [3d-thumb] the tile held no usable picture ({head[:40]}, {len(raw)} bytes)")
            return False
        with open(out_jpg, "wb") as f:
            f.write(raw)
        return True
    except Exception as e:
        print(f"  [3d-thumb] could not read the site's render: {e}")
        return False


# WHAT A FILE IS, IS DECIDED BY HOW IT STARTS — not by a string found somewhere inside it.
#
# Every raster format announces itself in its first few bytes, and nothing that appears later in
# the file can change what it is. That sounds obvious and the code did not do it: it asked
# whether "<svg" appeared anywhere in the first 2 KB, and cached the file as .svg if it did.
#
# WHAT THAT COST, on the run of 2026-09-09. Three cards showed the broken-picture icon while
# their generations had succeeded perfectly — the owner could open the real image on the site:
#
#     GPT Image v2.5 [Flare]             .svg on disk, 89 50 4E 47 in the file  (PNG)
#     GPT Image v2.5 [Flare] (Edit)      .svg on disk, PNG
#     GPT Image v2.5 [Sunburst] (Edit)   .svg on disk, PNG
#
# These models sign their output with C2PA Content Credentials, and a C2PA manifest sits in a
# JUMBF block immediately after the PNG header — carrying, among other things, a provenance
# ICON declared as image/svg+xml. So "<svg" appeared about 400 bytes into a PNG, the file was
# written as .svg, and the browser was told to parse PNG bytes as XML.
#
# It is only ever the newest models, because C2PA signing is new, which is exactly how this
# hid: every older model cached correctly and the failure arrived with models nobody had a
# baseline for. And it was recorded as `thumbnail_ok: True`, because the download had in fact
# worked — see the check that now compares the name against the bytes.
_RASTER_SIGNATURES = (
    b"\x89PNG\r\n\x1a\n",     # PNG
    b"\xff\xd8\xff",          # JPEG
    b"GIF87a", b"GIF89a",     # GIF
    b"BM",                    # BMP
    b"II*\x00", b"MM\x00*",   # TIFF
)


def _this_really_is_vector_art(data, ctype=""):
    """True only when the bytes themselves are SVG. Never raises."""
    try:
        head = bytes(data[:32])
    except Exception:
        return False
    # A container signature settles it outright, whatever the payload says later on.
    if any(head.startswith(sig) for sig in _RASTER_SIGNATURES):
        return False
    if head[:4] == b"RIFF" and bytes(data[8:12]) == b"WEBP":
        return False
    # Otherwise it has to LEAD with SVG — past a BOM, whitespace, an XML declaration or a
    # doctype, which is everything that legitimately precedes <svg> in a real SVG file.
    text = bytes(data[:2048]).lstrip(b"\xef\xbb\xbf").lstrip()
    while text[:2] in (b"<?", b"<!"):
        end = text.find(b">")
        if end == -1:
            break
        text = text[end + 1:].lstrip()
    if text[:4].lower() == b"<svg":
        return True
    # The server's own word is the last resort, and only when the bytes contradict nothing.
    return "svg" in (ctype or "").lower() and not head.startswith(b"\x89PNG")


async def _cache_thumbnail_local(page, url, key, render_of=None, render_hint=None):
    """Download a result thumbnail into _thumb_cache/<key>.jpg and return its
    LOCAL url ("/_thumb_cache/<key>.jpg", served by server.py's static handler).

    A VIDEO thumbnail (the url is an mp4) is converted to its FIRST FRAME with
    ffmpeg, so the cached copy is always a lightweight STILL image. That is what
    fixes the two issues the user hit: (1) toggling Original/Edit Test is instant
    because the card loads a local file instead of re-downloading over the
    network, and (2) the card's float goes smooth because it renders a plain
    <img> instead of an embedded <video> player (which the compositor animates at
    ~3fps). Returns None on any failure — the caller then just keeps the remote
    url, so this can never make things worse than before."""
    global _FFMPEG_PATH
    try:
        _os.makedirs(_THUMB_CACHE_DIR, exist_ok=True)
        safe = _safe_key(key)
        out_jpg = _os.path.join(_THUMB_CACHE_DIR, f"{safe}.jpg")
        rel = f"/_thumb_cache/{safe}.jpg"
        # A VECTOR RESULT KEEPS ITS OWN NAME, and that was the whole of what was wrong with it.
        #
        # Every Recraft Vector model showed a broken-picture icon. The file had downloaded
        # perfectly — the cached copy on disk begins "<svg version" — but it was written as
        # <key>.jpg, so the browser was told it was a JPEG, found XML, and gave up. Nothing about
        # vector art is undisplayable: an <img> renders SVG natively, at any size, which is
        # rather the point of it. The extension is what carries the type to the browser, so it
        # has to be the real one.
        out_svg = _os.path.join(_THUMB_CACHE_DIR, f"{safe}.svg")
        if _os.path.exists(out_svg) and _os.path.getsize(out_svg) > 0:
            return f"/_thumb_cache/{safe}.svg"
        if _os.path.exists(out_jpg) and _os.path.getsize(out_jpg) > 0:
            return rel
        # A 3D RESULT HAS NO PICTURE TO DOWNLOAD. Its url is the .glb — every field the API
        # offers for a mesh points at the model file itself. The render the site shows is held
        # inline in its history page, so it is read from there instead. Falling through on
        # failure costs nothing: the download below would only fetch the mesh again.
        if render_of:
            if await _capture_3d_render(await _mesh_page(page), render_of, out_jpg,
                                        search_hint=render_hint):
                print(f"  [3d-thumb] took the site's own render for {key}")
                return rel
            # A MESH WHOSE RENDER WE COULD NOT GET IS LEFT WITHOUT A PICTURE HERE. Downloading
            # the site's "thumbnail" for it is worse than nothing: for a mesh that field is
            # either the model file, or — as measured on Tripo3d - Triposplat — OUR OWN INPUT
            # PHOTO at full resolution. 2816×1536, cached and shown as though it were the
            # result. The card looked completely normal and the run looked clean.
            #
            # Returning empty-handed instead lets the end-of-run pass do the two honest things:
            # flag it as "succeeded with no thumbnail, possibly a site problem", and put the
            # photo we uploaded there as an acknowledged last resort rather than a disguise.
            return None
        # SNIFF THE TYPE WITHOUT DOWNLOADING THE WHOLE THING.
        #
        # These URLs carry no file extension, so the only way to tell an image from a video
        # is the response's content-type — and this used to learn that by fetching the
        # entire body first. For a video "thumbnail" that means transferring the whole
        # video: measured in this cache, an average of 17 MB per result with one file at
        # 152 MB. That transfer, repeated per model, is where the end of a run actually
        # went. Nothing about it was waiting for the site to render anything.
        #
        # A range request for the first 64 KB is enough to read the headers, and is also
        # all an image of sane size needs.
        resp = await page.request.get(url, timeout=30000,
                                      headers={"Range": "bytes=0-65535"})
        if resp.status not in (200, 206):
            return None
        head = await resp.body()
        if not head:
            return None
        ctype = (resp.headers.get("content-type") or "").lower()
        # 206 means the server honoured the range, so this is only part of the file. 200
        # means it ignored it and sent everything, which for an image is fine.
        _partial = resp.status == 206
        data = head
        _u = url.lower().split("?")[0]
        is_video = "video" in ctype or _u.endswith((".mp4", ".webm", ".mov", ".m4v"))
        is_image = ctype.startswith("image/") or _u.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"))
        # AN ANIMATED IMAGE IS A VIDEO, for our purposes. Measured on LTX 2.3 : 22B
        # (Reference): the site returned an animated GIF, this matched is_image, and the file
        # was cached AS-IS under a .jpg name — 92 MB of animation, decoded and played inside a
        # card that is 196 pixels wide, on a grid of sixty of them. A thumbnail is meant to be
        # a light still; that one weighed more than every real thumbnail in the cache put
        # together.
        # Routing it through the same first-frame grab as a video costs a couple of hundred
        # kilobytes and produces exactly what the card wants. The GIF signature is checked
        # rather than the extension, because the URL carries no extension at all — the file
        # name in the header said .jpg while the bytes said GIF8.
        if is_image and (head[:4] == b"GIF8" or "gif" in ctype
                         or head[:12].find(b"WEBPVP8X") != -1):     # VP8X = animated WebP
            is_video, is_image = True, False
            print(f"  [thumb] {key}: the site returned an animated image — taking its first "
                  f"frame instead of caching the animation")
        if not is_video and not is_image:
            # Audio, or a genuine mesh file, or anything else with no still to make — don't
            # cache
            # garbage as a .jpg (that's what wiped the audio card's icon). Leave it
            # so the card keeps its audio/3D icon.
            return None
        if is_video:
            if _FFMPEG_PATH is None:
                _FFMPEG_PATH = _find_ffmpeg() or ""
            if not _FFMPEG_PATH:
                return None   # no ffmpeg → can't make a still; caller keeps remote <video>
            # The frame grab and the hover clip both live at module level (below
            # _safe_key) so a test can drive them against real video files — nested in
            # here they were reachable only through a live run against the site.
            out_mp4 = _os.path.join(_THUMB_CACHE_DIR, f"{safe}.mp4")
            if not await grab_representative_frame(url, out_jpg, 30, label=key):
                # FALL BACK to the old way — download it and read from disk.
                #
                # Needed because streaming can legitimately fail: an ffmpeg build without
                # https support, or an mp4 whose index sits at the END of the file, which
                # cannot be decoded from the front. Rare, and worth one slow path rather
                # than a card with no picture.
                #
                # The range-sniffed bytes are not reusable here (they are only the head), so
                # this refetches in full — the same cost as before, now only in the
                # exceptional case instead of every time.
                src = _os.path.join(_THUMB_CACHE_DIR, f"{safe}.src")
                try:
                    _full = await page.request.get(url, timeout=120000)
                    if _full.status != 200:
                        return None
                    _body = await _full.body()
                    if not _body:
                        return None
                    with open(src, "wb") as _f:
                        _f.write(_body)
                    _got = await grab_representative_frame(src, out_jpg, 25, label=key)
                    if _got:
                        # Cut the hover clip from the copy we already have, rather than
                        # reaching over the network a third time for the same video.
                        await remux_preview_clip(src, out_mp4, 25)
                finally:
                    try: _os.remove(src)
                    except Exception: pass
                if not _got:
                    return None
            else:
                await remux_preview_clip(url, out_mp4, 25)
        else:
            # An IMAGE has to be complete. If the server honoured the range request then
            # `data` is only the first 64 KB, and writing that produces a truncated,
            # unreadable file — a card showing a broken image, which is worse than one
            # showing the remote copy. Refetch in full in that case; images are small, so
            # this costs almost nothing, and it is skipped entirely when the server ignored
            # the range and already sent everything.
            if _partial:
                _full = await page.request.get(url, timeout=60000)
                if _full.status != 200:
                    return None
                data = await _full.body()
                if not data:
                    return None
            # SVG IS TEXT, so none of the raster handling applies to it: there is nothing to
            # decode and nothing to shrink. Putting it through the shrink step would either fail
            # outright or turn a resolution-independent file into a small fixed bitmap, which is
            # the one thing vector art exists in order not to be.
            if _this_really_is_vector_art(data, ctype):
                with open(out_svg, "wb") as _f:
                    _f.write(data)
                return f"/_thumb_cache/{safe}.svg"
            with open(out_jpg, "wb") as _f:
                _f.write(data)
            await _shrink_if_oversized(out_jpg)
        return rel
    except Exception:
        return None


# Enough of a JPEG to reach its size marker. It sits within the first few KB of every real
# file; reading more would not help and reading the whole file is what this exists to avoid.
_JPEG_HEADER_SCAN = 65536


def _the_name_must_match_the_bytes(local_url, model_name=""):
    """Rename a cached still whose extension contradicts its own content. Returns the url to use.

    THE LAST LINE OF DEFENCE, and the one that was missing. A thumbnail written under the wrong
    extension downloads perfectly, records `thumbnail_ok: True`, and shows the browser's broken
    -picture icon — so the run reports a clean success and the card is empty. That has now
    happened twice for two unrelated reasons: an SVG written as .jpg (every Recraft Vector
    model), and a C2PA-signed PNG written as .svg (the GPT Image v2.5 family, 2026-09-09).
    Both were fixed at the point of decision, and both would have been caught here.

    It lives at set_local_thumb for the same reason the size bound does: every path that fills
    the cache passes through it by construction, so a new caching route cannot miss it by not
    knowing it exists. Best-effort and silent about files it cannot read — never raises, and
    never turns a cosmetic problem into a failed run."""
    try:
        if not local_url:
            return local_url
        path = _os.path.join(_THUMB_CACHE_DIR, _os.path.basename(str(local_url)))
        if not _os.path.exists(path):
            return local_url
        with open(path, "rb") as _f:
            head = _f.read(2048)
        if not head:
            return local_url
        is_vector = _this_really_is_vector_art(head)
        ext = _os.path.splitext(path)[1].lower()
        want = ".svg" if is_vector else ".jpg"
        # .jpg is this cache's name for ANY raster — png, webp and gif bytes all live under it
        # already and browsers render them. Only the vector/raster split is worth correcting.
        if ext == want or (not is_vector and ext in (".jpg", ".jpeg", ".png", ".webp", ".gif")):
            return local_url
        fixed = _os.path.splitext(path)[0] + want
        _os.replace(path, fixed)
        print(f"  [thumb] {model_name or _os.path.basename(path)}: the cached file was named "
              f"{ext} and its bytes are {'vector' if is_vector else 'a raster image'} — "
              f"renamed to {want} so the card can actually show it")
        return "/_thumb_cache/" + _os.path.basename(fixed)
    except Exception:
        return local_url


# WHAT COUNTS AS A SUCCESS is decided once, in oa_verdicts — a leaf, because slack_notify and the
# scheduled runner count verdicts too and neither may import this module. print_summary below
# uses the same two predicates every other counter uses; see the module's docstring for the
# false green that made this necessary.
from oa_verdicts import is_a_confirmed_success, is_unconfirmed  # noqa: E402


def _bound_the_cached_still(local_url, max_px=560, cap_bytes=400_000):
    """Cap a cached still on its long edge, wherever it came from. Best-effort; never raises.

    _shrink_if_oversized has done this correctly for months and was wired into exactly ONE of
    the paths that fill _thumb_cache. The others — the 3D render capture, and the copy of our
    own input used when the site never produced a preview — wrote whatever they had. Measured
    on the finished run of 31 August, after the remote stills were dealt with:

        90 cached stills, 396.8 MB decoded if all were on screen
        heaviest  33.5 MB  3824x2192
                  33.2 MB  3840x2160
                  18.7 MB  2160x2160

    Four hundred megabytes of pictures for cards 171 pixels wide, and the reason I called the
    remote fix complete when it was half of one: I sampled the first few cached stills, saw
    560px, and assumed the rest were too.

    So the bound lives HERE, at set_local_thumb, which every path calls by construction — a
    new caching route cannot miss it by not knowing about it. Synchronous on purpose: the
    common case is a header read of a few dozen bytes on a picture that is already small, and
    the alternative is three call sites that each have to remember.
    """
    try:
        if not local_url or not str(local_url).endswith(('.jpg', '.jpeg', '.png', '.webp')):
            return
        path = _os.path.join(_THUMB_CACHE_DIR, _os.path.basename(str(local_url)))
        if not _os.path.exists(path):
            return
        if _os.path.getsize(path) <= cap_bytes and not _image_is_wider_than(path, max_px):
            return
        global _FFMPEG_PATH
        if _FFMPEG_PATH is None:
            _FFMPEG_PATH = _find_ffmpeg() or ""
        if not _FFMPEG_PATH:
            return
        tmp = path + ".bound.jpg"
        import subprocess as _sp
        _sp.run([_FFMPEG_PATH, "-y", "-loglevel", "error", "-i", path,
                 # The LONG edge, whichever it is — see _shrink_if_oversized, where a
                 # width-only bound left every portrait still at full height.
                 "-vf", (f"scale='if(gt(iw,ih),min({max_px},iw),-2)'"
                         f":'if(gt(iw,ih),-2,min({max_px},ih))':flags=lanczos"),
                 "-frames:v", "1", "-q:v", "4", tmp],
                stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, timeout=25)
        # ONLY IF IT ACTUALLY HELPED. A re-encode that came out larger, or produced nothing,
        # leaves the original alone: a thumbnail is a nicety and must never cost a result.
        if _os.path.exists(tmp) and 0 < _os.path.getsize(tmp) < _os.path.getsize(path):
            _os.replace(tmp, path)
        elif _os.path.exists(tmp):
            _os.remove(tmp)
    except Exception:
        pass


def _image_is_wider_than(path, max_px):
    """Is this JPEG/PNG wider or taller than max_px? Read from the header, never decoded.

    A few dozen bytes answers it. Decoding to ask would spend exactly the memory the question
    exists to save, and this runs on every cached thumbnail. Unknown or unreadable → False, so
    a format this cannot parse is left alone rather than needlessly re-encoded.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                w, h = _struct.unpack(">II", head[16:24])
                return max(w, h) > max_px
            # A WEBP WEARING A .jpg NAME. The cache writes every still as "<key>.jpg" whatever
            # the site actually served, so the extension says nothing. One 920x920 WebP sat in
            # the cache reading as "cannot tell" — 3.4 MB decoded, left alone because the first
            # two bytes were not a JPEG's. Its size lives in the RIFF header in three different
            # places depending on which encoding it is, and all three are a handful of bytes in.
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                chunk = head[12:16]
                if chunk == b"VP8X":                       # extended: 24-bit canvas size
                    w = int.from_bytes(head[24:27], "little") + 1
                    h = int.from_bytes(head[27:30], "little") + 1
                    return max(w, h) > max_px
                if chunk == b"VP8 ":                       # lossy: 14-bit dimensions
                    w = int.from_bytes(head[26:28], "little") & 0x3FFF
                    h = int.from_bytes(head[28:30], "little") & 0x3FFF
                    return max(w, h) > max_px
                if chunk == b"VP8L":                       # lossless: packed into four bytes
                    bits = int.from_bytes(head[21:25], "little")
                    return max((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1) > max_px
                return False
            if head[:2] != b"\xff\xd8":
                return False
            # THE SIZE MARKER IS NOT ALWAYS NEAR THE FRONT, and reading a fixed window assumed
            # it was. This slurped the first 64 KB and searched inside it; on a cached still
            # from the run of 31 August the SOF marker sat at byte 193,246 — behind a very large
            # leading segment — so the scan fell off the end, the function returned its "cannot
            # tell" answer of False, and a 1024x1024 picture was left alone as if it were small.
            #
            # THAT IS WHY THE CACHE WAS NEVER BOUND. _shrink_if_oversized asks this before it
            # does anything, so every still whose header sat deep was skipped by the one path
            # that did call it. Four survived the sweep of the whole cache at 1024x1024,
            # 1360x768, 1024x576 and 920x920 — all under the byte cap, all past the window.
            #
            # Walked by SEEKING the segment chain instead: each hop reads four bytes and jumps
            # by the length the segment declares, so the offset does not matter and the cost
            # does not change — about ten tiny reads whether the marker is at 200 bytes or
            # 200,000. The scan is still bounded, by SEGMENTS rather than by bytes, so a
            # corrupt chain cannot spin.
            fh.seek(2)
            for _hop in range(256):
                b = fh.read(2)
                if len(b) < 2 or b[0] != 0xFF:
                    return False
                marker = b[1]
                if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    continue
                if marker == 0xDA:          # start of scan — the header is behind us
                    return False
                ln = fh.read(2)
                if len(ln) < 2:
                    return False
                seglen = _struct.unpack(">H", ln)[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                              0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    sof = fh.read(5)
                    if len(sof) < 5:
                        return False
                    h, w = _struct.unpack(">HH", sof[1:5])
                    return max(w, h) > max_px
                if seglen < 2:
                    return False
                fh.seek(seglen - 2, 1)
    except Exception:
        pass
    return False


async def _shrink_if_oversized(path, cap_bytes=400_000, max_px=560):
    """Re-encode a cached still that is far larger than a 196px card can use.

    MEASURED, not assumed: 53 cached thumbnails came to 147 MB. One was a 92 MB animated GIF
    (fixed separately, at the point it is classified), and the next was a 27.6 MB PNG — a full
    resolution result image, stored whole and then drawn into a card 196 pixels wide, sixty at
    a time. That is the compositor decoding tens of megabytes per card on every scroll and
    every theme toggle, for pixels nobody can see.

    Anything over the cap is re-encoded to a JPEG bounded on its long edge. Under the cap it is
    left exactly as it is — most real thumbnails are already small, and re-encoding them would
    only lose quality for nothing.

    BYTES ARE THE WRONG GATE ON THEIR OWN, and the run of 30 August is what showed it. A card
    costs FOUR BYTES PER PIXEL once decoded, however well the file compressed: a 1024x1024 JPEG
    weighing 233 KB sails under a 400 KB cap and still costs 4 MB of memory in a card 196 pixels
    wide. Eighty-seven of them cached from one run measured 168 MB of decoded pixels, and the
    renderer died with "Out of Memory" on a run that had already finished.
    So a picture wider than the cap is re-encoded whatever it weighs. 560 is deliberately not
    196: this app is used on a 4K panel where the same card is drawn at twice the pixels, and
    the grid's own `minmax(146px, 1fr)` lets a card grow past 250 on a wide window.

    Best-effort throughout: no ffmpeg, a failed encode or a result that somehow came out larger
    all leave the original in place. A thumbnail is a nicety and must never fail a result."""
    global _FFMPEG_PATH
    try:
        if not _os.path.exists(path):
            return
        _wide = _image_is_wider_than(path, max_px)
        if _os.path.getsize(path) <= cap_bytes and not _wide:
            return
        if _FFMPEG_PATH is None:
            _FFMPEG_PATH = _find_ffmpeg() or ""
        if not _FFMPEG_PATH:
            return
        before = _os.path.getsize(path)
        tmp = path + ".small.jpg"
        proc = await asyncio.create_subprocess_exec(
            _FFMPEG_PATH, "-y", "-loglevel", "error", "-i", path,
            # THE LONG EDGE, WHICHEVER IT IS. This read `scale='min(560,iw)':-2`, which bounds
            # the WIDTH — so a portrait still went through it unchanged: 560x996 is already
            # within 560 wide and stays 996 tall, which is 2.1 MB decoded for a card 130 pixels
            # high. Nine of the eighty-seven stills from one run were exactly that shape, and
            # this function's own first line has always said "bounded on its long edge".
            "-vf", (f"scale='if(gt(iw,ih),min({max_px},iw),-2)'"
                    f":'if(gt(iw,ih),-2,min({max_px},ih))':flags=lanczos"), "-frames:v", "1",
            "-q:v", "4", tmp,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            await asyncio.wait_for(proc.wait(), timeout=25)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        if _os.path.exists(tmp) and 0 < _os.path.getsize(tmp) < before:
            _os.replace(tmp, path)
            print(f"  [thumb] {_os.path.basename(path)}: {before/1e6:.1f} MB → "
                  f"{_os.path.getsize(path)/1e3:.0f} KB")
        elif _os.path.exists(tmp):
            _os.remove(tmp)
    except Exception:
        pass


async def _backfill_all_result_urls(page, dashboard, budget_s=900):
    """EXPERIMENTAL (result links): after a run, poll the generations API for
    every confirmed-success model's result + thumbnail URL until each one exists,
    or a (generous) time budget elapses. This is what makes the thumbnails
    reliable: VIDEO poster thumbnails render seconds-to-a-minute+ AFTER the job
    completes, so a single fetch at success time misses them. The user's stance
    is "however long it takes, as long as they ALL populate", hence the long
    budget + relentless retry. Runs while the run's session is still alive (right
    after phase='complete', before the browser closes); the frontend's run_log
    polling shows each thumbnail the instant it lands.

    Matches each model's OWN generation by its stored queue_id (so same-site-name
    variants never share a picture). Bails immediately if a NEW run claims the
    automation flag (so it never holds the browser_profile lock away from a fresh
    run) or on a stop request."""
    name_to_search, name_to_type = {}, {}
    try:
        for m in load_models():
            name_to_search[m['name']] = m.get('platform_name') or m['name']
            name_to_type[m['name']] = (m.get('type') or '').upper()
    except Exception:
        pass

    def _search_for(nm):
        # Site's own model name; fall back to the internal name minus our
        # [I2V]/[T2V]/… input-type suffix, which never appears on the site.
        return name_to_search.get(nm) or _site_search_term(nm)

    def _is_visual(nm):
        # Image/video results reliably grow a thumbnail, but a VIDEO poster can
        # render a minute+ after the job finishes — so these must retry
        # relentlessly (the user's "however long it takes, just populate them").
        # Everything else (audio, 3D) either has its thumbnail immediately or
        # never, so it gets the give-up cap below — that's what stops the app
        # freezing on a result that will never grow one.
        return name_to_type.get(nm) in ('T2V', 'I2V', 'V2V', 'T2I', 'I2I')

    _running_flag = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "automation_running.flag")
    start = time.time()
    _cache_tried = set()   # (name, phase) we've finished with — cached, or given up.
    _mesh_tries = {}       # (name, phase) → looks taken for a mesh render (see below)
    _fetch_tries = {}      # (name, phase) → times we've looked for its thumbnail.
    # Same allowance as audio/3D — about 30 seconds — and deliberately not more.
    #
    # What this loop chases is a LOCAL COPY of each preview. The cards are already showing
    # the site's own image by then, so a run can look completely finished on screen while
    # this is still working, and the user has no way to see what it is waiting for. That is
    # exactly what was reported: thumbnails visibly populated, and still a five-minute wait
    # "for no reason".
    #
    # A longer allowance for video/image was the previous attempt at this. It was better
    # than unlimited but still bought time nobody could perceive a benefit from, while the
    # browser close, the completion popup, the Slack report and the environment handback all
    # waited behind it. If a local copy has not arrived in 30 seconds, the card keeps using
    # the remote image and the run ends.
    _GIVE_UP_VISUAL = 5
    _GIVE_UP_AFTER = 5     # for NON-visual results only (audio/3D). Audio with a
                           # real waveform image still gets cached on try 1; audio
                           # with none falls back to its icon after this — instead
                           # of holding the session open for the whole 900s budget
                           # (which is what froze the app + blocked the edit run).
    while time.time() - start < budget_s:
        if _stop_requested() or _os.path.exists(_running_flag):
            break   # stop requested, or a new run started — free the browser
        # A success is "done" once it has a LOCAL cached still (local_thumb) OR
        # we've given up on it (see _cache_tried). Cover BOTH the original run
        # AND the edit-test pass. Nothing is hard-skipped — audio is attempted
        # too, so a real audio thumbnail still shows.
        def _needs(store, ph):
            return [nm for nm, r in list(store.items())
                    if r.get('status') in ('success', 'success_pending')
                    and not r.get('local_thumb')
                    and (nm, ph) not in _cache_tried]
        todo = [(nm, 'main') for nm in _needs(dashboard.results, 'main')] + \
               [(nm, 'edit') for nm in _needs(dashboard.edit_results, 'edit')]
        if not todo:
            break
        for nm, _ph in todo:
            try:
                _st = dashboard.edit_results if _ph == 'edit' else dashboard.results
                _qid = (_st.get(nm) or {}).get('queue_id')
                th = (_st.get(nm) or {}).get('thumbnail_url')
                if not th:   # remote thumbnail not fetched yet — get it first
                    _fetch_tries[(nm, _ph)] = _fetch_tries.get((nm, _ph), 0) + 1
                    dl, th = await _fetch_generation_result_url(page, _search_for(nm), queue_id=_qid)
                    if dl or th:
                        dashboard.set_result_url(nm, dl, th, phase=_ph)
                    # AND IF THE SITE SAYS THAT GENERATION FAILED, SAY SO.
                    #
                    # A model the watcher gave up on is left "unconfirmed", which is honest at
                    # the time — it really had no answer. But this pass then fetches the very
                    # record the answer was on, and used to read everything except the part
                    # that said it had failed. Qwen Image v3 finished a run as unconfirmed,
                    # carrying a thumbnail taken from a generation the site had already failed:
                    # every attempt sat queued for sixteen minutes and then failed with "We're
                    # having trouble processing your request".
                    #
                    # Only ever turns UNCONFIRMED into FAILED. A confirmed success is not
                    # revisited — that verdict came from the watcher watching it happen — and
                    # nothing here can promote a failure into a success.
                    _verdict = site_verdict_for(_search_for(nm), queue_id=_qid)
                    if _verdict and (_st.get(nm) or {}).get('status') == 'success_pending':
                        print(f"  [backfill] {nm}: the site did answer after all — it failed "
                              f"({_verdict[:80]})")
                        (dashboard.update_edit if _ph == 'edit' else dashboard.update)(
                            nm, 'failed', error=_verdict,
                            duration=(_st.get(nm) or {}).get('duration'))
                if th:
                    # Download + (for video) frame-grab into a local still image. For a 3D
                    # result there is nothing to download — its record id lets the site's own
                    # inline render be read off the history page instead.
                    _local = await _cache_thumbnail_local(
                        page, th, _qid or nm,
                        render_of=(_LAST_RECORD_ID.get(str(_qid))
                                   or _LAST_RECORD_ID.get(_search_for(nm))),
                        render_hint=_search_for(nm))
                    if _local:
                        dashboard.set_local_thumb(nm, _local, phase=_ph)
                        # Derived from the same key as the still, so there is nothing to keep
                        # in step — it is either on disk beside it or it isn't.
                        _clip = local_clip_for(_qid or nm)
                        if _clip:
                            dashboard.set_local_clip(nm, _clip, phase=_ph)
                    # A MESH GETS MORE THAN ONE LOOK. For everything else one attempt is the
                    # right call — the picture is either downloadable or it is not. A mesh
                    # render is read off a live page instead, so a single miss can be nothing
                    # more than the tile not having arrived yet, and writing it off after one
                    # try is what leaves a card on the photo that went in. Bounded, because
                    # the loop must still end.
                    _mesh = bool(_LAST_RECORD_ID.get(str(_qid))
                                 or _LAST_RECORD_ID.get(_search_for(nm)))
                    if _local or not _mesh:
                        _cache_tried.add((nm, _ph))   # done: cached, or nothing more to try
                    else:
                        _mesh_tries[(nm, _ph)] = _mesh_tries.get((nm, _ph), 0) + 1
                        if _mesh_tries[(nm, _ph)] >= 3:
                            print(f"  [3d-thumb] {nm}: no render after 3 looks — keeping the "
                                  f"input image on the card")
                            _cache_tried.add((nm, _ph))
                elif _fetch_tries.get((nm, _ph), 0) >= (
                        _GIVE_UP_AFTER if not _is_visual(nm) else _GIVE_UP_VISUAL):
                    # No thumbnail after several tries — give up on this one so it stops
                    # holding the session open. The card keeps its audio/3D icon, or goes
                    # without a picture.
                    #
                    # Visual results (video/image) used to be exempt from this, on the
                    # reasoning that their poster can lag and should be waited for. The
                    # effect was the opposite of reliability: marking a model here is the
                    # ONLY way it leaves the to-do list, so one video whose poster never
                    # rendered kept the list non-empty and the loop ran the full five-minute
                    # ceiling EVERY time — and there is almost always one. The user
                    # reported it waiting five minutes regardless, and was right; reading
                    # this loop and concluding it exited early was wrong, because that exit
                    # was unreachable for the case that actually occurs.
                    #
                    # Visual results now get a much longer allowance than audio/3D
                    # (_GIVE_UP_VISUAL, ~90s vs ~30s) rather than an unlimited one, so a
                    # slow poster is still caught and a missing one costs a card its picture
                    # instead of costing the run minutes.
                    #
                    # BUT NEVER LEAVE A GREEN CARD WITH NOTHING TO OPEN. Giving up on the
                    # PICTURE is right; giving up on the LINK is not, and the two were the
                    # same act. The link is not per-generation — it is a search into the
                    # site's own history page, which needs no record found at all — yet it
                    # was thrown away whenever the exact generation could not be matched.
                    #
                    # Reported from the board: an audio card, green and confirmed, showing
                    # nothing. Its whole record was status, duration and a queue id — no
                    # link, so there was nothing to click even though the generation exists
                    # and the history page can find it. One of forty-one on that run, and it
                    # will be an audio one every time, because audio never grows the
                    # thumbnail this loop waits for.
                    if not (_st.get(nm) or {}).get('result_url'):
                        try:
                            _fallback = (f"{BASE_URL}/history?search="
                                         f"{_up.quote(_site_search_term(nm))}")
                            dashboard.set_result_url(nm, _fallback, None, phase=_ph)
                            print(f"  [backfill] {nm}: no picture to cache, so the card gets "
                                  f"a link to its generation in the history instead")
                        except Exception:
                            pass
                    _cache_tried.add((nm, _ph))
            except Exception:
                pass
        if not _needs(dashboard.results, 'main') and not _needs(dashboard.edit_results, 'edit'):
            break
        # THE CLEANUP HAS TO HEAR A CANCEL TOO. This is the end-of-run picture backfill,
        # and it is what made Cancel feel endless: the run stopped generating promptly and
        # then this went on for minutes, because the only stop check was at the top of the
        # outer pass and one pass can spend twelve seconds per 3D model plus this sleep.
        # Reported as "i just dont want to have to wait for a clean up that takes forever".
        if await _sleep_unless_stopped(6):
            break
    # Order matters: decide what has no picture BEFORE substituting one, or every card has one.
    _flag_missing_result_previews(dashboard)
    await _fall_back_to_what_we_uploaded(dashboard)
    await close_mesh_page()   # the tab that reads mesh renders has no work left
    _remaining = sum(1 for r in list(dashboard.results.values()) + list(dashboard.edit_results.values())
                     if r.get('status') in ('success', 'success_pending') and not r.get('local_thumb'))
    print(f"  [result-links] backfill done — {_remaining} success(es) still without a thumbnail"
          if _remaining else "  [result-links] backfill done — every success has its result thumbnail")
