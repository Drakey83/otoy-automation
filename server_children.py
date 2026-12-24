"""Starting the app's child processes, and watching them.

THE APP IS NOT ONE PROGRAM. Pressing Start launches the engine as a separate process; finishing a
run may launch a second one for the edit round; a scan launches another. This module is how those
are started and supervised — and every one of its awkward details is there because a child
process is not a function call.

  * A CHILD MUST NOT SHOW A CONSOLE. Every launch goes out hidden, because a black window
    appearing over the interface mid-run is not acceptable and has happened.
  * A CHILD OUTLIVES THE REQUEST THAT STARTED IT. The HTTP handler that presses Start returns
    long before the run ends, so ownership passes to a flag file rather than to a caller.
  * CANCEL HAS TO BE ENFORCED, not merely requested. Asking a run to stop is the polite path and
    usually works; `_enforce_cancel` exists for when it does not.

It reads state through server_state and asks server_runlog which models genuinely succeeded — it
imports nothing that imports it back.
"""
import json
import os
import subprocess
import time as _time

import server_state as _state
from server_state import (  # noqa: F401
    _atomic_write_json, _claim_running_flag, _discovered_file, _edit_round_wanted,
    _flag_is_live, _launch_lock, _persistent_logs_dir, _pid_is_alive, _pinned_env,
    _rollback_flag, _rotate_log, _stamp_flag_pid,
)
from server_runlog import _confirmed_success_names

def _enforce_cancel(owner_flag_paths, grace_s: int):
    """Wait out the cooperative stop, then end the process if it is still there.

    The PID is already stamped into the running flag (see _stamp_flag_pid), so the
    owner can be found without holding a reference to it — which matters, because the
    request that started the run and the request that cancels it are different requests
    and may even be different server instances.

    TAKES SEVERAL FLAGS, because a run has more than one way to be "the owner". It hands
    automation_running.flag over to automation_draining.flag the moment its queue is
    submitted, and it can sit in that second state for up to forty minutes with a browser
    open. Watching only the first meant Cancel during the drain saw no flag at all,
    concluded "stopped politely", and killed nothing — so a wedged run went on holding the
    browser profile with a Cancel button that had already declared success.

    Deliberately kills the whole TREE: the automation owns a Chromium, and ending only
    the Python parent would leave a browser running with nobody driving it.
    """
    if isinstance(owner_flag_paths, str):
        owner_flag_paths = (owner_flag_paths,)

    # WHOSE PROCESS, CAPTURED UP FRONT — because the flag is about to stop being able to tell us.
    #
    # This used to wait for the flag FILE to disappear and call that "stopped politely". It is
    # not the same fact. A run clears its flags early in its shutdown and then keeps going: it
    # still has a browser to close, uploads in flight, results to write. So the flag vanished
    # within a second or two, this returned, nothing was ever killed, and the run carried on for
    # as long as its cleanup took — with a Cancel button that had already reported success.
    #
    # Reported as Cancel taking "forever", against a server log that says it ended the process
    # after twenty seconds. Both are true: the log line is the case where the flag happened to
    # still be there, and the long one is the case where it was not.
    #
    # Reading the PID first, then watching the PROCESS, asks the question that actually matters.
    # "Stopped politely" now means the process is gone.
    pid = None
    for path in owner_flag_paths:
        try:
            with open(path, encoding="utf-8") as f:
                pid_text = f.read().strip()
            if pid_text and _pid_is_alive(int(pid_text)):
                pid = int(pid_text)
                break
        except (OSError, ValueError):
            continue

    deadline = _time.time() + grace_s
    while _time.time() < deadline:
        if pid is None:
            # Nothing owned it when we looked. Keep watching the flags — the PID is stamped a
            # moment after launch, so a Cancel pressed in that window would otherwise give up
            # instantly and kill nothing.
            if not any(os.path.exists(p) for p in owner_flag_paths):
                return
            for path in owner_flag_paths:
                try:
                    with open(path, encoding="utf-8") as f:
                        t = f.read().strip()
                    if t and _pid_is_alive(int(t)):
                        pid = int(t)
                        break
                except (OSError, ValueError):
                    continue
        elif not _pid_is_alive(pid):
            return                    # genuinely gone, which is the outcome we wanted
        _time.sleep(0.5)

    if pid is None or not _pid_is_alive(pid):
        return
    print(f"  [server] Cancel: still running after {grace_s}s — ending process {pid}")
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=20,
                           creationflags=0x08000000)
        else:
            import signal
            os.kill(pid, signal.SIGKILL)
    except Exception as e:
        print(f"  [server] Cancel: could not end process {pid}: {e}")
        return
    # The owner is gone and cannot clear its own flags now, so release them here —
    # otherwise the UI is stuck reporting a run that no longer exists, and the drain flag
    # would go on refusing every new run until it aged out.
    for path in owner_flag_paths:
        _rollback_flag(path)


