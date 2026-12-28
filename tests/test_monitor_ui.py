"""Optional browser coverage for the self-contained monitor and its event stream."""

import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from marr.watch import Server, page

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright and shutil.which("chromium"), "Requires Playwright and Chromium")
class MonitorBrowser(unittest.TestCase):
    def setUp(self):
        playwright = self.enterContext(sync_playwright())
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        self.addCleanup(browser.close)
        self.tab = browser.new_page(reduced_motion="reduce")
        self.tab.set_default_timeout(5000)
        self.errors = []
        self.tab.on("pageerror", lambda exc: self.errors.append(str(exc)))
        self.events = [
            dict(seq=1, ms=0, type="run", mode="research", trace="metadata",
                 started="2026-03-01T12:00:00Z"),
            dict(seq=2, ms=0, type="tree", changes=[
                dict(id="R", problem="Inspect <script>bad()</script>", status="investigating",
                     depth=0, kind="task")]),
        ]

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def message(self, kind, call):
        route = ("orchestrator", call)
        sender, receiver = route if kind == "request" else reversed(route)
        seq = len(self.events) + 1
        event = dict(seq=seq, ms=seq * 1000, number=seq - 2, type="message", depth=0, node="R",
                     kind=kind, call=call, agent_id="researcher-1", sender=sender,
                     receiver=receiver, body=None)
        self.events.append(event)
        return event

    def seek(self, index):
        self.tab.locator("#timeline").evaluate(
            "(el, index) => {el.value=index; el.dispatchEvent(new Event('input'))}", index)

    def test_live_messages_error_and_replay(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server = self.enterContext(Server(root))
        server.source.parent.mkdir()
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.message("request", "researcher-3")
        server.source.write_text("".join(json.dumps(e) + "\n" for e in self.events))
        tab = self.tab
        tab.goto(server.url, wait_until="domcontentloaded")
        tab.locator(".worker.busy").click()
        self.assertIn("No token measurements", tab.inner_text("#inspect"))
        self.assertEqual(tab.locator(".worker .robot").count(), 1)
        self.message("reply", "researcher-3").update(
            usage=dict(input_tokens=12, output_tokens=4, total_tokens=16))
        self.message("request", "researcher-5")
        self.message("call_error", "researcher-5")
        self.events.append(dict(seq=7, ms=7500, type="end", status="paused", solution=False))
        with server.source.open("a") as stream:
            stream.writelines(json.dumps(e) + "\n" for e in self.events[3:])
        tab.wait_for_selector("#connection:text('Recorded')")
        self.assertEqual(tab.locator(".worker.busy").count(), 0)
        self.assertIn("No usable reply", tab.inner_text("#inspect"))
        self.assertEqual(tab.inner_text("#tokens"), "16")
        self.assertEqual(tab.inner_text("#agents"), "1")
        self.assertEqual(tab.inner_text("#calls"), "2")
        tab.click("[data-filter=sent]")
        tab.locator(".entry summary").first.click()
        self.assertIn("Message body unavailable", tab.inner_text("#inspect"))
        self.seek(3)
        self.assertEqual(tab.locator(".worker.busy").count(), 1)
        self.assertEqual(tab.inner_text("#tokens"), "—")
        self.assertNotIn("No usable reply", tab.inner_text("#inspect"))
        self.seek(2)
        self.assertFalse(tab.is_visible("#inspector"))
        self.assertEqual(tab.locator(".worker").count(), 0)
        self.assertEqual(tab.inner_text("#agents"), "0")
        tab.click("#end")
        self.assertIn("<script>bad()</script>", tab.inner_text("#problem"))
        self.assertFalse(tab.is_visible("#solution"))

    def test_solved_archive_and_mobile_inspector(self):
        self.message("request", "researcher-1")
        self.message("reply", "researcher-1")
        self.events.extend([
            dict(seq=5, ms=5000, type="tree", changes=[dict(id="R", status="solved")]),
            dict(seq=6, ms=6000, type="end", status="solved", solution=True),
        ])
        tab = self.tab
        tab.set_viewport_size({"width": 390, "height": 844})
        html = page("\n".join(map(json.dumps, self.events)))
        tab.route("**/monitor.html", lambda route: route.fulfill(content_type="text/html", body=html))
        tab.route("**/solution.*", lambda route: route.fulfill(body=""))
        tab.goto("https://monitor.invalid/.marr/monitor.html")
        self.assertTrue(tab.is_visible("#pdfFrame"))
        self.assertEqual(tab.get_attribute("#pdfFrame", "src"), "../solution.pdf")
        tab.click("#eli5")
        self.assertEqual(tab.get_attribute("#webFrame", "src"), "../solution.html#eli5")
        tab.click("#progress")
        tab.click(".worker")
        self.assertIn("Researcher 1", tab.inner_text("#inspect"))
        tab.click("#close")
        self.assertTrue(tab.is_visible("#viewport"))
        self.assertTrue(tab.evaluate("document.body.scrollWidth <= innerWidth"))

    def test_refresh_retains_agent_and_filter_until_completion(self):
        tab = self.tab
        tab.clock.install()
        self.message("request", "researcher-1")

        def archive(route):
            html = page("\n".join(map(json.dumps, self.events)))
            route.fulfill(content_type="text/html", body=html)

        tab.route("**/monitor.html", archive)
        tab.goto("https://monitor.invalid/.marr/monitor.html")
        tab.click(".worker")
        tab.click("[data-filter=sent]")
        self.assertEqual(tab.locator(".entry").count(), 0)
        self.message("reply", "researcher-1")
        self.events.append(dict(seq=5, ms=5000, type="end", status="paused", solution=False))
        with tab.expect_navigation():
            tab.clock.fast_forward(4500)
        self.assertEqual(tab.inner_text("#connection"), "Recorded")
        self.assertEqual(tab.get_attribute("[data-filter=sent]", "aria-pressed"), "true")
        self.assertEqual(tab.locator(".entry").count(), 1)
