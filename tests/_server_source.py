"""The server's source, wherever it happens to live today.

WHY THIS EXISTS. A dozen suites assert things about the server by reading `server.py` and looking
for a line of code. That was fine while the server was one file. It is now eight — the state layer,
the run log, child processes, scan progress, and three groups of routes — and every extraction
broke a handful of those suites at once, each reporting a regression where nothing had regressed.

Seven suites in a single afternoon, on the last cut. The fix is not to update seven lists of
filenames; it is for a suite that asks a question about THE SERVER to be handed the server.

Use `server_source()` instead of opening `server.py`. Adding a seventh module then needs no test
changes at all, which is the point: a check should name the subject it is checking, not the file
that happens to contain it this week.
"""
import io
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def server_files():
    """server.py plus every module it was split into, in a stable order."""
    return ["server.py"] + sorted(
        f for f in os.listdir(BASE)
        if f.startswith("server_") and f.endswith(".py"))


def server_source():
    """All of it, concatenated. Newline-joined so a pattern anchored to a line start still works
    at the seam between two files.

    THE `_state.` PREFIX IS STRIPPED, and that is deliberate. A value read by more than one module
    is read as `_state.NAME` so there is a single binding to redirect — a real rule, enforced in
    test_structural_budget.py. But it is a rule about BINDINGS, and the suites using this helper
    are asking about BEHAVIOUR: "does the discovery route refuse to start during a sync" is the
    same question whether the flag is spelled one way or the other.

    Leaving the prefix in meant every one of those assertions failed the moment a value started
    being shared — reporting a regression where the opposite had happened. An assertion that
    forbids an improvement is worse than no assertion, and this is the third time today that
    exact shape has come up.
    """
    return "\n".join(
        io.open(os.path.join(BASE, f), encoding="utf-8").read() for f in server_files()
    ).replace("_state.", "")
