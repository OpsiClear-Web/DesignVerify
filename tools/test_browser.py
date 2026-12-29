"""Process-wide shared Playwright browsers for test modules.

On Windows, tie_children() must run before launching any browser. At exit,
terminate the job's children before draining Playwright's driver pipes so
Chrome's low-priority exit threads cannot hold up playwright.stop().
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
        _end_children()
        _chrome = _webkit = None
    if _loop is None or _loop.is_closed():
        return
    try:
        if _webkit is not None and _webkit.is_connected():
            _loop.run_until_complete(chrome.close_async(_webkit))
    finally:
        try:
            _loop.run_until_complete(chrome.close_async(_chrome, _playwright))
        finally:
            _chrome = _webkit = _playwright = None
            _loop.close()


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
    global _chrome
    if _chrome is not None and _chrome.is_connected():
        return _loop.run_until_complete, _chrome
    loop, playwright = _ensure_playwright()
    _chrome = loop.run_until_complete(chrome.launch(playwright))
    return loop.run_until_complete, _chrome


def inspect_in_shared_chrome(target, profile, *, touch=False, decompose=False, root=None, looks=(), pixels=False):
    """Run pagecheck._inspect inside the process-wide shared Chrome instance."""
    import pagecheck

    wait, browser = shared_chrome()
    source, bounds = pagecheck._source(str(target), root), pagecheck.limits(profile["targets"], touch=touch)
    return wait(pagecheck._inspect(browser, source, bounds, touch=touch, decompose=decompose, looks=looks, pixels=pixels))


def one_chrome(test):
    """Decorator running a test against the shared Playwright Chrome instance."""
    import importlib.util
    import unittest
    from unittest.mock import patch

    needs = unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome")
    return needs(patch("pagecheck.inspect_page", inspect_in_shared_chrome)(test))


def share_catalogue(case):
    """Share one default catalogue and its decisions across a TestCase class."""
    from unittest.mock import patch

    import catalog

    bundle = catalog.load_bundle()
    for target, value in (("catalog.load_bundle", bundle), ("catalog.catalog", bundle["catalog"])):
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
    global _webkit
    if _webkit is not None and _webkit.is_connected():
        return _loop.run_until_complete, _webkit
    loop, playwright = _ensure_playwright()
    _webkit = loop.run_until_complete(playwright.webkit.launch())
    return loop.run_until_complete, _webkit
