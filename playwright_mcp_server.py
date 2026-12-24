#!/usr/bin/env python3
"""
Playwright MCP Server for OTOY Studio automation debugging.

Provides tools for live DOM inspection, accessibility tree, screenshots,
clicks, JavaScript evaluation, and navigation — all against a real Chromium
browser — via the Model Context Protocol (stdio transport).

Usage (Claude Code settings.json):
  "mcpServers": {
    "playwright": {
      "command": "C:\\...\\sd_env\\Scripts\\python.exe",
      "args": ["C:\\...\\playwright_mcp_server.py"]
    }
  }
"""

import browser_session as _bsess
from oa_slot_boundary import with_slot_stop
import asyncio
import base64
import json
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    Tool, TextContent, ImageContent,
)
from playwright.async_api import async_playwright, Browser, BrowserContext, Page

# ─── Global browser state ────────────────────────────────────────────────────

_playwright = None
_browser: Browser | None = None
_context: BrowserContext | None = None
_page: Page | None = None


def _load_http_credentials():
    """Load HTTP Basic Auth credentials from credentials.json next to this file."""
    creds_path = Path(__file__).parent / "credentials.json"
    if not creds_path.exists():
        return None
    try:
        c = json.loads(creds_path.read_text(encoding="utf-8"))
        user = c.get("basic_auth_username", "")
        pwd  = c.get("basic_auth_password", "")
        if user and user != "YOUR_USERNAME_HERE":
            return {"username": user, "password": pwd}
    except Exception:
        pass
    return None

async def _apply_window_position(page: Page):
    """Snap the window to the left half of the screen.

    THE FOURTH COPY OF THIS RESTORE, found by sweeping for the one that made the scan
    browser open at 515x572. It read the same window_prefs.json and applied the same bad
    size, so it would have kept doing it to this browser after the scan was fixed."""
    try:
        cdp  = await _context.new_cdp_session(page)
        info = await cdp.send("Browser.getWindowForTarget")
        wid  = info["windowId"]
        sc   = await page.evaluate("() => ({aw: screen.availWidth, ah: screen.availHeight})")
        aw, ah = int(sc["aw"]), int(sc["ah"])
        bounds = {"left": 0, "top": 0, "width": aw // 2, "height": ah,
                  "windowState": "normal"}
        await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": bounds})
    except Exception:
        pass

_window_snapped = False  # track whether we've snapped yet this session

async def _ensure_page() -> Page:
    """Return (or create) the shared browser page, using the persistent profile so the
    OTOY session cookie is already present (no login required).

    Window positioning is NOT done here — it must happen after the first page.goto()
    because Chrome's session-restore applies window_placement during navigation and
    overrides any CDP bounds set before goto().  The navigate handler calls
    _apply_window_position() after goto() so it reliably wins.
    """
    global _playwright, _browser, _context, _page
    if _page and not _page.is_closed():
        return _page
    if _playwright is None:
        _playwright = await async_playwright().start()
    if _context is None:
        http_creds = _load_http_credentials()
        profile_dir = str(Path(__file__).parent / "browser_profile")
        _context = await _playwright.chromium.launch_persistent_context(
            profile_dir,
            headless=False,
            no_viewport=True,
            args=_bsess.launch_args(),
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            http_credentials=http_creds,
        )
    if _context.pages:
        _page = _context.pages[0]
    else:
        _page = await _context.new_page()
    return _page

# ─── MCP server definition ───────────────────────────────────────────────────

app = Server("playwright-otoy")

