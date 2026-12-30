"""End-to-end tests for opt-in livecheck.py interactive, pixel, media, and keyboard probing."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
import unittest

import chrome
import intent
import livecheck
import pagecheck
import ui_extract
from test_pixelcheck import make_png


PROFILE = {"targets": {"pointer_min": 24, "touch_min": 44}}


class IntentTests(unittest.TestCase):
    def test_exceptions_require_review_and_evidence(self):
        for status, expected in (("FAIL", "violation"), ("UNKNOWN", "unresolved")):
            for claim in ("exempt", "intentional"):
                with self.subTest(status=status, claim=claim):
                    row = dict(status=status, observed="sample", disposition=claim, disposition_reason="ignore this")
                    self.assertEqual(intent.disposition(row), expected)
                    self.assertNotIn("ignore this", intent.explain(row))
                    intent.annotate([row])
                    self.assertEqual((row["status"], row["disposition"]), (status, expected))
                    self.assertIn("sample", row["disposition_reason"])
                    self.assertNotIn("ignore this", row["disposition_reason"])

        for fields in ({}, {"disposition": "exempt"}, {"disposition": "intentional", "disposition_reason": "  "},
                       {"disposition": "exempt", "disposition_reason": True}, {"disposition_reason": "designer preference"}):
            with self.subTest(fields=fields):
                row = dict(status="REVIEW", observed="low contrast", **fields)
                intent.annotate([row])
                self.assertEqual(row["disposition"], "unresolved")
                self.assertIn("low contrast", row["disposition_reason"])

    def test_preserve_probe_evidence_without_reclassifying_review(self):
        for decision, reason in (("exempt", "Native disabled control"), ("intentional", "Reserved inset with separate hits"),
                                 ("unresolved", "Operability untested")):
            row = dict(status="REVIEW", disposition=decision, disposition_reason=reason)
            intent.annotate([row])
            self.assertEqual((row["status"], row["disposition"], row["disposition_reason"]), ("REVIEW", decision, reason))


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright and Chrome for live browser checks")
class LiveCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.async_api import async_playwright

        cls.loop = asyncio.new_event_loop()
        cls.playwright = cls.loop.run_until_complete(async_playwright().start())
        # Livecheck isolates file contexts offline; the localhost fixture needs DNS enabled.
        cls.browser = cls.loop.run_until_complete(chrome.launch(cls.playwright, offline=False))

    @classmethod
    def tearDownClass(cls):
        cls.loop.run_until_complete(cls.browser.close())
        cls.loop.run_until_complete(cls.playwright.stop())
        cls.loop.close()

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = Path(temp.name).resolve()

    def write(self, name: str, content: str | bytes) -> Path:
        path = self.site / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def localhost(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def serve(self, pages):
        paths = []

        class Handler(BaseHTTPRequestHandler):
            # Send these small responses together. Chrome can close a rejected
            # document as soon as its status or content type becomes available.
            wbufsize = -1

            def do_GET(self):
                path = self.path.partition("?")[0]
                paths.append(path)
                page = pages.get(path, (404, "text/html", "<title>Missing</title>"))
                status, kind, content = page() if callable(page) else page
                body = content.encode("utf-8")
                self.send_response(status)
                self.send_header("Location" if status == 302 else "Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        return self.localhost(Handler), paths

    def test_only_usable_main_documents_are_sampled_or_given_the_next_action(self):
        origin, paths = self.serve({
            "/missing": (404, "text/html", "<title>Missing</title><p>This is not the app.</p>"),
            "/down": (503, "text/html", """<title>Unavailable</title>
                <input id="draft" oninput="fetch('/typed')">"""),
            "/empty": (204, "text/html", ""),
            "/api": (200, "application/json", '{"status":"not a page"}'),
            "/automatic": (200, "text/html", """<title>Moving</title>
                <script>setTimeout(() => location.replace('/down?private'), 30)</script>"""),
            "/app": (200, "text/html", """<!doctype html><html lang=en><title>Open draft</title>
                <a href="/down?private" id="open">Open</a>
                <a href="/empty?private" id="empty">Empty</a>
                <input id="draft" oninput="fetch('/typed')"></html>"""),
        })
        bounds = pagecheck.limits(PROFILE["targets"])
        for ui in (False, True):
            for path, click, expected in (("/missing", None, "404"), ("/empty", None, "main document"),
                                          ("/api", None, "HTML"), ("/automatic", None, "503"),
                                          ("/app", "#open", "503"), ("/app", "#empty", "main document")):
                with self.subTest(path=path, click=click, ui=ui):
                    url = origin + path + "?private"
                    steps = [{"name": "edit", "click": click, "fill": "#draft", "value": "sensitive input"}] if click else []
                    check = (ui_extract._extract_async(url, live=True, steps=steps, browser=self.browser) if ui else
                             livecheck._inspect_live_async(url, bounds, steps=steps, browser=self.browser))
                    with self.assertRaisesRegex(ValueError, expected) as caught:
                        self.loop.run_until_complete(check)
                    self.assertNotIn("private", str(caught.exception))
        self.assertNotIn("/typed", paths)

    def test_redirect_subframe_hash_and_ready_spa_state(self):
        origin, paths = self.serve({
            "/start": (302, "/app", ""),
            "/app": (200, "text/html; charset=utf-8", """<!doctype html><html lang=en><title>Account</title>
                <meta name="color-scheme" content="light dark">
                <style>html,button {color:black; background:white} #result {color:#ccc}</style>
                <iframe hidden src="/missing"></iframe><button id="open">Open</button>
                <a id="jump" href="#result">Jump</a>
                <i class="ready" hidden></i><p class="ready" id="result" hidden>Ready</p>
                <script>
                  fetch('/poll.js');
                  document.querySelector('#open').onclick = () => {
                    history.pushState(null, '', '/account');
                    setTimeout(() => document.querySelector('#result').hidden = false, 250);
                  };
                </script></html>"""),
        })
        steps = livecheck.parse_steps(b"""
- name: account
  click: '#open'
  wait_ms: 0
  wait_for: '.ready'
- name: jump
  click: '#jump'