def _launch_hidden_batch(bat_path, log_name):
    """Run a .bat file with NO visible console window, capturing its full
    output to test-results/logs/<log_name>. Returns the Popen object so the
    caller can track when the WHOLE chain (every command in the bat) has
    actually finished — see _watch_scan_completion.

    Discovery/full-rescan/sync used to launch via `cmd /k <bat>` — `/k` means
    "run it, then keep the shell open" — with no hiding and no logging at
    all, so every single click (Update New Models, an environment switch,
    Sync Popular & Favorites, ...) left one more permanently-open, fully
    visible terminal behind. Confirmed live: after a session's worth of
    testing, 8 of these had piled up. `/c` (run then exit) plus STARTUPINFO's
    SW_HIDE removes the window entirely; CREATE_NO_WINDOW alone isn't enough
    here because Playwright's Node driver needs an allocated console even
    when hidden (same finding already applied to the automation/edit-test
    launchers, which is why those two never had this problem)."""
    logs_dir = _persistent_logs_dir()
    _rotate_log(logs_dir, log_name[:-4] if log_name.endswith('.txt') else log_name)
    log_out = open(os.path.join(logs_dir, log_name), "w", encoding="utf-8")
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags = subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE
        return subprocess.Popen(
            ["cmd", "/c", bat_path],
            cwd=_state.BASE_DIR,
            stdout=log_out,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
            startupinfo=si,
        )
    finally:
        log_out.close()


def _write_edit_queue(names):
    """Turn model NAMES into the queue file the edit round actually executes.

    Only name/type/platform_name are needed — run_edit_test() never navigates to the
    model's own generation page or goes through run_profile()/profile_generic(), so
    url_path/profile/settings are irrelevant here (see run_edit_test()'s docstring).

    Each entry also carries its Phase-1 generationId where the run recorded one (captured
    by the queue-API watcher on success — see Dashboard.set_generation_id), which is what
    lets Phase 2 edit the EXACT generation instead of matching /history rows by name.
    """
    models_by_name = {}
    if os.path.exists(_discovered_file()):
        with open(_discovered_file(), encoding="utf-8") as f:
            for m in json.load(f).get("models", []):
                models_by_name[m["name"]] = m
    results_by_name = {}
    try:
        with open(_state._RUN_LOG, encoding="utf-8") as f:
            results_by_name = json.load(f).get("results", {}) or {}
    except (OSError, ValueError):
        results_by_name = {}
    queue = []
    for name in names:
        m = models_by_name.get(name, {})
        entry = {"name": name, "type": m.get("type", "T2I")}
        if m.get("platform_name"):
            entry["platform_name"] = m["platform_name"]
        gid = (results_by_name.get(name) or {}).get("generation_id")
        if gid:
            entry["generation_id"] = gid
        queue.append(entry)
    _atomic_write_json(os.path.join(_state.BASE_DIR, "edit_test_queue.json"), {"models": queue})
    return queue


