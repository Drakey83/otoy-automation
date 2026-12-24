"""The catalogue's routes: what models exist, which are queued, and in what order.

TWELVE ROUTES AND THE TWO HELPERS THEY NEED, lifted out of a request handler that had grown to
1,823 lines and fifty-seven methods. Nothing here changed on the way: the same methods, in the
same order, with the same comments. They are a base class the handler inherits, because they are
genuinely request handlers — they need `self._ok`, `self._body` and the conditional-request
helpers, which are the handler's own job. Free functions taking a handler argument would be the
same coupling wearing a disguise.

THE EXPENSIVE THING IN HERE is the catalogue file: 5.6MB, 1,147 models, read and written by
several of these. `_catalog_for_ui` caches the trimmed view against the file's own timestamp so
the interface's two-second poll costs a stat() when nothing has changed, and `_apply_queue_order`
exists so a burst of card clicks can settle into ONE write of it rather than one per click.
"""
import json
import os

import environment_config as _env_cfg
import server_state as _state
from server_state import (  # noqa: F401
    _atomic_write_json, _discovered_file, _models_lock,
    write_machine_json as _write_machine_json,
)
from server_runlog import _forget_results_for

# What the interface actually reads off a model. Everything else in the record belongs to the
# engine — the form widgets, the URL path it submits to — and is 95% of the file's size.
_UI_MODEL_FIELDS = ("name", "platform_name", "type", "active", "profile",
                    "popular", "favorited", "unpublished", "thumbnail", "hint")

_catalog_cache = {}          # path -> (mtime_ns, size, trimmed payload)

def _model_costs_file():
    """Path to the CURRENTLY ACTIVE environment's cost cache (see
    _record_model_cost/COSTS_FILE in otoy_automation.py). Re-resolved on every
    call, same reasoning as _discovered_file() below — and environment-scoped
    (fixed 2026-07-10) since Dev/Beta-Prod/Production can have independent
    credit pools and different per-model prices; costs must never leak across
    environments. Read fresh here (not via run_log.json's `costs` snapshot) so
    the pre-run estimate reflects the CURRENT active queue, not whichever
    queue happened to be active during the last save."""
    return _env_cfg.costs_file_path()


def _catalog_for_ui(path):
    """The active catalog, hidden models removed and trimmed to what the UI renders.

    Keyed on the file's timestamp AND size, not just the timestamp: two writes inside one
    filesystem tick are rare but a stale catalog served forever is not a bug worth risking for
    one stat() field."""
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return {"last_scan": None, "models": []}, None

    hit = _catalog_cache.get(path)
    if hit and hit[0] == key:
        return hit[1], _env_cfg.etag_for_stat(st)

    with _models_lock:
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return {"last_scan": None, "models": []}, None

    trimmed = _trim_for_ui(raw)
    _catalog_cache.clear()       # one environment is active at a time; never grow past it
    _catalog_cache[path] = (key, trimmed)
    return trimmed, _env_cfg.etag_for_stat(st)      # body and tag from the SAME stat (A23)


def _trim_for_ui(raw):
    """The catalogue as the interface renders it: hidden models out, engine-only fields out."""
    return {
        "last_scan": raw.get("last_scan"),
        "models": [{k: m[k] for k in _UI_MODEL_FIELDS if k in m}
                   for m in raw.get("models", []) if not m.get("hidden")],
    }


def _write_catalogue(path, data):
    """Write the catalogue and seed the poll cache with what was just written (B34, 2026-09-10).

    A card click read 3.7 MB, wrote 3.4 MB, and then the very next poll read and trimmed all
    ~1,200 models again because the file's (mtime, size) key had moved. The routes already hold
    the dict the file was made from, so its trimmed form is the body the poll would compute -
    seeded under the STAT OF THE FILE JUST WRITTEN, which the writer returns from the temp file
    before the rename (the rename keeps the timestamps). If another process rewrites the file in
    between, its stat differs and the poll misses the cache and parses, which is the safe way to
    be wrong; the tag the poll sends still comes from the poll's own stat (A23).

    The brief also proposed a server-side coalescing window for bursts of clicks. REFUSED: the
    interface already coalesces a burst into one write, and a window that answers before the
    write lands can hand a Claude command or a second window the catalogue WITHOUT the click -
    the add-revert class of 2026-07-05."""
    written = _write_machine_json(path, data)
    if written is not None and written is not True:
        _catalog_cache.clear()
        _catalog_cache[path] = ((written.st_mtime_ns, written.st_size), _trim_for_ui(data))
    return written


