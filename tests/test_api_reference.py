"""The API reference is generated from the server, and this proves it still matches.

WHY GENERATED. Thirty-eight routes documented by hand would be accurate on the day it was written
and wrong within a month. That is not a hypothetical: the README's timeout table said 150 seconds
for months after the code said 180, and two files described an auto-skip that has been switched
off for a long time. Prose does not fail a build.

So API.md is a VIEW of server.py — its route list is read out of the dispatch, its descriptions
are the handlers' own docstrings, and whether a route tolerates an empty body is read from how it
calls the shared body reader. This suite rebuilds it and compares. Adding a route makes this fail
until the reference is regenerated, which takes one command and no writing.

THE SIDE EFFECT IS THE BETTER HALF. Because the descriptions come from docstrings, the only way to
document a route is to document it in the code, where the next person to change it will see it.
Six handlers had no docstring at all when this was written; the document said so loudly rather
than quietly printing a dash, and all six were written.
"""
import ast
import io
import os
import re

import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)


_SEG = {}


def build():
    src = io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read()
    # THE HANDLER AND EVERY ROUTE CLASS IT INHERITS. The catalogue's twelve routes moved into
    # their own module, and reading only server.py left twelve entries documented as a dash —
    # which is what the "no route is a dash" check is for, and it duly said so.
    methods = {}
    for _file in ["server.py"] + sorted(f for f in os.listdir(BASE)
                                        if f.startswith("server_routes_")):
        _src = io.open(os.path.join(BASE, _file), encoding="utf-8").read()
        for _cls in ast.walk(ast.parse(_src)):
            if isinstance(_cls, ast.ClassDef) and (_cls.name == "Handler"
                                                   or _cls.name.endswith("Routes")):
                for _m in _cls.body:
                    if isinstance(_m, ast.FunctionDef):
                        methods[_m.name] = _m
                        _SEG[_m.name] = _src

    def routes_of(fn_name):
        """(path, handler-method) pairs, in the order the dispatch tests them."""
        fn = methods[fn_name]
        seg = ast.get_source_segment(_SEG.get(fn_name, src), fn) or ""
        out = []
        # COMMENTS ARE ALLOWED TO SIT BETWEEN THE TEST AND THE CALL. This required
        # `self.<method>(` on the IMMEDIATELY next line, so an eight-line comment block above the
        # handler made the route invisible — /api/cancel-automation, the Stop Run route, was
        # simply absent from API.md. The suite stayed green because it only diffs the generated
        # table against the file: both were missing it, so both agreed.
        for m in re.finditer(
                r"self\.path(?:\.split\(\"\?\"\)\[0\])?\s*(?:==|\.startswith\()\s*"
                r"[\"']([^\"']+)[\"']\)?[^\n]*\n"
                r"(?:[ \t]*(?:#[^\n]*)?\n)*"
                r"[ \t]*self\.(\w+)\(", seg):
            # `/api/` itself is the unknown-path fallback, not a route — it exists so an
            # unrecognised API call gets a JSON error instead of falling through to the static
            # file server and receiving an HTML 404. Letting comments through above brought it
            # into range, and a catch-all listed as a route is a route that does not exist.
            if m.group(1).rstrip("/") in ("/api", ""):
                continue
            out.append((m.group(1), m.group(2)))
        return out

    def summary(method):
        node = methods.get(method)
        doc = ast.get_docstring(node) if node else None
        if not doc:
            return "—"
        # First sentence, collapsed onto one line.
        # Not a naive split on every full stop: "(e.g." and "i.e." are mid-sentence, and
        # splitting there produced entries that ended in the middle of a parenthesis.
        flat = " ".join(doc.split())
        flat = flat.replace("e.g.", "e․g․").replace("i.e.", "i․e․")
        first = re.split(r"(?<=[.!?])\s", flat)[0]
        first = first.replace("e․g․", "e.g.").replace("i․e․", "i.e.")
        return first.replace("|", "\\|")

    def reads(method):
        """The keys the handler actually pulls out of the request body.

        Read from the code rather than written down, for the same reason every other column is:
        a hand-listed body shape is right on the day and wrong by the next change. Follows the
        name `self._body()` was assigned to, then collects `<name>.get("k")` and `<name>["k"]`.
        """
        node = methods.get(method)
        if node is None:
            return ""
        names = set()

        def _binds_body(value):
            # `body = self._body()` and `body = self._body() or {}` are the same thing. Only
            # matching the first left /api/save-slack-config reporting "the whole body" when it
            # reads exactly two named keys.
            if isinstance(value, ast.BoolOp):
                return any(_binds_body(v) for v in value.values)
            return (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                    and value.func.attr == "_body")

        for n in ast.walk(node):
            if isinstance(n, ast.Assign) and _binds_body(n.value):
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        names.add(t.id)
        def _is_body(expr):
            """The body dict, however it was reached.

            Two forms are in use and only following one of them printed a dash beside routes
            whose body is REQUIRED - a flat contradiction inside one row. `payload = self._body()`
            then `payload.get(...)`, and the chained `self._body().get(...)` with no name at all.
            """
            if isinstance(expr, ast.BoolOp):
                # `(self._body() or {}).get("id")` - the defensive form. Three routes use it and
                # missing it printed a dash next to a body marked required.
                return any(_is_body(v) for v in expr.values)
            if isinstance(expr, ast.Name):
                return expr.id in names
            return (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
                    and expr.func.attr == "_body")

        keys = []
        for n in ast.walk(node):
            k = None
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "get" and _is_body(n.func.value) and n.args
                    and isinstance(n.args[0], ast.Constant)
                    and isinstance(n.args[0].value, str)):
                k = n.args[0].value
            elif (isinstance(n, ast.Subscript) and _is_body(n.value)
                  and isinstance(n.slice, ast.Constant)
                  and isinstance(n.slice.value, str)):
                k = n.slice.value
            if k and k not in keys:
                keys.append(k)
        if keys:
            return ", ".join(f"`{k}`" for k in sorted(keys))
        # A handler can take a body and read no fixed key from it - `/api/save-ui-prefs` merges
        # whatever it is given, and `/api/my-favorites` takes a bare list. Printing a dash there
        # says "sends nothing", which contradicts the required in the column beside it.
        seg_src = _SEG.get(method, src)
        seg = ast.get_source_segment(seg_src, node) or ""
        if "_body(" in seg:
            return "the whole body"
        return ""

    def answers(method):
        """The keys of the object the handler answers with, where it is a literal."""
        node = methods.get(method)
        if node is None:
            return ""
        keys = []
        for n in ast.walk(node):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr in ("_ok", "_json") and n.args
                    and isinstance(n.args[0], ast.Dict)):
                for kk in n.args[0].keys:
                    if isinstance(kk, ast.Constant) and isinstance(kk.value, str):
                        if kk.value not in keys:
                            keys.append(kk.value)
        return ", ".join(f"`{k}`" for k in keys)

    def body_mode(method):
        node = methods.get(method)
        seg = ast.get_source_segment(_SEG.get(method, src), node) if node else ""
        if not seg or "_body(" not in seg:
            return "none"
        return "optional" if "allow_empty=True" in seg else "required"

    lines = [
        "# The HTTP API",
        "",
        "**Generated from `server.py` — do not hand-edit.** `tests/test_api_reference.py` rebuilds",
        "this file and fails if it differs, so a route added, renamed or removed shows up here as a",
        "failing test rather than as a document that quietly stops being true. Regenerate with:",
        "",
        "```text",
        "python -X utf8 tests/test_api_reference.py --write",
        "```",
        "",
        "Everything is served on `http://localhost:8765` by default. `OTOY_PORT` and",
        "`OTOY_BASE_DIR` override the port and the data directory; nothing sets them in normal",
        "operation — they exist so a test can start a real server on a spare port against copies of",
        "the data rather than the live files.",
        "",
        "**Under `/api`, every answer is JSON**, including errors, which are `{\"error\": \"…\"}` — with",
        "two exceptions the tables mark: `/api/failure-writeup` answers a `text/plain` attachment and",
        "`/api/claude-chat-stream` a `text/event-stream`.",
        "A malformed request body is a **400**; an unknown `/api` route is a **404**; a genuine",
        "server-side failure is a **500**. Success is **200** with the shape each route's row",
        "describes; `/api/status` and the other read routes answer an object, never a bare list.",
        "",
        "**`/api/status` is not a pure read.** It reads and deletes `discovery_result.json` and",
        "`sync_result.json` in one step (the server's `_result_lock` guards exactly that), so a second",
        "poller sees a scan's result at most once; the interface latches what it saw.",
        "",
        "**Outside `/api` it is not JSON.** Anything the tables below do not name falls through to",
        "static file serving, and a miss there is Python's own **HTML** 404 page. Code that talks to",
        "this server should not assume it can parse every response body it gets.",
        "",
        "**There is no authentication, and that is safe only because of where it listens.** The",
        "server binds `127.0.0.1` explicitly, so nothing off this machine can reach it. Change that",
        "bind address and every route above becomes open to the network — there is no second line",
        "of defence behind it.",
        "",
        "**CORS.** `OPTIONS` on any path answers 200 with `GET, POST, OPTIONS` and echoes an allowed",
        "origin — the app itself on 8765 and the Vite dev server on 5173. That is what lets `npm run",
        "dev` talk to a normally-started app.",
        "",
        "Every route below is exercised by `tests/test_every_endpoint_answers.py`, which starts a",
        "real server rather than importing one — with ONE exception, stated there rather than",
        "hidden: `/api/open-recordings-folder` is only asserted to exist, because calling it would",
        "open a file-manager window on whoever is running the tests.",
        "",
        "## GET",
        "",
        "| Route | What it answers | Shape |",
        "|-------|-----------------|-------|",
    ]
    # `_dispatch_get`, not `do_GET`: the verb is now a thin error boundary and the dispatch moved
    # inside it. Reading the old name produced an EMPTY table — which this suite caught, and
    # which I then nearly buried by regenerating instead of asking why it had changed.
    for path, method in routes_of("_dispatch_get"):
        if path in ("/", "", "/run_log.json"):
            # `/` is a redirect and `/run_log.json` is not under /api; BOTH are described in the
            # non-API table below. Listing run_log twice with different words was the whole
            # defect - one copy said a 404 was normal and the other did not mention it.
            continue
        lines.append(f"| `{path}` | {summary(method)} | {answers(method) or '—'} |")

    lines += [
        "",
        "## POST",
        "",
        "The **Body** column says what happens when the request has none: *required* answers 400,",
        "*optional* proceeds with defaults. The distinction is not cosmetic — `/api/save-models`",
        "takes the set of active models from the body, so treating an absent body as `{}` would",
        "deactivate the whole catalogue.",
        "",
        "| Route | Body | Keys it reads | What it does |",
        "|-------|------|---------------|--------------|",
    ]
    for path, method in routes_of("_dispatch_post"):
        lines.append(f"| `{path}` | {body_mode(method)} | {reads(method) or '—'} | {summary(method)} |")

    lines += [
        "",
        "## Not under `/api`",
        "",
        "| Route | What it answers |",
        "|-------|-----------------|",
        "| `/` | Redirects to `/_ui/index.html`, the React interface. |",
        "| `/run_log.json` | The live run log, with an ETag and gzip. A **404** here is normal: it "
        "means no run has happened yet, and the interface reads it that way. |",
        "| anything else | Served as a static file from the app directory. |",
        "",
    ]
    return "\n".join(lines)



