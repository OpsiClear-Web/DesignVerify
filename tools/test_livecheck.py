"""End-to-end tests for opt-in livecheck.py interactive, pixel, media, and keyboard probing."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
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

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        url = f"http://127.0.0.1:{port}/index.html"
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