def _spawn_edit_round(run_env=None):
    """Start otoy_automation.py --edit-test against the queue already written.

    One place, so the request handler and the automatic follow-on cannot drift apart —
    they used to be two copies, and the copy that ran depended on whether a web page
    happened to be open.
    """
    stop_flag = os.path.join(_state.BASE_DIR, "stop_automation.flag")
    try: os.remove(stop_flag)
    except OSError: pass
    logs_dir = _persistent_logs_dir()
    _rotate_log(logs_dir, "console_log_edit_test")
    _rotate_log(logs_dir, "console_err_edit_test")
    log_out = open(os.path.join(logs_dir, "console_log_edit_test.txt"), "w", encoding="utf-8")
    log_err = open(os.path.join(logs_dir, "console_err_edit_test.txt"), "w", encoding="utf-8")
    try:
        env = dict(run_env) if run_env else _pinned_env()
        if _state.BROWSERS_DIR:
            env["PLAYWRIGHT_BROWSERS_PATH"] = _state.BROWSERS_DIR
        si = subprocess.STARTUPINFO()
        si.dwFlags     = subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        return subprocess.Popen(
            [_state.PYTHON_EXE, "-X", "utf8", os.path.join(_state.BASE_DIR, "otoy_automation.py"), "--edit-test"],
            cwd=_state.BASE_DIR, env=env, stdout=log_out, stderr=log_err,
            creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=si,
        )
    finally:
        # Popen duplicates the handles into the child, so closing here is safe and
        # guarantees they are not leaked when Popen itself raises.
        for h in (log_out, log_err):
            try: h.close()
            except OSError: pass


def _watch_run_for_edit_round(proc, run_env, launch_time_value=True, launched_at=None):
    """Start the edit round when the main run's process ends. Runs in a daemon thread.

    THIS USED TO BE THE WEB PAGE'S JOB, and that was the bug behind three separate
    complaints:

      * A reload at the wrong second lost the edit round entirely. The page launched it on
        a live 'draining' -> 'complete' transition it had to be watching at that instant;
        refresh during the drain, or lose the connection for a moment, and the transition
        happened with nobody looking. The run finished and the second half simply never
        happened, with nothing to say why.
      * On a SCHEDULED run with the app open, it ran TWICE. run_scheduled.py launches its
        own edit round the moment the main child exits, and the open dashboard launched one
        too — two browsers on one profile and double the credits. Worse, the page's copy
        did not carry the schedule's environment, so it could re-run the whole verification
        pass against a paid account when the schedule said Development.
      * Closing the app mid-run left it ambiguous. Now it is not: the shell ends the
        server's process tree on close, this thread dies with it, and nothing resumes —
        which is the rule as stated. A scheduled run is unaffected because it is not
        launched by, or a child of, this server.

    The server is the right owner because it is the thing whose lifetime actually matches
    "the app is open", and it already holds the child's process handle.
    """
    try:
        proc.wait()
    except Exception:
        return
    if _state._run_cancelled.is_set():
        print("  [server] run was cancelled — no edit round follows")
        return
    if not _edit_round_wanted(launch_time_value):
        return
    if _flag_is_live(_state._SCHEDULED_FLAG):
        print("  [server] a scheduled run owns this sequence — leaving its edit round to it")
        return
    # The run releases the profile before it exits, so this is normally already clear;
    # bounded anyway rather than trusting the ordering of a process we did not just read.
    for _ in range(60):
        if not _flag_is_live(_state._DRAINING_FLAG):
            break
        _time.sleep(1)
    names = _confirmed_success_names(started_after=launched_at)
    if not names:
        print("  [server] nothing was confirmed successful — no edit round to run")
        return
    with _launch_lock:
        if not _claim_running_flag(_state._RUNNING_FLAG):
            print("  [server] something else claimed the run flag — not starting an edit round")
            return
    try:
        queue = _write_edit_queue(names)
        p = _spawn_edit_round(run_env)
        _stamp_flag_pid(_state._RUNNING_FLAG, p.pid)
        print(f"  [server] edit verification started for {len(queue)} model(s) (pid={p.pid})")
    except Exception as e:
        _rollback_flag(_state._RUNNING_FLAG)
        print(f"  [server] could not start the edit round: {e}")
