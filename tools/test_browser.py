"""Process-wide shared Playwright browsers for test modules.

On Windows, tie_children() must run before launching any browser and atexit
terminates child processes directly instead of calling playwright.stop(), which
can hang while Windows drains Chrome's low-priority exit threads.
"""
import asyncio
import atexit
import os

import chrome


_end_children = None
_loop = None
_playwright = None
_chrome = None
_webkit = None
_shutdown_registered = False


def _shutdown():
    """Tear down shared browser processes cleanly at interpreter exit."""
    global _playwright, _chrome, _webkit
    if os.name == "nt":
        if _end_children is not None:
            _end_children()
        return
    if _loop is None or _loop.is_closed():
        return
    for browser in (_webkit, _chrome):
        if browser is not None and browser.is_connected():
            try:
                _loop.run_until_complete(browser.close())
            except Exception:
                pass
    _chrome = None
    _webkit = None
    if _playwright is not None:
        try:
            _loop.run_until_complete(_playwright.stop())
        except Exception:
            pass
        _playwright = None
    try:
        _loop.close()
    except Exception:
        pass


def _ensure_playwright():
    global _end_children, _loop, _playwright, _shutdown_registered
    if _end_children is None:
        # Must run before any browser/driver process is spawned.
        _end_children = chrome.tie_children()
    if not _shutdown_registered:
        atexit.register(_shutdown)
        _shutdown_registered = True
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
    if _playwright is None:
        from playwright.async_api import async_playwright

        _playwright = _loop.run_until_complete(async_playwright().start())
    return _loop, _playwright


def shared_chrome():
    """Return (wait, browser) for one process-wide Chrome instance."""
    global _chrome, _playwright
    if _chrome is not None and _chrome.is_connected():
        return _loop.run_until_complete, _chrome
    loop, playwright = _ensure_playwright()
    try:
        _chrome = loop.run_until_complete(chrome.launch(playwright))
    except Exception:
        _playwright = None
        loop, playwright = _ensure_playwright()
        _chrome = loop.run_until_complete(chrome.launch(playwright))
    return loop.run_until_complete, _chrome


def _clear_chrome_cache():
    """Safe no-op compatibility hook for callers (e.g. test_cli) that call cache_clear().

    Leaves the live browser running for reuse until atexit teardown; if a
    browser has disconnected, the next shared_chrome() call relaunches it.
    """


shared_chrome.cache_clear = _clear_chrome_cache


def reset_shared_chrome():
    """Module setup/teardown hook delegating to shared_chrome.cache_clear()."""
    shared_chrome.cache_clear()


def inspect_in_shared_chrome(target, profile, *, touch=False, decompose=False, root=None, looks=(), pixels=False):
    """Run pagecheck._inspect inside the process-wide shared Chrome instance."""
    import pagecheck

    wait, browser = shared_chrome()
    source, bounds = pagecheck._source(str(target), root), pagecheck.limits(profile["targets"], touch=touch)
    try:
        return wait(pagecheck._inspect(browser, source, bounds, touch=touch, decompose=decompose, looks=looks, pixels=pixels))
    finally:
        for context in browser.contexts:
            wait(context.close())


def one_chrome(test):
    """Decorator running a test against the shared Playwright Chrome instance."""
    import importlib.util
    import unittest
    from unittest.mock import patch

    needs = unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome")
    return needs(patch("pagecheck.inspect_page", inspect_in_shared_chrome)(test))


def share_catalogue(case):
    """Cache catalog.catalog and cli_ops.load_decisions across a TestCase class."""
    from unittest.mock import patch

    import catalog
    from decisions import load_decisions

    cat = catalog.catalog("default")
    authored = load_decisions(catalog.GRAPH / "decisions.yaml", cat[-1])
    for target, value in (("catalog.catalog", cat), ("cli_ops.load_decisions", authored)):
        cached = patch(target, return_value=value)
        cached.start()
        case.addClassCleanup(cached.stop)


def started_without_uv(test):
    """Tests run under uv, which would show in every command that the tool prints."""
    from unittest.mock import patch

    environment = patch.dict(os.environ)
    environment.start()
    test.addCleanup(environment.stop)
    os.environ.pop("UV", None)


def printed(text):
    """What to type next, from the last line of a report."""
    import shlex

    return shlex.split(text.splitlines()[-1])


def shared_webkit():
    """Return (wait, browser) for one process-wide WebKit instance."""
    global _webkit, _playwright
    if _webkit is not None and _webkit.is_connected():
        return _loop.run_until_complete, _webkit
    loop, playwright = _ensure_playwright()
    try:
        _webkit = loop.run_until_complete(playwright.webkit.launch())
    except Exception:
        _playwright = None
        loop, playwright = _ensure_playwright()
        _webkit = loop.run_until_complete(playwright.webkit.launch())
    return loop.run_until_complete, _webkit


def _clear_webkit_cache():
    """Safe no-op compatibility hook matching shared_chrome."""


shared_webkit.cache_clear = _clear_webkit_cache