class ModelRoutes:
    def _get_model_costs(self):
        """{model_name: {estimated, measured_at}} — the CURRENTLY ACTIVE
        environment's cost cache, read fresh from disk (no in-memory
        staleness) for the pre-run cost estimate.

        POLLED EVERY FIVE SECONDS FOR AS LONG AS THE APP IS OPEN, and costs only change when a
        run finishes — so on an eight-hour run this read, parsed, re-serialised and sent the
        whole cache roughly six thousand times to say the same thing. The browser already had
        an answer: the hook keeps the last raw response and drops it when it matches, which
        fixed the re-render but not the work, because the work happens before the comparison.

        Answering with an ETag moves the comparison to the right end. The file's own timestamp
        and size say whether anything changed, so an unchanged poll costs one os.stat and a
        header — no read, no parse, no body."""
        try:
            path = _model_costs_file()
            if self._answered_not_modified(self._file_etag(path)):
                return
            # BODY AND TAG FROM ONE SNAPSHOT. This used to stat again AFTER the read; a rewrite
            # in between paired the new tag with the old body, and the next poll's 304 kept the
            # stale costs in the browser until the file changed again (A23, 2026-09-10).
            costs, etag = self._json_at_its_etag(path, {})
            self._ok(costs if isinstance(costs, dict) else {}, etag=etag)
        except Exception as e:
            self._error(str(e))

    def _save_my_favorites(self):
        """Replace this machine's starred-model list with the array in the body.

        A whole-list replace rather than an add/remove, because the interface always knows the full set and a delta would need a conflict rule nobody would ever exercise."""
        try:
            names = self._body()
            if not isinstance(names, list):
                self._error("body must be a JSON array of names", status=400)
                return
            dest = os.path.join(_state.BASE_DIR, "my_favorites.json")
            _atomic_write_json(dest, names)
            # `self._send_json(...)` — a method that exists NOWHERE in this codebase, and is not
            # on SimpleHTTPRequestHandler or BaseHTTPRequestHandler either. It was left behind by
            # the server split. Line 115 wrote the file, this line raised AttributeError, and the
            # bare except below turned it into an HTTP 500 — so starring a model SUCCEEDED and
            # reported failure. Invisible because the caller ends in `.catch(() => {})`.
            #
            # Found by a structural review, twice, before it was actually fixed: the first time it
            # was reported I read the line, said I would fix it, and did not.
            self._ok({"ok": True, "count": len(names)})
        except Exception as e:
            # Was send_error, which writes an HTML page. This was the only route in the file that
            # did, so the interface received markup where it expected an object and the real
            # message was lost to a JSON parse failure.
            self._error(str(e))

    @staticmethod
    def _apply_queue_order(data, order):
        """Put the named models first, in that order, keeping everyone else behind them.

        ONE COPY, ASKED BY BOTH ROUTES. Activating a model is supposed to land it at the end of
        the queue, and only the single-toggle route knew how — which is precisely why the bulk
        route could not be used for a burst of toggles, and why a burst cost one full rewrite of
        a 5.6MB file per click."""
        if not order:
            return
        by_name = {m["name"]: m for m in data.get("models", [])}
        named = set(order)
        data["models"] = ([by_name[n] for n in order if n in by_name]
                          + [m for m in data.get("models", []) if m["name"] not in named])

    def _save_models(self):
        """Set exactly which models are active, from `{"active": [names]}`.

        THE BODY IS REQUIRED, and that is a safety property rather than strictness for its own sake: the active set is taken from the body wholesale, so an absent body read as `{}` would deactivate the entire catalogue."""
        try:
            payload = self._body()

            with _models_lock:
                if os.path.exists(_discovered_file()):
                    with open(_discovered_file(), encoding="utf-8") as f:
                        data = json.load(f)
                else:
                    data = {"models": []}

                was_active = {m["name"] for m in (data.get("models") or []) if m.get("active")}
                active_set = set(payload.get("active", []))
                for model in data.get("models", []):
                    model["active"] = model["name"] in active_set

                # Ordering too, so a burst of toggles can settle here instead of paying for one
                # whole-file rewrite each.
                self._apply_queue_order(data, payload.get("order"))
                _write_catalogue(_discovered_file(), data)

            # Anything added to or removed from the queue must not keep the last run's card.
            _forget_results_for(was_active ^ active_set, why="the queue was changed")
            self._ok({"saved": len(active_set)})
        except Exception as e:
            self._error(str(e))

    def _toggle_model(self):
        """Set a single model's active flag without touching any other model.
        Optional `order` (list of names) reorders the active set in the SAME
        read-modify-write pass — the frontend uses this when activating a
        model so it lands at the end of the queue. This used to be two
        separate requests (toggle-model then reorder-models), each doing its
        own full read+write of the model file (4MB+ in this catalog) — that
        left a real window between the two where the model was active but
        not yet repositioned, long enough for a poll to observe it (worse
        once every request here was independently paying a ~2s localhost
        DNS-fallback tax — see main.cjs's loadURL comment). Combining into
        one write removes that window entirely rather than just shrinking it."""
        try:
            payload = self._body()
            name   = payload.get("name", "")
            active = bool(payload.get("active", False))
            order  = payload.get("order")

            if not name:
                self._error("name is required"); return

            with _models_lock:
                if not os.path.exists(_discovered_file()):
                    self._error("models_discovered.json not found"); return
                with open(_discovered_file(), encoding="utf-8") as f:
                    data = json.load(f)

                found = False
                for m in data.get("models", []):
                    if m["name"] == name:
                        m["active"] = active
                        found = True
                        break

                if not found:
                    # NOT ADDED. This used to append {"name", "active"} for a name the catalogue
                    # lacked - a row with no type, no platform_name, no profile. Discovery reads
                    # m["type"] on every row when it starts, so one such row crashed every
                    # discovery until somebody deleted it (A24, 2026-09-10). The only caller
                    # toggles names from its own list, which can be a few seconds stale after a
                    # delete, a rewrite or an environment switch; a stale name gets a clear
                    # error instead of a poisoned catalogue.
                    self._error(f"{name} is not in this environment's catalogue - refresh and try again")
                    return

                self._apply_queue_order(data, order)
                _write_catalogue(_discovered_file(), data)

            # Queued or un-queued just now — either way its old card is not this run's.
            _forget_results_for([name], why=f'{name} was ' + ('queued' if active else 'removed'))
            self._ok({"name": name, "active": active})
        except Exception as e:
            self._error(str(e))

    def _delete_names_everywhere(self, names):
        """Remove `names` from the master catalog AND every environment's own
        list — not just the active one. This is now the ONLY way a model's
        scanned data is ever actually erased outside "Update All Models": a
        deliberate "forget this one, relearn it" action. Routine discovery
        never deletes anymore, only hides (see discover_models.py's
        reconcile rewrite) — so the only paths landing here are this button
        and the nuclear full-rescan. Returns total entries removed."""
        deleted = 0
        all_files = [_env_cfg.master_models_file_path()] + [
            _env_cfg.models_file_path(k) for k in _env_cfg.ENVIRONMENT_KEYS
        ]
        with _models_lock:
            for path in set(all_files):
                if not os.path.exists(path):
                    continue
                # THE SHARED READER, so a catalogue that will not parse is skipped and said, never
                # replaced by an empty one; and the MACHINE writer, like the five sibling writers -
                # indent=2 here re-inflated every catalogue 3.4 MB -> 5.4 MB (A23, 2026-09-10).
                data, safe = _env_cfg.read_json(path, None, label=os.path.basename(path))
                if not safe or not isinstance(data, dict):
                    print(f"  delete: leaving {os.path.basename(path)} untouched - it could not be read")
                    continue
                before = len(data.get("models", []))
                data["models"] = [m for m in data.get("models", []) if m["name"] not in names]
                deleted += before - len(data["models"])
                _write_catalogue(path, data)
        # A deleted model has no card to hold a result on.
        _forget_results_for(names, why="deleted from the catalogue")
        return deleted

    def _delete_model(self):
        """Delete one model everywhere — see _delete_names_everywhere."""
        try:
            name = self._body().get("name", "")
            if not name:
                self._error("name is required"); return
            deleted = self._delete_names_everywhere({name})
            self._ok({"deleted": deleted, "name": name})
        except Exception as e:
            self._error(str(e))

    def _delete_models(self):
        """Delete a batch of models everywhere — see _delete_names_everywhere."""
        try:
            names = set(self._body().get("names", []))
            if not names:
                self._error("names array is required"); return
            deleted = self._delete_names_everywhere(names)
            self._ok({"deleted": deleted})
        except Exception as e:
            self._error(str(e))

    def _get_source_counts(self):
        """GET /api/source-counts?env=<key> — how many models each schedule source would
        run IN THAT ENVIRONMENT. Just the numbers.

        The schedule form shows a count beside every "What to run" choice, so that
        "Popular" tells you whether it means 5 models or 500. Those counts were computed
        from the catalog the app currently has loaded, which is the ACTIVE environment's —
        so picking Production in the form went on showing Development's numbers. The
        environment picker sits directly above the counts, which makes it read as though
        the choice had no effect.

        A dedicated endpoint rather than letting the form fetch the other environment's
        catalog: that file is ~5.4 MB, and the form needs six integers from it. Fetching
        the whole thing on every environment click would be the heaviest thing in the app
        (see _get_model_catalog's own note on exactly that cost).

        'custom' and 'snapshot' are absent on purpose — they come from what the user has
        picked in the form, not from any catalog.
        """
        try:
            from urllib.parse import urlparse, parse_qs
            env_key = (parse_qs(urlparse(self.path).query).get("env") or [""])[0].strip()
            if not env_key:
                env_key = _env_cfg.get_active_environment_key()
            path = _env_cfg.models_file_path(env_key)
            if not os.path.exists(path):
                # An environment that has never been scanned has no catalog yet. Zeroes
                # with a flag, so the form can say "not scanned" rather than "0 models"
                # — those mean very different things to someone choosing a schedule.
                self._ok({"env": env_key, "scanned": False, "counts": {
                    "active": 0, "popular": 0, "favorited": 0,
                    "my_favorites": 0, "unpublished": 0}})
                return
            with open(path, encoding="utf-8") as f:
                models = json.load(f).get("models", [])
            # Hidden models are not live on this environment, so they cannot run and must
            # not be counted — the same filter _get_model_catalog applies before the
            # frontend ever sees a model.
            visible = [m for m in models if not m.get("hidden")]
            favs = set()
            fav_path = os.path.join(_state.BASE_DIR, "my_favorites.json")
            if os.path.exists(fav_path):
                try:
                    with open(fav_path, encoding="utf-8") as f:
                        favs = set(json.load(f) or [])
                except (OSError, ValueError):
                    pass
            self._ok({"env": env_key, "scanned": True, "counts": {
                "active": sum(1 for m in visible if m.get("active")),
                "popular": sum(1 for m in visible if m.get("popular")),
                "favorited": sum(1 for m in visible if m.get("favorited")),
                # Intersected with THIS environment's catalog: the favourites list is
                # shared, but a model favourited on Dev may not exist on Production.
                "my_favorites": sum(1 for m in visible if m.get("name") in favs),
                "unpublished": sum(1 for m in visible if m.get("unpublished")),
            }})
        except Exception as e:
            self._error(str(e))

    def _get_env_models(self):
        """GET /api/env-models?env=<key> — the model LIST for that environment, trimmed.

        The schedule form's custom picker used the app's currently-loaded catalog, which is
        the ACTIVE environment's — so choosing Production and building a list meant picking
        from whatever environment you happened to be in. Production has 1031 models against
        Beta-Prod's 1103, so a list could name models that do not exist there; the run then
        reports them as not in the catalog and skips them. The group filters inside the
        picker (Popular, Favourites, My Favs, Unpublished) had it too, since they filter the
        same list.

        Only the fields the picker actually uses. The full catalog is ~5.4 MB because every
        model carries its fields, tooltips and constraints; none of that is needed to tick a
        name off a list, and sending it would make this the heaviest call in the app (see
        _get_model_catalog's note on exactly that).
        """
        try:
            from urllib.parse import urlparse, parse_qs
            env_key = (parse_qs(urlparse(self.path).query).get("env") or [""])[0].strip()
            if not env_key:
                env_key = _env_cfg.get_active_environment_key()
            path = _env_cfg.models_file_path(env_key)
            if not os.path.exists(path):
                self._ok({"env": env_key, "scanned": False, "models": []})
                return
            with open(path, encoding="utf-8") as f:
                models = json.load(f).get("models", [])
            out = [
                {
                    "name": m.get("name"),
                    "platform_name": m.get("platform_name"),
                    "type": m.get("type"),
                    "active": bool(m.get("active")),
                    "popular": bool(m.get("popular")),
                    "favorited": bool(m.get("favorited")),
                    "unpublished": bool(m.get("unpublished")),
                }
                # Hidden models are not live in this environment, so they cannot be run and
                # must not be offered — the same filter _get_model_catalog applies.
                for m in models if not m.get("hidden") and m.get("name")
            ]
            self._ok({"env": env_key, "scanned": True, "models": out})
        except Exception as e:
            self._error(str(e))

    def _get_model_catalog(self):
        """Return the catalog for the ACTIVE environment — what the React
        app's useModels.ts actually needs to render Catalog/Dashboard.

        Was previously fetched by the frontend as a static file,
        `/models_discovered.json` — which is always Dev's own file,
        literally by that name, regardless of which environment is active.
        Every other piece of this feature (discover_models.py, the reconcile
        logic, the environment-switch endpoints) was already fully
        environment-aware; this was the one place still hardcoded to Dev,
        which is why Catalog/Dashboard kept showing Dev's model count and
        catalog even after switching to Beta-Prod/Production, while the
        backend files themselves were correct all along.

        Hidden models (not currently live on this environment — see
        discover_models.py's reconcile) are filtered out HERE, at the single
        source every list/card/count in the app reads from — never deleted,
        just never sent to the frontend at all, so nothing downstream needs
        its own hidden-awareness."""
        try:
            # ANSWER "nothing has changed" WITHOUT READING THE FILE.
            #
            # The UI polls this every two seconds and the catalog is 5.4 MB. Every poll used to
            # read all of it, parse it, filter it and serialise it back — then the browser
            # downloaded and parsed it again and re-rendered every card. All of that, twice a
            # second-and-a-half, to almost always produce the identical answer. It is the single
            # heaviest thing the app does, and it is the periodic stall that reads as the UI
            # turning into a slideshow.
            #
            # A stat() is enough to know whether it could have changed. The tag covers the
            # environment too, so switching environment always sends fresh data.
            path = _discovered_file()
            try:
                etag = self._file_etag(path)
            except OSError:
                etag = None
            if self._answered_not_modified(etag):
                return

            # AND WHEN IT HAS CHANGED, SEND WHAT THE UI READS — not the whole record.
            #
            # Each model carries a `settings` array: every widget the scanner found on that
            # model's form, with its label, options, min, max, step, default and detected type.
            # That is roughly 170 of the 174 lines per model, and the interface never touches it:
            # it renders a name, a type, three flags and a thumbnail. 5.4 MB crossing a socket so
            # a card can print a name.
            #
            # The same trimming already exists twice in this file, on _get_env_models and
            # _get_source_counts, with a comment saying exactly this. The endpoint the app
            # actually lives on never got it.
            #
            # Cached on the file's own timestamp, because the parse is the other half of the
            # cost: a card click rewrites the catalog, which invalidates the tag, which makes the
            # next poll re-read and re-parse 5.9 MB. Queue twenty models and that is twenty full
            # parses. The pattern is lifted from oa_dashboard.load_models, which has done this
            # correctly for months.
            data, etag = _catalog_for_ui(path)     # body and tag from one stat (A23)
            self._ok(data, etag=etag)
        except Exception as e:
            self._error(str(e))

    def _get_all_models(self):
        """Return ALL models (active and inactive) from models_discovered.json."""
        try:
            models = []
            with _models_lock:
                if os.path.exists(_discovered_file()):
                    with open(_discovered_file(), encoding="utf-8") as f:
                        data = json.load(f)
                    models = [
                        {"name": m["name"], "type": m.get("type", "T2I"), "active": bool(m.get("active"))}
                        for m in data.get("models", [])
                    ]
            self._ok({"models": models})
        except Exception as e:
            self._error(str(e))

    def _reorder_models(self):
        """Reorder active models in models_discovered.json to match the drag-drop sequence."""
        try:
            payload = self._body()
            ordered_names = payload.get("order", [])

            with _models_lock:
                if not os.path.exists(_discovered_file()):
                    self._ok({"reordered": 0}); return
                with open(_discovered_file(), encoding="utf-8") as f:
                    data = json.load(f)

                models_by_name = {m["name"]: m for m in data.get("models", [])}
                ordered_set = set(ordered_names)
                reordered = [models_by_name[n] for n in ordered_names if n in models_by_name]
                rest = [m for m in data["models"] if m["name"] not in ordered_set]
                data["models"] = reordered + rest
                _write_catalogue(_discovered_file(), data)

            self._ok({"reordered": len(reordered)})
        except Exception as e:
            self._error(str(e))

    def _reclassify_profiles(self):
        """Re-run the profile classifier on every model in the ACTIVE
        environment's catalog. Intentionally has NO UI button — it's a manual
        maintenance endpoint (POST /api/reclassify-profiles by hand) for
        re-tagging all models after the classification rules in
        profile_classifier.py change, without a full re-scan."""
        try:
            from profile_classifier import classify_profile
            with _models_lock:
                if not os.path.exists(_discovered_file()):
                    self._ok({"total": 0, "changed": 0}); return
                with open(_discovered_file(), encoding="utf-8") as f:
                    data = json.load(f)
                changed = 0
                for m in data["models"]:
                    new_p = classify_profile(m["name"], m.get("type", "T2I"), m.get("settings", []))
                    if m.get("profile") != new_p:
                        m["profile"] = new_p
                        changed += 1
                _write_catalogue(_discovered_file(), data)
            self._ok({"total": len(data["models"]), "changed": changed})
        except Exception as e:
            self._error(str(e))

    # ─────────────────────────────────────────────────────────────────────────────────────
    # PLAIN-ENGLISH QUEUE CONTROL — "queue 10 video models", "rerun the failures", "clear it".
    #
    # ASKED FOR (2026-08-23) as part of the Claude build-out. Two layers, so the box works on
    # every machine: a small deterministic grammar answers the common commands with no Claude
    # at all, and Claude turns anything else into ONE action from a closed set, applied by the
    # same read-modify-write pass _save_models uses. It only ever sets the queue — it never
    # starts a run: starting spends credits and stays on the human's button.
    _COMMAND_ACTIONS = {"add", "remove", "replace", "clear", "rerun_failed"}
    _COMMAND_TYPES = {"T2I", "T2V", "V2V", "T2A", "A2A", "I2V", "I2I", "I23D"}
    _TYPE_WORDS = {
        "T2I": "text-to-image", "T2V": "text-to-video", "V2V": "video-to-video",
        "T2A": "text-to-audio", "A2A": "audio-to-audio", "I2V": "image-to-video",
        "I2I": "image-to-image", "I23D": "image-to-3d",
    }

    def _claude_command(self):
        """Turn one plain-English sentence into one queue action, and apply it.

        Body: {"text": "queue 10 image to video models"}. Answers {"did": sentence,
        "queued": count}. A small grammar answers the common shapes with no Claude;
        Claude interprets anything fuzzier into the same closed action set. Only ever
        SETS the queue — never starts a run (starting spends credits and stays on the
        human's button)."""
        try:
            payload = self._body()
            text = str(payload.get("text") or "").strip()
            if not text:
                self._error("say what to do with the queue")
                return
            with _models_lock:
                with open(_discovered_file(), encoding="utf-8") as f:
                    data = json.load(f)
            models = [m for m in (data.get("models") or []) if not m.get("hidden")]
            plan, how = self._command_plan_from_grammar(text)
            if not plan:
                plan, how = self._command_plan_from_claude(text, models)
            if not plan:
                self._ok({"did": "I couldn't turn that into a queue action — try naming a "
                                 "category (like video or image), a count, 'rerun the "
                                 "failures', or 'clear the queue'.",
                          "queued": sum(1 for m in models if m.get("active"))})
                return
            # APPLIED TO THE CATALOGUE AS IT IS NOW, under one lock hold. The plan was worked out
            # from a snapshot (Claude is slow and must not hold the lock), but an active set
            # computed from that snapshot and written over a fresh read silently undid any
            # toggle made in between (A23, 2026-09-10). "add"/"remove" are relative to the
            # current queue, so applying the plan to the fresh models keeps the toggle.
            with _models_lock:
                with open(_discovered_file(), encoding="utf-8") as f:
                    data = json.load(f)
                fresh = [m for m in (data.get("models") or []) if not m.get("hidden")]
                was_active = {m["name"] for m in (data.get("models") or []) if m.get("active")}
                did, new_active = self._apply_command_plan(plan, fresh)
                for m in data.get("models", []):
                    m["active"] = m["name"] in new_active
                _write_catalogue(_discovered_file(), data)
            _forget_results_for(was_active ^ new_active, why="the queue was changed")
            self._ok({"did": did + " (" + how + ")", "queued": len(new_active)})
        except Exception as e:
            self._error(str(e))

    def _command_plan_from_grammar(self, text):
        """The commands that need no Claude at all. (plan, 'rules') or (None, None)."""
        import re as _re
        t = text.lower()
        if _re.search(r"\b(clear|empty)\b", t) and "queue" in t:
            return {"action": "clear"}, "understood directly"
        if _re.search(r"\b(re-?run|retry|redo)\b", t) and _re.search(r"\bfail", t):
            return {"action": "rerun_failed"}, "understood directly"
        m = _re.search(r"\b(?:queue|add|run)\b.*?\b(\d{1,3})\b", t)
        if m:
            spaced = t.replace("-", " ")
            # EXACT PHRASE ONLY ("image to video"): a word-pair heuristic matched
            # 'video-to-video' against "image to video" (both its words appear).
            # Anything fuzzier than the phrase belongs to Claude, not a regex.
            for k, words in self._TYPE_WORDS.items():
                if words.replace("-", " ") in spaced:
                    return ({"action": "add", "type": k, "count": int(m.group(1))},
                            "understood directly")
        return None, None

    def _command_plan_from_claude(self, text, models):
        """One closed-set action from Claude, or (None, None)."""
        import claude_help as _ch
        if not (_ch.is_switched_on() and _ch.is_available()):
            return None, None
        counts = {}
        for m in models:
            counts[m.get("type") or "?"] = counts.get(m.get("type") or "?", 0) + 1
        active_names = [m["name"] for m in models if m.get("active")][:40]
        prompt = (
            "You control a QA app's model queue with ONE action. The catalogue has these "
            "model categories (key: what it means, how many): "
            + "; ".join("%s: %s, %d" % (k, self._TYPE_WORDS.get(k, k), n)
                        for k, n in sorted(counts.items()))
            + ". The queue currently holds %d model(s): " % len(active_names)
            + (", ".join(active_names) or "(empty)")
            + ".\n\nThe user's command: " + text[:300]
            + '\n\nAnswer ONLY one JSON object: {"action": "add"|"remove"|"replace"|"clear"|'
              '"rerun_failed", "type": "<category key, optional>", "name_contains": '
              '"<substring, optional>", "popular": true (optional), "favorites": true '
              '(optional), "newest": true (optional), "count": <number, optional>}. '
              "Choose the single action that best matches the command; never invent names."
        )
        answer = _ch.ask(prompt, timeout=60, purpose="queue command")
        plan = _ch.parse_one_json_object(answer) if answer else None
        if not plan or plan.get("action") not in self._COMMAND_ACTIONS:
            return None, None
        return plan, "interpreted by Claude"

    def _apply_command_plan(self, plan, models):
        """(sentence, new_active_set) — the plan applied to the catalogue, validated."""
        import random as _rand
        action = plan.get("action")
        active = {m["name"] for m in models if m.get("active")}
        if action == "clear":
            return "Cleared the queue.", set()
        if action == "rerun_failed":
            failed = self._failed_last_run()
            if not failed:
                return "The last run has no failures to rerun — queue unchanged.", active
            return "Queued the %d model(s) that failed last run." % len(failed), failed
        sel = list(models)
        parts = []
        if plan.get("type") in self._COMMAND_TYPES:
            sel = [m for m in sel if (m.get("type") or "") == plan["type"]]
            parts.append(self._TYPE_WORDS[plan["type"]])
        needle = str(plan.get("name_contains") or "").strip().lower()
        if needle:
            sel = [m for m in sel if needle in (m.get("name") or "").lower()]
            parts.append("named like '%s'" % needle)
        if plan.get("popular"):
            sel = [m for m in sel if m.get("popular")]
            parts.append("popular")
        if plan.get("favorites"):
            sel = [m for m in sel if m.get("favorited")]
            parts.append("favorited")
        if plan.get("newest"):
            sel = sorted(sel, key=lambda m: m.get("discovered_at") or "", reverse=True)
            parts.append("newest")
        try:
            count = max(1, min(100, int(plan.get("count") or 0))) if plan.get("count") else None
        except Exception:
            count = None
        if count:
            sel = sel[:count] if plan.get("newest") else _rand.sample(sel, min(count, len(sel)))
        names = {m["name"] for m in sel}
        what = " ".join(parts) or "matching"
        if count:
            what = ("%d " % len(names)) + what
        if not names:
            return "Nothing in the catalogue matches (%s) — queue unchanged." % what, active
        # `what` already carries the count when one was asked for ("3 text-to-video"), so the
        # sentence said "Added 3 3 text-to-video model(s)." (A25, 2026-09-10).
        if action == "add":
            return "Added %d new: %s model(s)." % (len(names - active), what), active | names
        if action == "remove":
            return "Removed %d: %s model(s)." % (len(names & active), what), active - names
        return "Queue replaced with %s model(s)." % what, names

    @staticmethod
    def _failed_last_run():
        """Names that failed in the last run's log, or an empty set. Never raises."""
        try:
            p = os.path.join(_state.BASE_DIR, "run_log.json")
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            return {n for n, r in (d.get("results") or {}).items()
                    if (r or {}).get("status") == "failed"}
        except Exception:
            return set()
