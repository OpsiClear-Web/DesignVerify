"""A first visit in WebKit, the engine in Safari and in every browser on an iPhone or iPad, on a line that has got stuck."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
from pathlib import Path
import threading
import unittest

import test_browser

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("index.html", "audit.html", "views/rules.html", "views/examples.html#ehr-color-contrast", "examples/ehr.html")


class FirstVisitTests(unittest.TestCase):
    def setUp(self):
        if not importlib.util.find_spec("playwright"):
            raise unittest.SkipTest("Install Playwright and WebKit for browser checks")
        try:
            self.wait, self.browser = test_browser.shared_webkit()
        except Exception as error:
            if "Executable doesn't exist" not in str(error):
                raise
            raise unittest.SkipTest("Run playwright install webkit for this check")
        stuck = threading.Event()

        class Stuck(SimpleHTTPRequestHandler):
            """Sends stylesheets and the first 64 KB of a page. Scripts, fonts and the end of the page never come."""

            def do_GET(self):
                path = Path(self.translate_path(self.path))
                body = path.read_bytes() if path.suffix in (".html", ".css") else b""
                if body:
                    self.send_response(200)
                    self.send_header("Content-Type", self.guess_type(path))
                    self.send_header("Content-Length", str(len(body) + (path.suffix == ".html")))
                    self.end_headers()
                    self.wfile.write(body[:64_000] if path.suffix == ".html" else body)
                if path.suffix != ".css":
                    stuck.wait()

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Stuck, directory=ROOT))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(stuck.set)
        self.address = f"http://127.0.0.1:{server.server_port}/"

    def test_words_show_although_scripts_and_fonts_never_come(self):
        for name in PAGES:
            with self.subTest(name):
                context = self.wait(self.browser.new_context())
                try:
                    page = self.wait(context.new_page())
                    self.wait(page.goto(self.address + name, wait_until="commit"))
                    # WebKit says when it first drew something. A screenshot would make it draw.
                    self.wait(page.wait_for_function("""() => performance.getEntriesByName('first-contentful-paint').length &&
                        getComputedStyle(document.querySelector('.site-header')).opacity === '1'""", timeout=15_000))
                finally:
                    self.wait(context.close())

    def font(self, request, response, fonts):
        """The font Home picks when its request and answer came at these times, in ms. The one-second limit ends only if
        it's already over, so a busy computer changes nothing."""
        context = self.wait(self.browser.new_context())
        try:
            self.wait(context.add_init_script(f"""{{
                const now = performance.now.bind(performance), later = setTimeout.bind(window);
                performance.now = () => {response} + now();
                performance.getEntriesByType = () => [{{requestStart: {request}, responseStart: {response}}}];
                window.setTimeout = (run, wait, ...rest) => wait > 0 ? 0 : later(run, wait, ...rest);
            }}"""))
            if fonts:
                async def _fulfill(route):
                    await route.fulfill(path=ROOT / "fonts" / route.request.url.rsplit("/", 1)[1], content_type="font/woff2")

                self.wait(context.route("**/*.woff2", _fulfill))
            page = self.wait(context.new_page())
            self.wait(page.goto(self.address + "index.html", wait_until="commit"))
            handle = self.wait(page.wait_for_function("document.documentElement?.dataset.font", timeout=15_000))
            return self.wait(handle.json_value())
        finally:
            self.wait(context.close())

    def test_a_slow_address_lookup_does_not_cost_the_font(self):
        self.assertEqual(self.font(2450, 2500, fonts=True), "roboto")

    def test_a_slow_line_gets_no_extra_wait_for_the_font(self):
        self.assertEqual(self.font(1000, 1200, fonts=False), "arial")


if __name__ == "__main__":
    unittest.main()