DOC = os.path.join(BASE, "API.md")
built = build()

if "--write" in sys.argv:
    io.open(DOC, "w", encoding="utf-8", newline="").write(built)
    print(f"API.md written ({len(built.splitlines())} lines)")
    sys.exit(0)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


print("1) THE REFERENCE MATCHES THE SERVER")
chk("API.md exists", os.path.exists(DOC),
    "run: python -X utf8 tests/test_api_reference.py --write")
if os.path.exists(DOC):
    on_disk = io.open(DOC, encoding="utf-8").read()
    if on_disk == built:
        chk("  and is exactly what the server generates", True)
    else:
        a, b = on_disk.splitlines(), built.splitlines()
        first = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        chk("  and is exactly what the server generates", False,
            f"first difference at line {first + 1} — regenerate with: "
            f"python -X utf8 tests/test_api_reference.py --write")

print("\n2) EVERY ROUTE HAS SOMETHING TO SAY FOR ITSELF")
# A dash in the table means a handler with no docstring — a documentation hole in the CODE, where
# it matters, not merely in the document. Six were found this way and written.
# AND A TABLE THAT LOST ALL ITS ROWS MUST FAIL. "No route is documented as a dash" was satisfied
# by a table with no rows at all \u2014 the emptiest possible way to pass \u2014 which is exactly what
# happened when the GET dispatch moved into a helper and the generator kept reading the old name.
rows = [ln for ln in built.splitlines() if ln.startswith("| `/")]
chk(f"the reference actually lists routes ({len(rows)})", len(rows) >= 30,
    "an empty table has no dashes, no wrong descriptions and no drift, because it has nothing")
# THE DESCRIPTION COLUMN, not any column. The tables grew a "keys it reads" and a "shape"
# column, and a dash in EITHER is a legitimate answer - the route takes no body, or answers
# something that is not a dict literal. Matching a dash anywhere in the row reported 14
# missing docstrings that were not missing. Same failure as every other check in this repo
# that matched a shape instead of the thing it meant.
def _description_of(ln):
    cells = [c.strip() for c in ln.strip().strip("|").split("|")]
    # GET: route | description | shape.  POST: route | body | keys | description.
    return cells[-1] if len(cells) == 4 else (cells[1] if len(cells) == 3 else "")

dashes = [ln for ln in built.splitlines()
          if ln.startswith("| `/api/") and _description_of(ln) == "—"]
chk(f"no route is documented as a dash ({len(dashes)})", not dashes,
    f"{[d.split('`')[1] for d in dashes]} — give the handler a docstring; the reference reads it")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