@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="navigate",
            description="Navigate the browser to a URL and wait for the page to settle.",
            inputSchema={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full URL to navigate to"},
                    "wait_until": {
                        "type": "string",
                        "enum": ["load", "domcontentloaded", "networkidle"],
                        "default": "networkidle",
                        "description": "When to consider navigation done",
                    },
                },
                "required": ["url"],
            },
        ),
        Tool(
            name="screenshot",
            description="Take a full-page screenshot and return it as a base64-encoded PNG.",
            inputSchema={
                "type": "object",
                "properties": {
                    "full_page": {
                        "type": "boolean",
                        "default": False,
                        "description": "Capture the entire scrollable page (not just viewport)",
                    }
                },
            },
        ),
        Tool(
            name="get_dom",
            description=(
                "Return the outer HTML of a CSS selector (or entire body if omitted). "
                "Use this to inspect specific parts of the OTOY Studio DOM."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "selector": {
                        "type": "string",
                        "description": "CSS selector. Omit for full body HTML.",
                    },
                    "max_chars": {
                        "type": "integer",
                        "default": 8000,
                        "description": "Truncate output to this many characters.",
                    },
                },
            },
        ),
        Tool(
            name="get_accessibility_tree",
            description=(
                "Return the Playwright accessibility tree snapshot. "
                "Great for finding reliable role/name locators without guessing selectors."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "root_selector": {
                        "type": "string",
                        "description": "CSS selector of the subtree root. Omit for full page.",
                    }
                },
            },
        ),
        Tool(
            name="evaluate",
            description="Run arbitrary JavaScript in the page and return the result as JSON.",
            inputSchema={
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "JavaScript expression or async IIFE to evaluate.",
                    }
                },
                "required": ["expression"],
            },
        ),
        Tool(
            name="click",
            description=(
                "Click an element by CSS selector or by (x, y) viewport coordinates. "
                "Uses real mouse events so React-controlled buttons respond."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "selector": {"type": "string", "description": "CSS selector to click"},
                    "x": {"type": "number", "description": "Viewport X coordinate"},
                    "y": {"type": "number", "description": "Viewport Y coordinate"},
                    "timeout": {
                        "type": "integer",
                        "default": 5000,
                        "description": "Max ms to wait for element to be visible (selector only)",
                    },
                },
            },
        ),
        Tool(
            name="type_text",
            description="Focus a selector and type text into it.",
            inputSchema={
                "type": "object",
                "properties": {
                    "selector": {"type": "string"},
                    "text": {"type": "string"},
                    "delay": {
                        "type": "integer",
                        "default": 30,
                        "description": "Milliseconds between keystrokes (simulates human typing)",
                    },
                },
                "required": ["selector", "text"],
            },
        ),
        Tool(
            name="wait_for_selector",
            description="Wait until a CSS selector is visible (or hidden) on the page.",
            inputSchema={
                "type": "object",
                "properties": {
                    "selector": {"type": "string"},
                    "state": {
                        "type": "string",
                        "enum": ["visible", "hidden", "attached", "detached"],
                        "default": "visible",
                    },
                    "timeout": {"type": "integer", "default": 10000},
                },
                "required": ["selector"],
            },
        ),
        Tool(
            name="get_current_url",
            description="Return the current page URL.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="find_buttons",
            description=(
                "Find all visible buttons on the page matching optional text/aria-label. "
                "Returns each button's text, aria-label, bounding rect, and classes."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "text_contains": {
                        "type": "string",
                        "description": "Filter to buttons whose text contains this string (case-insensitive).",
                    },
                    "aria_label_contains": {
                        "type": "string",
                        "description": "Filter by aria-label substring (case-insensitive).",
                    },
                    "max_results": {"type": "integer", "default": 30},
                },
            },
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent | ImageContent]:
    page = await _ensure_page()

    try:
        if name == "navigate":
            global _window_snapped
            url = arguments["url"]
            wait_until = arguments.get("wait_until", "networkidle")
            await page.goto(url, wait_until=wait_until, timeout=30000)
            # Snap window after FIRST navigation — Chrome applies session-restore
            # window_placement during goto(), so CDP bounds set before goto() are
            # always overridden.  Calling _apply_window_position() here wins reliably.
            if not _window_snapped:
                await _apply_window_position(page)
                _window_snapped = True
            return [TextContent(type="text", text=f"Navigated to {page.url}")]

        elif name == "screenshot":
            full_page = arguments.get("full_page", False)
            buf = await page.screenshot(full_page=full_page, type="png")
            b64 = base64.b64encode(buf).decode()
            return [ImageContent(type="image", data=b64, mimeType="image/png")]

        elif name == "get_dom":
            selector = arguments.get("selector")
            max_chars = arguments.get("max_chars", 8000)
            if selector:
                el = page.locator(selector).first
                html = await el.inner_html(timeout=5000)
                html = f"<{selector}>...\n{html}"
            else:
                html = await page.evaluate("() => document.body.innerHTML")
            if len(html) > max_chars:
                html = html[:max_chars] + f"\n... [truncated at {max_chars} chars]"
            return [TextContent(type="text", text=html)]

        elif name == "get_accessibility_tree":
            root_selector = arguments.get("root_selector")
            if root_selector:
                root_el = page.locator(root_selector).first
                snapshot = await root_el.aria_snapshot()
            else:
                snapshot = await page.accessibility.snapshot()
                snapshot = json.dumps(snapshot, indent=2, ensure_ascii=False)
            return [TextContent(type="text", text=str(snapshot))]

        elif name == "evaluate":
            expr = arguments["expression"]
            result = await page.evaluate(expr)
            return [TextContent(type="text", text=json.dumps(result, indent=2, ensure_ascii=False, default=str))]

        elif name == "click":
            selector = arguments.get("selector")
            x = arguments.get("x")
            y = arguments.get("y")
            if selector:
                timeout = arguments.get("timeout", 5000)
                await page.locator(selector).first.wait_for(state="visible", timeout=timeout)
                await page.locator(selector).first.click()
                return [TextContent(type="text", text=f"Clicked selector: {selector}")]
            elif x is not None and y is not None:
                await page.mouse.click(float(x), float(y))
                return [TextContent(type="text", text=f"Mouse clicked at ({x}, {y})")]
            else:
                return [TextContent(type="text", text="Error: provide either selector or x+y coordinates")]

        elif name == "type_text":
            selector = arguments["selector"]
            text = arguments["text"]
            delay = arguments.get("delay", 30)
            await page.locator(selector).first.click()
            await page.keyboard.type(text, delay=delay)
            return [TextContent(type="text", text=f"Typed {len(text)} chars into {selector}")]

        elif name == "wait_for_selector":
            selector = arguments["selector"]
            state = arguments.get("state", "visible")
            timeout = arguments.get("timeout", 10000)
            await page.wait_for_selector(selector, state=state, timeout=timeout)
            return [TextContent(type="text", text=f"Selector '{selector}' is now {state}")]

        elif name == "get_current_url":
            return [TextContent(type="text", text=page.url)]

        elif name == "find_buttons":
            text_filter = (arguments.get("text_contains") or "").lower()
            label_filter = (arguments.get("aria_label_contains") or "").lower()
            max_results = arguments.get("max_results", 30)

            result = await page.evaluate(with_slot_stop("""([tf, lf, mx]) => {
                const btns = Array.from(document.querySelectorAll('button'))
                    .filter(b => VISIBLE(b));
                const out = [];
                for (const b of btns) {
                    const t = (b.textContent || '').trim();
                    const lbl = (b.getAttribute('aria-label') || '').trim();
                    if (tf && !t.toLowerCase().includes(tf) && !lbl.toLowerCase().includes(tf)) continue;
                    if (lf && !lbl.toLowerCase().includes(lf)) continue;
                    const r = b.getBoundingClientRect();
                    out.push({
                        text: t.slice(0, 80),
                        ariaLabel: lbl,
                        x: Math.round(r.left + r.width / 2),
                        y: Math.round(r.top + r.height / 2),
                        width: Math.round(r.width),
                        height: Math.round(r.height),
                        classes: typeof b.className === 'string' ? b.className.slice(0, 120) : '',
                    });
                    if (out.length >= mx) break;
                }
                return out;
            }"""), [text_filter, label_filter, max_results])

            formatted = json.dumps(result, indent=2)
            return [TextContent(type="text", text=formatted)]

        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]

    except Exception as e:
        return [TextContent(type="text", text=f"Error in {name}: {type(e).__name__}: {e}")]


# ─── Entry point ─────────────────────────────────────────────────────────────

async def run():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            app.create_initialization_options(),
        )

if __name__ == "__main__":
    asyncio.run(run())