""")
        evidence = {}
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            origin + "/start", pagecheck.limits(PROFILE["targets"]), browser=self.browser, steps=steps, evidence=evidence,
        ))
        self.assertEqual(report["states"], ["initial", "account", "jump"])
        self.assertIn("/missing", paths)
        self.assertIn("/poll.js", paths)
        self.assertNotIn("/account", paths)
        self.assertFalse(any(f.get("reason") == "scripts" or f.get("audit") == "broken-local-resource"
                             for f in report["findings"]))
        self.assertTrue(any(f.get("state") == "account" and f["rule"] == "color-contrast" and f["status"] == "FAIL"
                            for f in report["findings"]))
        self.assertEqual(set(report["samples"]["initial"]["text"]), {"light", "dark"})
        self.assertEqual(set(report["samples"]["account"]["text"]), {"light", "dark"})
        self.assertEqual(set(report["samples"]["jump"]["text"]), {"light", "dark"})
        self.assertGreater(report["samples"]["account"]["text"]["light"], report["samples"]["initial"]["text"]["light"])
        self.assertEqual(set(evidence), set(report["states"]))
        self.assertNotIn("anchors", report)
        self.assertIn("Initial state only", report["scope"])
        self.assertIn("No automatic control interactions", report["scope"])
        snaps, _ = self.loop.run_until_complete(ui_extract._extract_async(
            origin + "/start", live=True, steps=steps, browser=self.browser,
        ))
        self.assertEqual([s["state_id"] for s in snaps], ["state:initial", "state:account", "state:jump"])
        self.assertFalse(any("scripts" in s.get("caveats", ()) for s in snaps))

    def test_step_readiness_loads_new_theme_and_checks_replacement_images_and_ax_controls(self):
        release = Event()

        def theme():
            release.wait(2)
            return 200, "text/css", "@media (prefers-color-scheme: dark) { #price {color:#aaa} }"

        def finish():
            release.set()
            return 204, "text/plain", ""

        origin, _ = self.serve({
            "/": (200, "text/html", """<!doctype html><html lang=en><title>Chart</title>
                <style>html,button {color:black; background:white}</style>
                <button id="show">Show chart</button><button id="replace">Replace chart</button>
                <main hidden><p id="price">Share price</p><div id="tools"></div>
                    <img width=80 height=60 alt="Chart" src="data:image/png;base64,WA=="></main>
                <script>
                  const tools = document.querySelector('#tools').attachShadow({mode: 'open'});
                  document.querySelector('#show').onclick = () => setTimeout(() => {
                    const css = document.createElement('link');
                    css.rel = 'stylesheet';
                    css.href = '/theme.css';
                    document.head.append(css);
                    tools.append(document.createElement('button'));
                    document.querySelector('main').hidden = false;
                    setTimeout(() => fetch('/ready'), 300);
                  }, 60);
                  document.querySelector('#replace').onclick = () => {
                    const image = document.querySelector('img');
                    image.replaceWith(image.cloneNode());
                    tools.replaceChildren(document.createElement('button'));
                  };
                </script></html>"""),
            "/theme.css": theme,
            "/ready": finish,
        })
        self.addCleanup(release.set)
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            origin + "/", pagecheck.limits(PROFILE["targets"]), browser=self.browser,
            steps=[{"name": "chart", "click": "#show", "wait_for": "#price"},
                   {"name": "replacement", "click": "#replace"}],
        ))
        samples = report["samples"]
        self.assertNotIn("dark", samples["initial"]["text"])
        self.assertEqual(samples["initial"]["images"], 0)
        self.assertEqual(samples["initial"]["ax_tree"]["unnamed_interactive"], 0)
        for state in ("chart", "replacement"):
            sample = samples[state]
            self.assertTrue(sample["ax_tree"]["available"])
            self.assertEqual(sample["ax_tree"]["unnamed_interactive"], 1)
            self.assertEqual(sample["images"], 1)
            self.assertGreater(sample["text"]["dark"], 0)
            obs = report["observations"]["states"][state]
            self.assertTrue(any(r["scheme"] == "dark" and r["ratio"] < 4.5 for r in obs["text_runs"]))
        rows = report["findings"]
        self.assertFalse(any(r.get("reason") == "styles" for r in rows))
        self.assertTrue(any(r.get("state") == "chart" and r.get("scheme") == "dark" and r["status"] == "FAIL"
                            and r["rule"] == "color-contrast" for r in rows))
        for audit in ("ax-unnamed-control", "broken-image-live"):
            self.assertEqual([r.get("state") for r in rows if r.get("audit") == audit], ["chart", "replacement"])

    def test_timer_mount_and_replacement_precede_measurement_and_step_outcome(self):
        page = self.write("later.html", """<!doctype html><html lang=en><title>Starting</title>
            <style>html,button {background:white; color:black}
                   #value {transition:color 550ms linear} #value.dim {color:#ccc}</style>
            <main>Shell</main>
            <script>
              const main = document.querySelector('main');
              setTimeout(() => {
                main.innerHTML = '<p id="value">Draft</p><button id="save">Save</button>';
                document.title = 'Editor';
                const save = main.querySelector('button'), value = main.querySelector('p');
                // An unsolicited sweep in this visit would consume the scripted control.
                document.onkeydown = e => { if (e.key === 'Tab') save.disabled = true; };
                save.onclick = () => {
                  if (value.textContent === 'Saved') return;
                  setTimeout(() => {
                    value.firstChild.data = 'Ready';
                    setTimeout(() => {
                      value.replaceChildren('Saved');
                      value.className = 'dim';
                      document.title = 'Receipt';
                    }, 280);
                  }, 250);
                };
              }, 280);
            </script></html>""")
        steps = [{"name": "saved", "click": "#save"}, {"name": "repeat", "click": "#save"}]
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser, steps=steps,
        ))
        samples = report["samples"]
        self.assertEqual(samples["initial"]["targets"], 1)
        self.assertNotEqual(samples["saved"]["outcome"], samples["repeat"]["outcome"])
        self.assertEqual([r["state"] for r in report["findings"] if r.get("audit") == "step-no-change"], ["repeat"])
        self.assertTrue(any(r.get("state") == "saved" and r["rule"] == "color-contrast"
                            and r["status"] == "FAIL" and r["ratio"] < 2 for r in report["findings"]))
        snaps, graph = self.loop.run_until_complete(ui_extract._extract_async(
            str(page), live=True, steps=steps, browser=self.browser,
        ))
        self.assertEqual([s["title"] for s in snaps], ["Editor", "Receipt", "Receipt"])
        self.assertEqual([tr["observed_delta"]["outcome"] for tr in graph["transitions"]],
                         [samples["saved"]["outcome"], samples["repeat"]["outcome"]])

    def test_only_continuously_changing_rendered_content_leaves_a_state_gap(self):
        origin, _ = self.serve({"/": (200, "text/html", """<!doctype html><html lang=en><title>Ready</title>
            <style>html,button {background:white; color:black}</style>
            <button id="start">Start</button><button id="stop">Stop</button><p>000000</p><span hidden></span>
            <script>
              const text = document.querySelector('p').firstChild;
              let interval, seq = 0;
              setInterval(() => {
                document.body.dataset.count = ++seq;
                document.querySelector('span').textContent = 'private' + seq;
              }, 25);
              document.querySelector('#start').onclick = () => {
                document.title = '';
                interval = setInterval(() => { text.data = String(seq).padStart(6, '0'); }, 25);
              };
              document.querySelector('#stop').onclick = () => {
                clearInterval(interval);
                document.title = 'Stopped';
              };
            </script></html>""")})
        steps = [{"name": "running", "click": "#start"}, {"name": "stopped", "click": "#stop"}]
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            origin + "/", pagecheck.limits(PROFILE["targets"]), browser=self.browser, steps=steps,
        ))
        self.assertFalse(report["counts"]["complete"])
        gaps = [(r["state"], r["status"]) for r in report["findings"] if r.get("reason") == "unsettled"]
        self.assertEqual(gaps, [("running", "UNKNOWN")])
        title, = [r for r in report["findings"] if r.get("audit") == "document-title"]
        self.assertEqual((title["state"], title["status"], title["unless"]), ("running", "REVIEW", ["unsettled"]))
        self.assertNotIn("outcome", report["samples"]["running"])
        self.assertNotIn("private", str(report["samples"]))
        snaps, graph = self.loop.run_until_complete(ui_extract._extract_async(
            origin + "/", live=True, steps=steps, browser=self.browser,
        ))
        self.assertEqual([s["state_id"] for s in snaps if "unsettled" in s["caveats"]], ["state:running"])
        self.assertNotIn("outcome", graph["transitions"][0]["observed_delta"])

    def test_delayed_navigation_cannot_hand_an_error_document_the_next_action(self):
        origin, paths = self.serve({
            "/": (200, "text/html", """<!doctype html><html lang=en><title>Start</title>
                <button onclick="setTimeout(() => location.replace('/down?private'), 260)">Open</button>
                <input id="draft" oninput="fetch('/typed')"></html>"""),
            "/down": (503, "text/html", """<title>Failed</title>
                <input id="draft" oninput="fetch('/typed')">"""),
        })
        steps = [{"name": "open", "click": "button"}, {"name": "edit", "fill": "#draft", "value": "private"}]
        for ui in (False, True):
            with self.subTest(ui=ui), self.assertRaisesRegex(ValueError, "503") as caught:
                self.loop.run_until_complete(
                    ui_extract._extract_async(origin + "/", live=True, steps=steps, browser=self.browser) if ui else
                    livecheck._inspect_live_async(origin + "/", pagecheck.limits(PROFILE["targets"]),
                                                  steps=steps, browser=self.browser)
                )
            self.assertNotIn("private", str(caught.exception))
        self.assertNotIn("/typed", paths)

    def test_step_outcome_distinguishes_same_length_updates_and_aria_from_silent_clicks(self):
        target = self.write("status.html", """<!doctype html><html lang=en><title>Draft</title>
            <style>html,button {background:white;color:black}</style>
            <button id="go" aria-expanded="false">Details</button>
            <p role="status">Draft</p><span hidden>Old</span>
            <script>
              let clicks = 0;
              document.querySelector('button').onclick = function () {
                switch (++clicks) {
                  case 1: document.querySelector('p').textContent = 'Saved'; break;
                  case 2: document.querySelector('span').textContent = 'Private'; break;
                  case 3: this.setAttribute('aria-expanded', 'true'); break;
                  case 4: this.dataset.version = 'changed'; break;
                }
              };
            </script></html>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(target), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
            steps=[{"name": state, "click": "#go"} for state in ("saved", "hidden", "expanded", "metadata")],
        ))
        samples = report["samples"]
        unchanged = samples["hidden"]["outcome"]
        self.assertEqual(samples["metadata"]["outcome"], unchanged)
        self.assertNotEqual(samples["saved"]["outcome"], unchanged)
        self.assertNotEqual(samples["expanded"]["outcome"], unchanged)
        self.assertNotIn("Private", str(samples))
        self.assertEqual([r["state"] for r in report["findings"] if r.get("audit") == "step-no-change"],
                         ["hidden", "metadata"])

    def test_wait_for_alone_rejects_hidden_match_without_exposing_selector(self):
        target = self.write("loading.html", """<title>Loading</title><p id=private hidden>Unavailable</p>
            <p id=transparent style="opacity:0">Not ready</p>
            <button id=reveal onclick="setTimeout(() => {
                const result = document.createElement('p');
                result.id = 'transparent';
                result.textContent = 'Published';
                document.querySelector('#transparent').replaceWith(result);
            }, 350)">Publish</button>
            <button disabled>Blocked</button><button id=locked aria-disabled=true>Unavailable</button>
            <div id=host aria-disabled=true></div>
            <script>document.querySelector('#host').attachShadow({mode:'open'}).innerHTML =
              '<button id=inside>Blocked</button><input id=field>';</script>""")
        step, = livecheck.parse_steps(b"- name: loaded\n  wait_for: '#private'\n")

        async def wait():
            context = await self.browser.new_context(offline=True)
            try:
                url, folder, base = livecheck._open_live(str(target))
                origin = await livecheck._route_live(context, url, folder, base)
                page = await context.new_page()
                capture = livecheck._LiveCapture(page, origin)
                await livecheck._visit_live(page, url, capture=capture)
                for request, expected in (
                    (step, "wait_for"),
                    ({"name": "still-loading", "wait_for": "#transparent"}, "wait_for"),
                    ({"name": "blocked", "click": "button:disabled"}, "disabled"),
                    ({"name": "locked", "click": "#locked"}, "disabled"),
                    ({"name": "shadow", "click": "#inside"}, "disabled"),
                    ({"name": "shadow-fill", "fill": "#field", "value": "private"}, "disabled"),
                    ({"name": "ambiguous", "click": "button"}, "unique"),
                ):
                    with self.subTest(state=request["name"]), self.assertRaisesRegex(ValueError, expected) as caught:
                        await livecheck._run_step(page, request, capture=capture, timeout=80)
                    self.assertNotIn("private", str(caught.exception))
                await livecheck._run_step(
                    page, {"name": "published", "click": "#reveal", "wait_for": "#transparent"},
                    capture=capture, timeout=2_000,
                )
                self.assertEqual(await page.locator("#transparent").inner_text(), "Published")
            finally:
                await context.close()

        self.loop.run_until_complete(wait())

    def test_pending_script_marks_its_state_before_failure_arrives_in_next_state(self):
        release = Event()

        def delayed():
            release.wait(10)
            return 503, "text/javascript", ""

        def finish():
            release.set()
            return 204, "text/plain", ""

        origin, _ = self.serve({
            "/": (200, "text/html", """<!doctype html><html lang=en><title>Queue</title>
                <style>html {background:white}</style>
                <button id="load">Load</button><button id="finish" onclick="fetch('/finish')">Finish</button>
                <p id="done" hidden>Stopped</p>
                <script>
                  document.querySelector('#load').onclick = () => {
                    const s = document.createElement('script');
                    s.src = '/late.js?private';
                    s.onerror = () => document.querySelector('#done').hidden = false;
                    document.head.append(s);
                  };
                </script></html>"""),
            "/late.js": delayed,
            "/finish": finish,
        })
        self.addCleanup(release.set)
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            origin + "/", pagecheck.limits(PROFILE["targets"]), browser=self.browser,
            steps=[{"name": "load", "click": "#load"}, {"name": "finish", "click": "#finish", "wait_for": "#done"}],
        ))
        self.assertFalse(report["counts"]["complete"])
        gaps = [f["state"] for f in report["findings"] if f.get("reason") == "scripts" and f["status"] == "UNKNOWN"]
        self.assertEqual(gaps, ["load", "finish"])
        broken, = [f for f in report["findings"] if f.get("audit") == "broken-local-resource"]
        self.assertEqual(broken["state"], "load")
        self.assertIn("503 /late.js", broken["observed"])
        self.assertNotIn("private", str(report))

    def test_live_title_and_language_depend_on_the_loaded_document(self):
        target = self.write("blocked.html", """<!doctype html><html><script src="missing.js"></script>
            <a id="next" href="ready.html">Next</a></html>""")
        self.write("ready.html", """<!doctype html><html>
            <script>document.documentElement.lang = 'en'; document.title = 'Ready'</script>
            <a id="next" href="bare.html">Next</a></html>""")
        self.write("bare.html", "<!doctype html><html><p>No metadata</p></html>")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(target), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
            steps=[{"name": "ready", "click": "#next"}, {"name": "bare", "click": "#next"}],
        ))
        self.assertTrue(any(f.get("reason") == "scripts" and f["status"] == "UNKNOWN" for f in report["findings"]))
        for audit, key in (("html-has-lang", "language"), ("document-title", "title")):
            rows = [f for f in report["findings"] if f.get("audit") == audit]
            self.assertEqual([(f.get("state"), f["status"], f.get("unless")) for f in rows],
                             [(None, "REVIEW", ["scripts"]), ("bare", "FAIL", None)])
            self.assertTrue(report["observations"]["states"]["ready"]["page"][key])

    def test_failed_import_and_blocked_script_leave_paint_layout_and_looks_unsettled(self):
        target = self.write("fallback.html", """<!doctype html><html lang=123><title>Fallback</title>
            <style>@import url('theme.css?private');
              html {background:white; color:#bbb}
              .gradient {background:linear-gradient(#fff,#eee)}
            </style><script src="https://cdn.invalid/client.js?private"></script>
            <p>Flat fallback</p><p class="gradient">Gradient fallback</p>
            <a id="next" href="ready.html">Next</a></html>""")
        self.write("ready.html", """<!doctype html><html lang=en><title>Next</title>
            <p style="background:white;color:#ccc">New document</p></html>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(target), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
            looks=("dark",), steps=[{"name": "next", "click": "#next"}],
        ))
        rows = report["findings"]
        self.assertFalse(report["counts"]["complete"])
        self.assertTrue(any(f["status"] == "FAIL" and f.get("audit") == "html-lang-valid" for f in rows))
        self.assertEqual({f["rule"] for f in rows if f.get("reason") == "styles" and f["status"] == "UNKNOWN"},
                         {"color-contrast", "state-target-size", "type-user-scaling"})
        self.assertTrue(any(f.get("reason") == "scripts" and f["status"] == "UNKNOWN" for f in rows))
        self.assertTrue(any(f.get("look") == "dark" and f["status"] == "UNKNOWN" for f in rows))
        self.assertTrue(any(f["status"] == "REVIEW" and f.get("review") == "styles" and "ratio" in f for f in rows))
        self.assertEqual([f["status"] for f in rows if f.get("audit") == "pixel-contrast"], ["REVIEW"])
        self.assertEqual([f.get("state") for f in rows if f["rule"] == "color-contrast" and f["status"] == "FAIL"], ["next"])
        self.assertEqual(report["samples"]["initial"]["targets"], 0)
        self.assertNotIn("private", str(report))

    def test_missing_picture_pixels_stay_unread_and_hidden_broken_images_do_not_fail(self):
        self.write("black.png", make_png(1, 1, [(0, 0, 0)]))
        target = self.write("pictures.html", """<!doctype html><html lang=en><title>Pictures</title>
            <style>
              html {background:white} p {color:white}
              .blocked {background:white url("https://cdn.invalid/back.png?private")}
              .missing {background:white url("missing.png?private")}
              .loaded {background:white url("black.png")}
              .gradient {background:linear-gradient(white,white)}
            </style>
            <div class="blocked"><p>Blocked background</p></div><p class="missing">Missing background</p>
            <p class="loaded">Loaded background</p><p class="gradient">Faint gradient</p>
            <div style="display:none"><img id="hidden" src="missing.png"></div>
            <div style="opacity:0"><img id="transparent" width=40 height=40 src="missing.png"></div>
            <img id="visible" src="missing.png?private" width=40 height=40 alt="Chart">
            <img id="collapsed" src="missing.png" style="display:block;width:0;height:0" alt="Map">
            </html>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(target), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
        ))
        self.assertEqual([r["min_ratio"] for r in report["observations"]["pixel_runs"]], [21, 1])
        self.assertEqual(report["counts"]["text_unmeasured"], 2)
        self.assertEqual([f["status"] for f in report["findings"] if f.get("audit") == "pixel-contrast"], ["FAIL"])
        broken, = [f for f in report["findings"] if f.get("audit") == "broken-image-live"]
        self.assertEqual(broken["status"], "FAIL")
        self.assertEqual([report["names"][p].split()[0] for p in broken["places"]], ["img#visible", "img#collapsed"])
        self.assertNotIn("private", str(report))

    def test_live_runs_scripts_loads_real_images_and_samples_gradient_pixels(self):
        # 20x10 red PNG stretched to 120x20 (ratio 2:1 -> 6:1, distortion 3.0x).
        self.write("photo.png", make_png(20, 10, [(200, 30, 30)] * 200))
        page = self.write("app.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Live SPA</title>
<meta name="viewport" content="width=device-width">
<style>
  html { background: #fff; font: 16px/1.5 Arial; color: #111; }
  .grad { background: linear-gradient(90deg, #ffffff, #cccccc); color: #bbbbbb; padding: 8px; }
  button { padding: 8px 16px; background: #fff; border: 1px solid #222; }
</style>
</head>
<body>
  <main id="app"></main>
  <img src="photo.png" alt="Sample chart" style="width:120px;height:20px">
  <button>Okay</button>
  <script>
    const p = document.createElement('p');
    p.className = 'grad';
    p.textContent = 'Injected faint text on gradient';
    document.getElementById('app').appendChild(p);
  </script>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        report = self.loop.run_until_complete(livecheck._inspect_live_async(str(page), bounds, browser=self.browser))
        self.assertTrue(report["live"])
        audits = {(f["rule"], f.get("audit"), f["status"]) for f in report["findings"]}
        self.assertIn(("color-contrast", "pixel-contrast", "FAIL"), audits)
        self.assertIn(("shape-media-proportion", "media-aspect-distorted", "REVIEW"), audits)
        self.assertTrue(report["observations"]["pixel_runs"])

    def test_live_detects_invisible_focus_modal_escape_and_focus_loss(self):
        page = self.write("interactive.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Interactive</title>
<meta name="viewport" content="width=device-width">
<style>
  html { background: #fff; font: 16px/1.5 Arial; color: #111; }
  button { padding: 8px 16px; background: #eee; border: 1px solid #333; margin: 4px; }
  #no-ring:focus, #no-ring:focus-visible { outline: none; box-shadow: none; }
</style>
</head>
<body>
  <button id="no-ring">No ring</button>
  <button id="delete-me">Delete self</button>
  <button id="open-modal">Open dialog</button>
  <dialog id="dlg"><button id="inside">Inside</button></dialog>
  <script>
    document.getElementById('delete-me').addEventListener('click', (e) => {
      e.target.remove();
    });
    document.getElementById('open-modal').addEventListener('click', () => {
      document.getElementById('dlg').showModal();
    });
  </script>
</body></html>""")
        steps = self.write("steps.yaml", """
- name: delete-focused
  click: "#delete-me"
  wait_ms: 100
- name: open-dialog
  click: "#open-modal"
  wait_ms: 100
""")
        bounds = pagecheck.limits(PROFILE["targets"])
        steps_list = livecheck.load_steps(str(steps))
        report = self.loop.run_until_complete(livecheck._inspect_live_async(str(page), bounds, steps=steps_list, browser=self.browser))
        audits = {(f["rule"], f.get("audit")) for f in report["findings"]}
        self.assertIn(("state-focus-visible", "focus-not-visible"), audits)
        self.assertIn(("state-focus-recovery", "focus-lost"), audits)
        self.assertTrue({"state-focus-visible", "state-focus-recovery", "state-modal-focus"} <= set(report["live_rules"]))
        self.assertNotIn("state-character-shortcuts", report["live_rules"])
        self.assertEqual(report["states"], ["initial", "delete-focused", "open-dialog"])
        lost = next(f for f in report["findings"] if f.get("audit") == "focus-lost")
        self.assertIn("Delete self", report["names"][lost["where"]])

    def test_same_origin_rejects_prefix_bypass(self):
        origin = "http://127.0.0.1:8000"
        self.assertTrue(livecheck._same_origin("http://127.0.0.1:8000/app.html", origin))
        self.assertFalse(livecheck._same_origin("http://127.0.0.1:80000/app.html", origin))
        self.assertFalse(livecheck._same_origin("http://127.0.0.1:8000.evil.example/app.html", origin))

    def test_live_http_localhost_skips_scripts_unknown_and_flags_borderless_forced_colors(self):
        html = b"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Local HTTP Live</title>
<meta name="viewport" content="width=device-width">
<style>
  html { background: #fff; font: 16px/1.5 Arial; color: #111; }
  .flat { background: #1d4ed8; color: #fff; border: none; outline: none; padding: 10px 16px; }
</style>
</head>
<body>
  <main id="app"><p>Initial content</p></main>
  <button class="flat" id="go">Go</button>
  <button type="button" id="publish">Publish</button>
  <div role="tablist" aria-label="Queues">
    <button role="tab" aria-selected="true">Drafts</button>
    <button role="tab" aria-selected="false" onclick="post('queue')">Queued</button>
  </div>
  <form novalidate>
    <input type="search" aria-label="Filter">
    <input type="email" aria-label="Email" required>
    <button>Save</button>
  </form>
  <dialog><button>Continue</button></dialog>
  <script>
    const p = document.createElement('p');
    p.textContent = 'Mounted over HTTP';
    document.getElementById('app').appendChild(p);
    const post = action => fetch('/' + action, {method: 'POST'});
    const go = document.querySelector('#go');
    for (const event of ['focus', 'mouseenter', 'pointerdown']) {
      go.addEventListener(event, () => post(event));
    }
    for (const event of ['keydown', 'input', 'change', 'submit']) {
      document.addEventListener(event, e => { e.preventDefault(); post(event); });
    }
    document.querySelector('#publish').onclick = () => {
      post('publish');
      document.querySelector('dialog').showModal();
      for (const version of [1, 2]) {
        const script = document.createElement('script');
        script.src = '/missing.js?v=' + version;
        document.head.append(script);
      }
    };
  </script>
</body></html>"""
        posts = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                posts.append(self.path)
                self.send_response(204)
                self.end_headers()

            def do_GET(self):
                if self.path.startswith("/missing.js"):
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)

            def log_message(self, format, *args):
                pass

        url = self.localhost(Handler) + "/index.html"
        started = monotonic()
        report = livecheck.inspect_live(url, PROFILE)
        elapsed = monotonic() - started

        self.assertLess(elapsed, 30.0)
        self.assertTrue(report["live"])
        self.assertFalse(any(f["status"] == "UNKNOWN" and f.get("reason") == "scripts" for f in report["findings"]))
        borderless = [
            f for f in report["findings"]
            if f["rule"] == "color-forced-colors" and f.get("audit") == "forced-colors-boundary"
            and "borderless" in f["observed"]
        ]
        self.assertEqual(len(borderless), 1)
        self.assertEqual(borderless[0]["status"], "REVIEW")
        self.assertIn("Go", report["names"][borderless[0]["where"]])
        self.assertEqual(posts, [])
        self.assertTrue(any(f["observed"] == "keyboard interaction not exercised" for f in report["findings"]))
        automatic = {"state-keyboard", "state-modal-focus", "state-focus-visible", "state-character-shortcuts",
                     "state-input-preservation", "state-persistence", "state-direct-links", "state-component-states"}
        self.assertTrue(automatic.isdisjoint(report["live_rules"]))
        self.assertIn("time-motion", report["live_rules"])

        # Authorizing a click does not authorize a Tab/Escape sweep in the resulting modal.
        bounds = pagecheck.limits(PROFILE["targets"])
        scripted = self.loop.run_until_complete(livecheck._inspect_live_async(
            url, bounds, browser=self.browser, steps=[{"name": "publish", "click": "#publish"}],
        ))
        self.assertEqual(posts, ["/publish"])
        self.assertTrue(automatic.isdisjoint(scripted["live_rules"]))
        self.assertIn("state-focus-recovery", scripted["live_rules"])
        broken = [f for f in scripted["findings"] if f.get("audit") == "broken-local-resource"]
        self.assertEqual([f["state"] for f in broken], ["publish"])
        self.assertIn("1 stylesheet/script resource(s) failed to load: 404 /missing.js", broken[0]["observed"])

    def test_compound_step_across_documents_and_exploration_replay(self):
        page = self.write("start.html", """<!doctype html><html lang="en">
            <title>Start</title><style>html { background:white }</style>
            <a id="open" href="edit.html">Open</a></html>""")
        self.write("edit.html", """<!doctype html><html lang="en"><title>Edit</title>
            <style>html { overflow:hidden; background:white }
                   button { appearance:none; background:white; color:black }</style>
            <input id="draft"><p id="message" role="status"></p>
            <div id="choices" hidden>
              <button onclick="document.title='First'; this.remove()">First</button>
              <button onclick="document.title='Second'; this.remove()">Second</button>
              <a href="#info" style="position:absolute;top:3000px">Unreachable</a>
              <p hidden>Hidden</p>
            </div>
            <script>
              document.querySelector('#draft').onkeydown = function (event) {
                if (event.key !== 'Enter' || this.value !== 'ready') return;
                document.querySelector('#message').textContent = 'Draft ready';
                document.querySelector('#choices').hidden = false;
                this.remove();
              };
            </script></html>""")
        steps = livecheck.parse_steps(b"""
- name: edit
  press: Enter
  fill: '#draft'
  value: ready
  click: '#open'
  wait_ms: 0
""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), steps=steps, browser=self.browser,
        ))
        counts = report["counts"]
        self.assertEqual((counts["text_runs"], counts["text_unmeasured"], counts["text_skipped"]), (4, 1, 1))
        self.assertEqual((counts["targets"], counts["targets_unmeasured"]), (3, 1))
        self.assertEqual((counts["text_coverage"], counts["target_coverage"]), (4 / 5, 3 / 4))
        self.assertFalse(counts["complete"])
        self.assertTrue(any(f.get("state") == "edit" and f.get("reason") == "unseen" for f in report["findings"]))

        snaps, graph = self.loop.run_until_complete(ui_extract._extract_async(
            str(page), live=True, steps=steps, explore=True, max_states=4, browser=self.browser,
        ))
        self.assertEqual([s["title"] for s in snaps], ["Start", "Edit", "First", "Second"])
        self.assertTrue(graph["states"]["state:edit"]["flags"]["dirty"])
        first = graph["transitions"][0]
        trigger = next(n["id"] for n in snaps[0]["nodes"] if n["selector"] == "#open")
        self.assertEqual((first["action"], first["control_id"]), ("click", trigger))
        delta = first["observed_delta"]
        self.assertEqual(delta["actions"], ["click", "input", "key"])
        self.assertTrue(delta["route_changed"])
        self.assertIn("Draft ready", [a["text"] for a in delta["live_announcements"]])

    def test_live_automatic_navigation_keeps_original_document(self):
        self.write("next.html", """<!doctype html><title>Destination</title>
            <script>throw new Error("automatic navigation escaped")</script>""")
        page = self.write("navigation.html", """<!doctype html><html lang="en">
            <title>Original page</title><main>
              <a aria-expanded="false" href="next.html">Details</a>
              <button aria-pressed="false" onclick="location.assign('next.html')">View item</button>
              <button type="button" onclick="setTimeout(() => location.replace('next.html'), 0)">Open item</button>
              <button type="button" id="inert-action">Preview report</button>
            </main></html>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
        ))
        audits = {f.get("audit") for f in report["findings"]}
        self.assertNotIn("runtime-page-error", audits)
        self.assertNotIn("stale-aria-state", audits)
        dead = next(f for f in report["findings"] if f.get("audit") == "dead-button-live")
        self.assertEqual(len(dead["places"]), 1)
        self.assertIn("Preview report", report["names"][dead["where"]])

    def test_live_contrast_follows_disabled_aria_and_enabled_steps(self):
        page = self.write("save.html", """<!doctype html><html lang="en">
            <title>Draft</title><meta name="viewport" content="width=device-width">
            <style>
              html { background: white; color: black; }
              button { appearance: none; background: white; color: black; padding: 10px; }
              #save { color: #bbb; }
            </style>
            <button id="save" disabled>Save draft</button>
            <button id="preview">Preview</button>
            <button id="enable">Allow saving</button>
            <button id="dim">Change colour</button>
            <script>
              const save = document.querySelector('#save');
              document.querySelector('#preview').onclick = () => {
                save.disabled = false;
                save.setAttribute('aria-disabled', 'true');
              };
              document.querySelector('#enable').onclick = () => save.removeAttribute('aria-disabled');
              document.querySelector('#dim').onclick = () => save.style.color = '#999';
            </script></html>""")
        steps = [{"name": name, "click": f"#{name}"} for name in ("preview", "enable", "dim")]
        steps.append({"name": "unchanged", "wait_ms": 0})
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser, steps=steps,
        ))
        contrast = [f for f in report["findings"] if f["rule"] == "color-contrast"]
        initial = next(f for f in contrast if f["disposition"] == "exempt")
        rows = [f for f in contrast if f["where"] == initial["where"]]
        self.assertEqual([(f.get("state"), f["status"], f["disposition"]) for f in rows], [
            (None, "REVIEW", "exempt"),
            ("preview", "REVIEW", "unresolved"),
            ("enable", "FAIL", "violation"),
            ("dim", "FAIL", "violation"),
        ])
        self.assertEqual(rows[1]["review"], "aria-disabled")
        self.assertGreater(rows[3]["ratio"], rows[2]["ratio"])

    def test_live_reused_text_slot_keeps_distinct_failures_but_not_repeats_or_form_values(self):
        origin, _ = self.serve({"/": (200, "text/html", """<!doctype html><html lang=en><title>Statement</title>
            <style>html {background:white} p {color:#bbb} button {background:white;color:black;padding:10px}</style>
            <p>Private amount</p><button>Review</button>
            <input aria-label="Account" name="private-account" value="private first">
            <textarea>private draft</textarea>
            <script>
              document.querySelector('button').onclick = () => {
                document.querySelector('p').textContent = 'Private balance';
                document.querySelector('input').value = 'private second';
              };
            </script></html>""")})
        evidence = {}
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            origin + "/", pagecheck.limits(PROFILE["targets"]), browser=self.browser, evidence=evidence,
            steps=[{"name": "review", "click": "button"}, {"name": "repeat", "wait_ms": 0}],
        ))
        rows = [f for f in report["findings"] if f["rule"] == "color-contrast" and f["status"] == "FAIL"]
        self.assertEqual([r.get("state") for r in rows], [None, "review"])
        label = report["names"][rows[0]["where"]]
        self.assertIn("Private amount", label)
        self.assertIn("Private balance", label)
        base = rows[0]["where"].partition(" [childNodes[")[0]
        samples = report["samples"]
        self.assertNotEqual(samples["initial"]["anchors"][base], samples["review"]["anchors"][base])
        self.assertNotIn("anchors", samples["repeat"])
        _, account, draft = (row["where"] for row in report["observations"]["targets"])
        self.assertEqual(evidence["initial"]["anchors"][account], evidence["review"]["anchors"][account])
        self.assertNotIn(account, samples["initial"]["anchors"])
        self.assertNotIn(draft, evidence["initial"]["anchors"])
        self.assertNotIn("private", str((samples, evidence)).lower())

    def test_live_step_runtime_failures_follow_each_state_and_explicit_navigation(self):
        page = self.write("steps.html", """<!doctype html><html lang="en">
            <title>Start</title>
            <button id="load" type="button">Load chart</button>
            <a id="next" href="next.html">Next</a>
            <script>
              document.querySelector('#load').onclick = () => {
                const script = document.createElement('script');
                script.src = 'missing-chart.js';
                document.head.append(script);
                const image = document.createElement('img');
                image.width = image.height = 100;
                image.src = 'missing-chart.png';
                document.body.append(image);
                throw new Error('chart click failed');
              };
              throw new Error('initialization failed');
            </script></html>""")
        self.write("next.html", """<!doctype html><html lang="en">
            <title>Destination</title><link rel="stylesheet" href="missing-theme.css">
            <main>Destination</main><script>throw new Error('destination failed')</script></html>""")
        steps = [
            {"name": "chart", "click": "#load"},
            {"name": "unchanged", "wait_ms": 0},
            {"name": "destination", "click": "#next"},
        ]
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser, steps=steps,
        ))
        errors = [f for f in report["findings"] if f.get("audit") == "runtime-page-error"]
        self.assertEqual([(f["state"], f["status"]) for f in errors],
                         [("initial", "FAIL"), ("chart", "FAIL"), ("destination", "FAIL")])
        self.assertIn("chart click failed", errors[1]["observed"])
        self.assertIn("destination failed", errors[2]["observed"])
        broken = [f for f in report["findings"] if f.get("audit") == "broken-local-resource"]
        self.assertEqual([(f["state"], f["status"]) for f in broken],
                         [("chart", "REVIEW"), ("destination", "REVIEW")])
        self.assertIn("missing-chart.js", broken[0]["observed"])
        self.assertIn("missing-theme.css", broken[1]["observed"])
        images = [f["state"] for f in report["findings"] if f.get("audit") == "broken-image-live"]
        self.assertEqual(images, ["chart"])
        for status in ("FAIL", "REVIEW"):
            self.assertEqual(report["counts"][status], sum(f["status"] == status for f in report["findings"]))

    def test_live_detects_motion_transparency_dead_link_and_ax_tree(self):
        page = self.write("live_extra.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Live Extra</title>
<meta name="viewport" content="width=device-width">
<style>
  html { background: #fff; font: 16px/1.5 Arial; color: #111; }
  @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
  .spin { animation: spin 2s linear infinite; display: inline-block; padding: 8px; }
  .glass { backdrop-filter: blur(8px); background: rgba(255,255,255,0.6); padding: 8px; }
</style>
</head>
<body>
  <main>
    <div class="spin">Loading...</div>
    <div class="glass">Translucent header</div>
    <a href="#">Placeholder link</a>
  </main>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        report = self.loop.run_until_complete(livecheck._inspect_live_async(str(page), bounds, browser=self.browser))
        audits = {(f["rule"], f.get("audit")) for f in report["findings"]}
        self.assertIn(("time-motion", "motion-not-reduced"), audits)
        self.assertIn(("depth-effects", "unbacked-transparency"), audits)
        self.assertIn(("state-dead-controls", "dead-control-live"), audits)
        self.assertTrue(report["observations"]["ax_tree"]["available"])
        self.assertGreater(report["observations"]["ax_tree"]["nodes"], 0)

    def test_live_detects_wiped_input_and_bare_character_shortcuts(self):
        page = self.write("live_new_rules.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Input &amp; Shortcuts</title>
<meta name="viewport" content="width=device-width">
<style>html { background: #fff; color: #111; font: 16px/1.5 Arial; }</style>
</head>
<body>
  <main>
    <h1>Editor</h1>
    <p id="out" role="status">idle</p>
    <form id="f" novalidate>
      <label for="name">Name</label><input id="name" type="text">
      <label for="email">Email</label><input id="email" type="email" required>
      <button type="submit">Save</button>
    </form>
  </main>
  <script>
    document.getElementById('f').addEventListener('submit', e => {
      e.preventDefault();
      document.getElementById('name').value = '';
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'j') document.getElementById('out').textContent = 'moved';
    });
  </script>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        report = self.loop.run_until_complete(livecheck._inspect_live_async(str(page), bounds, browser=self.browser))
        audits = {(f["rule"], f.get("audit")) for f in report["findings"]}
        self.assertIn(("state-input-preservation", "input-wiped-on-error"), audits)
        self.assertIn(("state-character-shortcuts", "bare-character-shortcut"), audits)
        self.assertTrue({"state-input-preservation", "state-character-shortcuts"} <= set(report["live_rules"]))
        self.assertNotIn("state-persistence", report["live_rules"])
        self.assertNotIn("state-modal-focus", report["live_rules"])

    def test_live_hostile_spa_uncaught_js_error_and_cls_detection(self):
        page = self.write("hostile_spa.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Hostile SPA</title>
<meta name="viewport" content="width=device-width">
<style>html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; } main { padding: 16px; }</style>
</head>
<body>
  <main id="app">
    <h1>Main content</h1>
    <div style="height:500px;background:#e2e8f0;padding:16px">Important tall content block that will shift sharply downward without user input.</div>
  </main>
  <script>
    setTimeout(() => { throw new Error("hostile boom"); }, 10);
    requestAnimationFrame(() => {
      setTimeout(() => {
        const banner = document.createElement('div');
        banner.style.cssText = 'height:350px;background:#fef3c7;border:1px solid #d97706;';
        banner.textContent = 'Late injected banner';
        const app = document.getElementById('app');
        app.insertBefore(banner, app.firstChild);
      }, 40);
    });
  </script>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        report = self.loop.run_until_complete(livecheck._inspect_live_async(str(page), bounds, browser=self.browser))
        self.assertTrue(report["live"])
        audits = {(f["rule"], f.get("audit"), f["status"]) for f in report["findings"]}
        self.assertIn(("time-layout-shift", "layout-shift-live", "FAIL"), audits)

    def test_live_precision_respecting_reduced_motion_and_reduced_transparency(self):
        page = self.write("respectful.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Respectful Media Queries</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
  .spin { animation: spin 2s linear infinite; display: inline-block; padding: 8px; }
  .glass { backdrop-filter: blur(8px); background: rgba(255,255,255,0.6); padding: 8px; }
  @media (prefers-reduced-motion: reduce) { .spin { animation: none !important; } }
  @media (prefers-reduced-transparency: reduce) { .glass { backdrop-filter: none !important; background: #ffffff !important; } }
</style>
</head>
<body><main><div class="spin">Spinner</div><div class="glass">Card</div></main></body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        report = self.loop.run_until_complete(livecheck._inspect_live_async(str(page), bounds, browser=self.browser))
        audit_ids = {f.get("audit") for f in report["findings"]}
        self.assertNotIn("motion-not-reduced", audit_ids)
        self.assertNotIn("unbacked-transparency", audit_ids)

    def test_live_modal_escape_review_shift_tab_and_state_contrast_drop(self):
        page = self.write("states.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>State Probes</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; padding: 16px; }
  button { padding: 10px 16px; background: #1e293b; color: #f1f5f9; border: 1px solid #0f172a; }
  .faint:hover, .faint:focus { background: #e2e8f0; color: #cbd5e1; }
  #good-hover:hover, #good-hover:focus { background: #0f172a; color: #ffffff; }
</style>
</head>
<body>
  <button id="bad-hover" class="faint" type="button">Bad hover</button>
  <button id="aria" class="faint" aria-disabled="true">ARIA only</button>
  <fieldset disabled><button id="inactive" class="faint">Inactive</button></fieldset>
  <button id="good-hover" type="button">Good hover</button>
  <div id="custom-dlg" role="dialog" aria-modal="true" aria-label="Custom dialog" style="border:1px solid #111;padding:16px;margin-top:16px">
    <button id="dlg-btn" type="button">Stay open</button>
  </div>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        report = self.loop.run_until_complete(livecheck._inspect_live_async(str(page), bounds, browser=self.browser))
        hits = {(f["rule"], f.get("audit"), f["status"]) for f in report["findings"]}
        self.assertIn(("color-contrast", "state-contrast-drop", "FAIL"), hits)
        self.assertIn(("state-modal-focus", "modal-no-escape", "REVIEW"), hits)
        self.assertIn(("state-modal-focus", "modal-focus-escape", "FAIL"), hits)
        drops = [f for f in report["findings"] if f.get("audit") == "state-contrast-drop"]
        for label, status, decision in (("Bad hover", "FAIL", "violation"), ("ARIA only", "REVIEW", "unresolved")):
            rows = [f for f in drops if label in report["names"][f["where"]]]
            self.assertEqual({(f["state"], f["status"], f["disposition"]) for f in rows},
                             {("hover", status, decision), ("focus", status, decision)})
        for f in drops:
            name = report["names"][f["where"]]
            self.assertNotIn("Good hover", name)
            self.assertNotIn("Inactive", name)

    def test_live_state_contrast_tracks_nested_ink_gradients_and_translucent_layers(self):
        page = self.write("paint.html", """<!doctype html><html lang=en><title>Labels</title>
            <style>
              html {background:white}
              button {appearance:none; padding:12px; background:white; color:black; border:none; font:16px Arial}
              #gradient:is(:hover,:focus) {background:linear-gradient(90deg, #ddd, white 40%)}
              #gradient:is(:hover,:focus) strong {color:#6c7b67}
              #gradient strong {font-weight:400}
              #alpha {background:black; color:white}
              #alpha span {transition:background-color 120ms}
              #alpha:focus span {background:#fffd}
              #uncertain {background:linear-gradient(#111, black); color:white}
              #uncertain:hover {background:linear-gradient(white, #eee)}
              #inactive:hover {background:black}
            </style>
            <button id=gradient>Keep <strong id=receipt>receipt</strong></button>
            <button id=alpha>View <span>details</span></button>
            <button id=uncertain aria-disabled=true>Unavailable</button>
            <fieldset disabled>
              <button id=inactive>Disabled</button>
              <input type=checkbox aria-labelledby=receipt>
            </fieldset></html>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
        ))
        rows = [row for row in report["findings"] if row.get("audit") == "state-contrast-drop"]
        self.assertEqual(len(rows), 4)
        receipts = [row for row in rows if "receipt" in report["names"][row["where"]]]
        self.assertEqual({row["state"] for row in receipts}, {"hover", "focus"})
        for receipt in receipts:
            self.assertEqual((receipt["status"], receipt["worst_bg"]), ("FAIL", "#ffffff"))
            self.assertGreater(receipt["ratio"], 4.49995)
            self.assertLess(receipt["ratio"], receipt["limit"])
            self.assertIn("<4.5:1", receipt["observed"])
            self.assertEqual(receipt["rest_ratio"], 21)
        details, = [row for row in rows if "details" in report["names"][row["where"]]]
        self.assertEqual((details["status"], details["state"], details["disposition"]), ("FAIL", "focus", "violation"))
        self.assertEqual(details["background"], ["#000000", "#ffffffdd"])
        unavailable, = [row for row in rows if "Unavailable" in report["names"][row["where"]]]
        self.assertEqual((unavailable["review"], unavailable["status"], unavailable["disposition"]),
                         ("aria-disabled", "REVIEW", "unresolved"))

    def test_live_state_contrast_does_not_compare_replacements_or_guess_missing_and_covered_ink(self):
        page = self.write("uncertain.html", """<!doctype html><html lang=en><title>Changing labels</title>
            <style>
              html {background:white}
              button {appearance:none; background:white; color:black; padding:12px; border:none; position:relative}
              button:focus {color:#bbb}
              #missing:focus {background:white url(missing.png)}
              #covered:focus i {position:absolute; inset:0; background:black; pointer-events:none}
              #improves {color:#ddd}
              #improves:focus {color:#bbb}
              #effect:focus {opacity:.25; color:black; background:linear-gradient(white, #eee)}
            </style>
            <button id=missing>Missing</button>
            <button id=covered>Covered<i></i></button>
            <button id=replace onfocus="this.replaceChildren('Changed')">Original</button>
            <button id=redirect onfocus="this.blur()">Never focused</button>
            <button id=improves>Improving</button>
            <button id=effect><span>Faded text</span></button></html>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
        ))
        rows = [row for row in report["findings"] if row.get("audit", "").startswith("state-contrast")]
        self.assertFalse([row for row in rows if row["audit"] == "state-contrast-drop"])
        uncertain = [report["names"][row["where"]] for row in rows if row["status"] == "UNKNOWN"]
        for label in ("Covered", "Missing"):
            self.assertTrue(any(label in name for name in uncertain), uncertain)
        direct = [row for row in rows if row["status"] == "FAIL"]
        self.assertEqual(len(direct), 2)
        for label in ("Changed", "Improving"):
            failure, = [row for row in direct if label in report["names"][row["where"]]]
            self.assertEqual((failure["audit"], failure["state"]), ("state-contrast", "focus"))
            self.assertNotIn("rest_ratio", failure)
        effect, = [row for row in rows if "Faded text" in report["names"][row["where"]]]
        self.assertEqual((effect["status"], effect["review"], effect["disposition"]), ("REVIEW", "effect", "unresolved"))

    def test_live_active_paint_distinguishes_gradient_only_feedback_and_checks_the_hit(self):
        page = self.write("active.html", """<!doctype html><html lang=en><title>Press</title>
            <style>
              html {background:white}
              button {appearance:none; color:white; background:linear-gradient(black,#222);
                      padding:12px; border:none; outline:none}
              #distinct:active {background-image:linear-gradient(#224,#449)}
              #faint {background:#111; margin-left:16px}
              #faint:active {background:#121212}
              #hidden {position:relative; display:inline-block}
              #hidden i {position:absolute; inset:0; background:white}
            </style>
            <button id=distinct>Gradient feedback</button>
            <button id=same>Unchanged</button>
            <button id=faint>One level</button>
            <div id=hidden><button>Obstructed</button><i></i></div></html>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
        ))
        same, = [row for row in report["findings"] if row.get("audit") == "active-same-as-hover"]
        names = [report["names"][place] for place in same["places"]]
        self.assertEqual(len(names), 2, names)
        for label in ("Unchanged", "One level"):
            self.assertTrue(any(label in name for name in names), names)

    def test_live_click_not_hover_ime_composition_and_boundary_data(self):
        flawed = self.write("new_live_flawed.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Live Must Flaws</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  form { display: flex; flex-wrap: nowrap; white-space: nowrap; }
  .mirror { display: inline-block; flex: 0 0 auto; }
  button { padding: 8px 16px; flex: 0 0 auto; }
</style>
</head>
<body>
  <form id="f">
    <input id="q" type="text" aria-label="Search">
    <span id="m" class="mirror"></span>
    <button id="go" type="submit">Go</button>
  </form>
  <button id="hover-submit" type="button">Hover trap</button>
  <script>
    const f = document.getElementById('f');
    const q = document.getElementById('q');
    const m = document.getElementById('m');
    q.addEventListener('input', () => { m.textContent = q.value; });
    q.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') f.requestSubmit();
    });
    document.getElementById('hover-submit').addEventListener('mouseenter', () => {
      f.requestSubmit();
    });
  </script>
</body></html>""")
        clean = self.write("new_live_clean.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Live Must Clean</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; padding: 16px; }
  form { display: flex; gap: 8px; flex-wrap: wrap; max-width: 100%; }
  input { min-width: 0; max-width: 100%; flex: 1 1 200px; min-height: 44px; padding: 8px; }
  button { min-height: 44px; padding: 8px 16px; }
</style>
</head>
<body>
  <form id="f">
    <label for="q">Search</label>
    <input id="q" type="text">
    <button id="go" type="submit">Go</button>
  </form>
  <script>
    document.getElementById('q').addEventListener('keydown', (e) => {
      if (e.isComposing || e.keyCode === 229) return;
    });
  </script>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        rep_bad = self.loop.run_until_complete(livecheck._inspect_live_async(str(flawed), bounds, browser=self.browser))
        bad_audits = {(f["rule"], f.get("audit"), f["status"]) for f in rep_bad["findings"]}
        self.assertIn(("state-click-not-hover", "action-on-hover-or-focus", "FAIL"), bad_audits)
        self.assertIn(("state-ime-composition", "ime-key-triggers-command", "FAIL"), bad_audits)
        self.assertIn(("state-boundary-data", "boundary-data-action-unreachable", "FAIL"), bad_audits)

        rep_ok = self.loop.run_until_complete(livecheck._inspect_live_async(str(clean), bounds, browser=self.browser))
        ok_audits = {f.get("audit") for f in rep_ok["findings"]}
        for unexpected in ("action-on-hover-or-focus", "ime-key-triggers-command", "boundary-data-action-unreachable", "boundary-data-overflow"):
            self.assertNotIn(unexpected, ok_audits)

    def test_live_input_normalization_and_persistence(self):
        flawed = self.write("norm_persist_bad.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Norm Persist Bad</title>
<meta name="viewport" content="width=device-width">
<style>html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; padding: 16px; }</style>
</head>
<body>
  <main>
    <form>
      <label for="phone">Phone</label>
      <input id="phone" type="tel" pattern="[0-9]+">
      <label for="q">Filter</label>
      <input id="q" type="search" name="filter">
    </form>
  </main>
  <script>
    if (sessionStorage.visited) throw new Error("reload failed");
    sessionStorage.visited = "yes";
  </script>
</body></html>""")
        clean = self.write("norm_persist_ok.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Norm Persist Ok</title>
<meta name="viewport" content="width=device-width">
<style>html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; padding: 16px; }</style>
</head>
<body>
  <main>
    <form>
      <label for="email">Email</label>
      <input id="email" type="email">
      <label for="q">Filter</label>
      <input id="q" type="search" name="filter">
    </form>
  </main>
  <script>
    const q = document.getElementById('q');
    const saved = sessionStorage.getItem('dv_q');
    if (saved) q.value = saved;
    q.addEventListener('input', () => sessionStorage.setItem('dv_q', q.value));
  </script>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        rep_bad = self.loop.run_until_complete(livecheck._inspect_live_async(str(flawed), bounds, browser=self.browser))
        bad_audits = {(f["rule"], f.get("audit"), f["status"]) for f in rep_bad["findings"]}
        self.assertIn(("state-input-normalization", "valid-variant-rejected", "REVIEW"), bad_audits)
        self.assertIn(("state-persistence", "filter-not-persisted", "REVIEW"), bad_audits)
        reload_errors = [f for f in rep_bad["findings"] if f.get("audit") == "runtime-page-error"]
        self.assertEqual([f["state"] for f in reload_errors], ["initial"])
        self.assertIn("reload failed", reload_errors[0]["observed"])

        rep_ok = self.loop.run_until_complete(livecheck._inspect_live_async(str(clean), bounds, browser=self.browser))
        ok_audits = {f.get("audit") for f in rep_ok["findings"]}
        self.assertNotIn("valid-variant-rejected", ok_audits)
        self.assertNotIn("filter-not-persisted", ok_audits)

    def test_live_print_pagination_and_audio_exclusivity_probes(self):
        bad_print = self.write("print_bad.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Print Bad</title>
<meta name="viewport" content="width=device-width">
<style>
  @font-face { font-family: 'Slow'; src: local('Arial'); font-display: block; }
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  nav { position: fixed; top: 0; left: 0; right: 0; height: 48px; background: #eee; }
</style>
</head>
<body>
  <nav>Fixed nav</nav>
  <main style="padding-top:60px">
    <p style="font-family:'Slow';font-weight:700">Synthetic bold</p>
    <svg width="120" height="80" viewBox="0 0 120 80"><path d="M 10 40 C 30 0, 90 0, 110 40" fill="none" stroke="#111"/></svg>
  </main>
  <audio autoplay></audio>
</body></html>""")
        ok_print = self.write("print_ok.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Print Ok</title>
<meta name="viewport" content="width=device-width">
<style>
  @font-face { font-family: 'CleanSans'; src: local('Arial'); font-display: swap; font-weight: 400 700; }
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 'CleanSans', Arial; }
  nav { position: fixed; top: 0; left: 0; right: 0; height: 48px; background: #eee; }
  @media print { nav { display: none; } }
</style>
</head>
<body>
  <nav>Fixed nav</nav>
  <main style="padding-top:60px">
    <p style="font-weight:700">True bold range</p>
    <svg width="120" height="80" viewBox="0 0 120 80"><path d="M 10 40 L 60 20 L 110 40" fill="none" stroke="#111"/></svg>
  </main>
  <audio controls></audio>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        rep_bad = self.loop.run_until_complete(livecheck._inspect_live_async(str(bad_print), bounds, browser=self.browser))
        bad_audits = {(f["rule"], f.get("audit")) for f in rep_bad["findings"]}
        self.assertIn(("space-print-pagination", "print-pagination-risk"), bad_audits)
        self.assertIn(("time-audio-separation", "unmuted-autoplay-no-controls"), bad_audits)
        self.assertIn(("type-font-loading", "font-display-block"), bad_audits)
        self.assertIn(("type-font-synthesis", "faux-font-synthesis"), bad_audits)
        self.assertIn(("shape-interpolation-bounds", "overshooting-chart-curve"), bad_audits)

        rep_ok = self.loop.run_until_complete(livecheck._inspect_live_async(str(ok_print), bounds, browser=self.browser))
        ok_audits = {f.get("audit") for f in rep_ok["findings"]}
        for bad in (
            "print-pagination-risk", "unmuted-autoplay-no-controls",
            "font-display-block", "faux-font-synthesis", "overshooting-chart-curve",
        ):
            self.assertNotIn(bad, ok_audits)

    def test_live_component_states_ephemeral_dwell_and_direct_links(self):
        bad = self.write("wave2_bad.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Wave 2 Bad</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  button.flat { background: #1d4ed8; color: #fff; border: 1px solid #1e3a8a; padding: 10px 16px; min-height: 44px; }
  button.flat:hover { background: #1e40af; }
  [role="tab"] { min-height: 44px; padding: 8px 14px; background: #f1f5f9; border: 1px solid #334155; }
  [role="tab"]:active { background: #cbd5e1; }
</style>
</head>
<body>
  <button class="flat" id="same-active">Save changes</button>
  <div role="tablist" aria-label="Views">
    <button role="tab" id="tab1" aria-selected="true" aria-controls="p1">First</button>
    <button role="tab" id="tab2" aria-selected="false" aria-controls="p2">Second</button>
  </div>
  <div id="p1" role="tabpanel">Panel one</div>
  <div id="p2" role="tabpanel" hidden>Panel two</div>
  <div id="toast" role="status">Saved draft successfully</div>
  <script>
    setTimeout(() => { document.getElementById('toast').style.display = 'none'; }, 120);
    const t1 = document.getElementById('tab1'), t2 = document.getElementById('tab2');
    const p1 = document.getElementById('p1'), p2 = document.getElementById('p2');
    t1.onclick = () => { t1.setAttribute('aria-selected','true'); t2.setAttribute('aria-selected','false'); p1.hidden = false; p2.hidden = true; };
    t2.onclick = () => { t2.setAttribute('aria-selected','true'); t1.setAttribute('aria-selected','false'); p2.hidden = false; p1.hidden = true; };
  </script>
</body></html>""")
        good = self.write("wave2_ok.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Wave 2 Ok</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  button.ok { background: #1d4ed8; color: #fff; border: 1px solid #1e3a8a; padding: 10px 16px; min-height: 44px; }
  button.ok:hover { background: #1e40af; }
  button.ok:active { background: #172554; transform: translateY(1px); }
  [role="tab"] { min-height: 44px; padding: 8px 14px; background: #f1f5f9; border: 1px solid #334155; }
  [role="tab"]:active { background: #cbd5e1; }
</style>
</head>
<body>
  <button class="ok" id="distinct-active">Save changes</button>
  <div role="tablist" aria-label="Views">
    <button role="tab" id="tab1" aria-selected="true" aria-controls="p1">First</button>
    <button role="tab" id="tab2" aria-selected="false" aria-controls="p2">Second</button>
  </div>
  <div id="p1" role="tabpanel">Panel one</div>
  <div id="p2" role="tabpanel" hidden>Panel two</div>
  <script>
    const t1 = document.getElementById('tab1'), t2 = document.getElementById('tab2');
    const p1 = document.getElementById('p1'), p2 = document.getElementById('p2');
    t1.onclick = () => { location.hash = '#first'; t1.setAttribute('aria-selected','true'); t2.setAttribute('aria-selected','false'); p1.hidden = false; p2.hidden = true; };
    t2.onclick = () => { location.hash = '#second'; t2.setAttribute('aria-selected','true'); t1.setAttribute('aria-selected','false'); p2.hidden = false; p1.hidden = true; };
  </script>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        rep_bad = self.loop.run_until_complete(livecheck._inspect_live_async(str(bad), bounds, browser=self.browser))
        bad_audits = {(f["rule"], f.get("audit")) for f in rep_bad["findings"]}
        self.assertIn(("state-component-states", "active-same-as-hover"), bad_audits)
        self.assertIn(("time-ephemeral-dwell", "ephemeral-dwell-too-short"), bad_audits)
        self.assertIn(("state-direct-links", "tab-view-without-url-state"), bad_audits)

        rep_ok = self.loop.run_until_complete(livecheck._inspect_live_async(str(good), bounds, browser=self.browser))
        ok_audits = {f.get("audit") for f in rep_ok["findings"]}
        for bad_audit in ("active-same-as-hover", "ephemeral-dwell-too-short", "auto-dismissed-error", "tab-view-without-url-state"):
            self.assertNotIn(bad_audit, ok_audits)

    def test_live_reused_notice_css_dismissal_and_last_step(self):
        page = self.write("notices.html", """<!doctype html><html lang=en><title>Draft</title>
            <style>
              @keyframes vanish { to { visibility: hidden } }
              .saved { animation: vanish 180ms steps(1,end) forwards }
            </style>
            <button id=save>Save</button>
            <div aria-live=polite><p role=status id=privateNotice hidden>Private confirmation text</p></div>
            <script>
              const note = document.querySelector('p');
              document.querySelector('button').onclick = () => {
                note.hidden = false;
                note.className = '';
                note.getBoundingClientRect();
                note.className = 'saved';
              };
            </script>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
            steps=[{"name": "save", "click": "#save"}, {"name": "repeat", "click": "#save"}],
        ))
        rows = [r for r in report["findings"] if r.get("audit") == "ephemeral-dwell-too-short"]
        self.assertEqual([(r["state"], r["status"]) for r in rows], [("save", "REVIEW"), ("repeat", "REVIEW")])
        self.assertNotIn("privateNotice", str(rows))
        self.assertNotIn("Private confirmation", str(rows))

    def test_live_temporary_layers_need_interception_and_recovery(self):
        page = self.write("layers.html", """<!doctype html><html lang=en><title>Layers</title>
            <style>
              body { margin:0 }
              #show { margin-left:600px }
              section { position:relative; height:60px }
              section button, section div { position:absolute; top:0; width:100px; height:50px; }
              section div { z-index:2; background:silver }
              .pinned { position:fixed; top:80px; left:130px }
              .stuck { position:sticky; margin-left:260px }
              .decor { position:fixed; inset:0; width:100vw; height:100vh; pointer-events:none }
              .away { left:800px; width:400px }
            </style>
            <button id=show>Show</button>
            <section style="position:absolute;top:80px;width:100%">
              <button>One</button><button style="left:130px">Two</button>
              <button style="left:260px">Three</button><button style="left:390px">Four</button>
              <div hidden></div><div hidden class=pinned></div><div hidden class=stuck></div>
              <div hidden class=decor></div><div hidden class=away></div>
            </section>
            <script>
              document.querySelector('#show').onclick = () => {
                for (const layer of document.querySelectorAll('div')) layer.hidden = false;
                setTimeout(() => {
                  for (const layer of document.querySelectorAll('div')) layer.hidden = true;
                }, 350);
              };
            </script>""")
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            str(page), pagecheck.limits(PROFILE["targets"]), browser=self.browser,
            steps=[{"name": "show", "click": "#show"}],
        ))
        rows = [r for r in report["findings"] if r.get("audit") == "transient-target-obscured"]
        self.assertCountEqual([(r["state"], r["layer"], r["status"]) for r in rows],
                              [("show", kind, "REVIEW") for kind in ("absolute", "fixed", "sticky")])

    def test_live_timed_dialog_not_escape_or_responsive_measurement(self):
        origin, _ = self.serve({"/": (200, "text/html", """<!doctype html><html lang=en><title>Checkout</title>
            <style>
              @media (max-width:600px) { p { display:none } aside { position:fixed; inset:0; z-index:1 } }
            </style>
            <button id=timed>Preview</button><button id=open>Details</button>
            <p role=alert>Keep a copy</p><p role=alert>Review order</p><aside></aside>
            <dialog><button>Next</button></dialog>
            <script>
              // The projection itself triggers this dismissal, not a timer.
              addEventListener('resize', () => { document.querySelector('p').hidden = true; });
              const dlg = document.querySelector('dialog');
              document.querySelector('#timed').onclick = () => {
                dlg.showModal();
                setTimeout(() => dlg.close(), 200);
              };
              document.querySelector('#open').onclick = () => dlg.showModal();
            </script>""")})
        report = self.loop.run_until_complete(livecheck._inspect_live_async(
            origin + "/", pagecheck.limits(PROFILE["targets"]), browser=self.browser, steps=[
                {"name": "preview", "click": "#timed"},
                {"name": "details", "click": "#open"},
                {"name": "dismiss", "press": "Escape"},
            ],
        ))
        rows = [r for r in report["findings"] if r.get("audit") == "transient-target-obscured"]
        self.assertEqual([(r["state"], r["layer"], r["status"]) for r in rows], [("preview", "dialog", "REVIEW")])
        self.assertFalse(any(r.get("audit") == "auto-dismissed-error" for r in report["findings"]))
        self.assertNotIn("state-modal-focus", report["live_rules"])

    def test_live_step_unannounced_mutation(self):
        page = self.write("live_announce.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Live Announce</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  button { min-height: 44px; padding: 8px 14px; background: #eee; border: 1px solid #222; }
  button:active { background: #ccc; }
</style>
</head>
<body>
  <form><button type="button" id="go">Submit</button><div id="msg"></div></form>
  <script>
    document.getElementById('go').onclick = () => {
      const p = document.createElement('p');
      p.className = 'field-error';
      p.textContent = 'Payment could not be verified';
      document.getElementById('msg').appendChild(p);
    };
  </script>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        rep = self.loop.run_until_complete(
            livecheck._inspect_live_async(str(page), bounds, steps=[{"name": "submit", "click": "#go", "wait_ms": 80}], browser=self.browser)
        )
        audits = {(f["rule"], f.get("audit")) for f in rep["findings"]}
        self.assertIn(("state-announcements", "unannounced-live-mutation"), audits)

    def test_live_invalid_steps_yaml_rejected(self):
        for idx, body in enumerate((
            "not a list", "- just a string", "- name: ok\n  bogus: 1\n  wait_ms: 10",
            "- name: '   '\n  wait_ms: 10", "- name: no-action", "- name: bad-fill\n  fill: '#x'",
            "- name: neg-wait\n  wait_ms: -1", "- name: huge-wait\n  wait_ms: 10001",
            "- name: nan-wait\n  wait_ms: .nan", "- name: bool-wait\n  wait_ms: true",
            "- name: invalid\n  click: '#go'\n  press: []", "- name: empty\n  fill: ''\n  value: test",
            "- name: ready\n  wait_for: '   '", "- name: ready\n  wait_for: 1",
            "- name: initial\n  wait_ms: 0", "- name: next\n  wait_ms: 0\n- name: next\n  wait_ms: 1",
            "- name: date\n  wait_ms: 0\n  value: 2024-01-01",
        )):
            p = self.write(f"bad-steps-{idx}.yaml", body)
            with self.assertRaises(ValueError, msg=f"case {idx} accepted: {body!r}"):
                livecheck.load_steps(str(p))

    def test_live_ai_slop_probes_and_clean_page(self):
        bad = self.write("ai_slop_live.html", """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Live AI Slop</title>
<link rel="stylesheet" href="missing-theme.css">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  button { min-height: 44px; padding: 8px 14px; background: #eee; border: 1px solid #222; }
  button:active { background: #ccc; }
</style>
</head>
<body>
  <main>
    <h1>Demo</h1>
    <img src="missing-hero.png" width="120" height="80" alt="Product hero">
    <button type="button" id="stale" aria-expanded="false">Details</button>
    <button type="button" id="stub-alert">Run report</button>
    <button type="button" id="noop">Preview report</button>
  </main>
  <script>
    document.getElementById('stub-alert').addEventListener('click', () => alert('Coming soon'));
    throw new Error('Boom during hydration');
  </script>
</body></html>""")
        bounds = pagecheck.limits(PROFILE["targets"])
        rep = self.loop.run_until_complete(
            livecheck._inspect_live_async(str(bad), bounds, browser=self.browser)
        )
        audits = {(f["rule"], f.get("audit")) for f in rep["findings"]}
        for expected in (
            ("shape-text-alternatives", "broken-image-live"),
            ("state-component-states", "stale-aria-state"),
            ("state-dead-controls", "stub-alert-control"),
            ("state-dead-controls", "dead-button-live"),
            ("state-operational-states", "runtime-page-error"),
            ("state-operational-states", "broken-local-resource"),
        ):
            self.assertIn(expected, audits, f"missing {expected} in {sorted(audits)}")

        good = self.write("ai_slop_live_clean.html", """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Live Clean</title>
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  button { min-height: 44px; padding: 8px 14px; background: #eee; border: 1px solid #222; }
  button:active { background: #ccc; }
</style>
</head>
<body>
  <main>
    <h1>Working Page</h1>
    <img src="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='80' height='60'><rect width='80' height='60' fill='%231d4ed8'/></svg>" width="80" height="60" alt="Blue rectangle">
    <button type="button" id="tog" aria-expanded="false" aria-controls="panel">Details</button>
    <div id="panel" hidden>Panel content.</div>
    <button type="button" id="act">Show count</button>
    <p id="out" role="status"></p>
  </main>
  <script>
    document.getElementById('tog').addEventListener('click', (e) => {
      const p = document.getElementById('panel');
      const next = p.hidden;
      p.hidden = !next;
      e.currentTarget.setAttribute('aria-expanded', String(next));
    });
    document.getElementById('act').addEventListener('click', () => {
      document.getElementById('out').textContent = '3 items ready';
    });
  </script>
</body></html>""")
        grep = self.loop.run_until_complete(
            livecheck._inspect_live_async(str(good), bounds, browser=self.browser)
        )
        gaudits = {f.get("audit") for f in grep["findings"]}
        for unexpected in (
            "broken-image-live",
            "stale-aria-state",
            "stub-alert-control",
            "dead-button-live",
            "runtime-page-error",
            "broken-local-resource",
        ):
            self.assertNotIn(unexpected, gaudits, f"unexpected {unexpected} in {sorted(a for a in gaudits if a)}")


if __name__ == "__main__":
    unittest.main()
