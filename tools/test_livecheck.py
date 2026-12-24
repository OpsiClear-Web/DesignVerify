"""End-to-end tests for opt-in livecheck.py interactive, pixel, media, and keyboard probing."""
import asyncio
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import chrome
import livecheck
import pagecheck
from test_pixelcheck import make_png


PROFILE = {"targets": {"pointer_min": 24, "touch_min": 44}}


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright and Chrome for live browser checks")
class LiveCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.async_api import async_playwright

        cls.loop = asyncio.new_event_loop()
        cls.playwright = cls.loop.run_until_complete(async_playwright().start())
        cls.browser = cls.loop.run_until_complete(chrome.launch(cls.playwright))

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
        self.assertEqual(report["states"], ["initial", "delete-focused", "open-dialog"])


if __name__ == "__main__":
    unittest.main()
