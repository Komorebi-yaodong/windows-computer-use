"""Background tabs: deterministic runtime checks and opt-in real Chromium integration."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.platform == "win32", "Windows runtime")
class BrowserTests(unittest.TestCase):
    def test_runtime_persistence_and_reset(self):
        from win_cu.code_runtime import PersistentCodeRuntime
        engine = Mock()
        engine.demo.active = False
        runtime = PersistentCodeRuntime(engine)
        handle = {"tabId": 37, "token": "test"}
        with patch("win_cu.browser._request", side_effect=[handle, {"loading": True}, {}, {"text": "ok"}]) as request:
            self.assertTrue(runtime.run("p = cua.browser.open('https://example.org')").ok)
            result = runtime.run("p.click('搜索')\ninspect(p.get_text())")
            self.assertEqual(result.inspected_texts, ["ok"])
            request.assert_called_with("text", **handle, target="", limit=10000)
            runtime.reset()
            self.assertFalse(runtime.run("p.close()").ok)

    def test_disconnect_does_not_click_or_retry(self):
        from win_cu.browser import Page
        with patch("win_cu.browser.connect", side_effect=FileNotFoundError) as connect:
            with self.assertRaisesRegex(ConnectionError, "No browser connected"):
                Page({"tabId": 1, "token": "test"}).click("确认")
            connect.assert_called_once()

    def test_wait_checks_execution_budget(self):
        from win_cu.browser import Browser
        from win_cu.execution import ExecutionInterrupted, python_execution_limit
        with patch("win_cu.browser.connect") as connect:
            connect.return_value.poll.return_value = False
            with self.assertRaises(ExecutionInterrupted), python_execution_limit(0.02):
                Browser().open("https://example.org")


@unittest.skipUnless(os.environ.get("WIN_CU_BROWSER_TEST") == "1", "Requires Playwright Chromium")
class ChromiumIntegration(unittest.TestCase):
    def test_background_tab(self):
        import winreg
        from test_dsh import StdioPeer
        from win_cu import browser_host as host

        extension = Path(host.__file__).with_name("extension")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = {"LOCALAPPDATA": temp.name, "PYTHONUTF8": "1"}
        # Never replace a registered host or use a personal browser profile.
        with patch.object(host, "DIRECTORY", Path(temp.name)), patch.dict(host.BROWSERS, {"test": "Chromium"}):
            with self.assertRaises(FileNotFoundError):
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    rf"Software\Chromium\NativeMessagingHosts\{host.HOST}"):
                    pass
            host.register("test", False)
            try:
                peer = StdioPeer(temp.name, {"command": sys.executable, "args": ["-m", "win_cu.mcp_server"], "env": env})
                self.addCleanup(peer.close)
                peer.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "browser-test", "version": "1"}})
                peer.send("notifications/initialized", notification=True)
                self.run_browser(Path(temp.name) / "profile", extension, env, peer)
            finally:
                host.register("test", True)

    def run_browser(self, profile, extension, env, peer):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            port_file = profile / "DevToolsActivePort"
            proc = subprocess.Popen([
                pw.chromium.executable_path, "--headless", "--no-first-run",
                "--disable-background-networking", "--remote-debugging-port=0",
                f"--user-data-dir={profile}", f"--disable-extensions-except={extension}",
                f"--load-extension={extension}", "about:blank"
            ], env={**os.environ, **env}, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic() + 8
                while not port_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                port = port_file.read_text().splitlines()[0]
                # no_defaults preserves real visibility instead of emulating focus on every tab.
                browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", no_defaults=True)
                try:
                    self.exercise(browser.contexts[0], peer)
                finally:
                    browser.new_browser_cdp_session().send("Browser.close")
            finally:
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(5)

    def exercise(self, browser, peer):
        def run(code, error=False):
            result = peer.call("desktop_run_code", code=code)
            text = result["content"][0]["text"]
            self.assertEqual(bool(result.get("isError")), error, text)
            return text

        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread

        class Fixture(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                if self.path == "/front":
                    self.send_header("Set-Cookie", "session=test; HttpOnly; Path=/")
                self.end_headers()
                if self.path != "/front" and "session=test" not in self.headers.get("Cookie", ""):
                    self.wfile.write(b"login required")
                    return
                self.wfile.write("""
            <title>工作页</title><body style="height:3000px">
            <input id="q" placeholder="搜索"><button onclick="document.querySelector('output').innerText =
            document.querySelector('input').value + localStorage.getItem('shared')">查询</button>
            <output></output><div id="ce" contenteditable="true" aria-label="富文本"></div>
            <input id="up" type="file" multiple accept="image/*,.bin" style="display:none"
              onchange="document.getElementById('up-log').textContent = Array.from(this.files).map(f => f.name + ':' + f.size).join(',')">
            <div id="up-log"></div>
            <button>同名</button><button>同名</button>
            <form target="user"><button>跨页提交</button></form>
            <a target="_blank" href="/next">下一页</a></body>""".encode())

        server = HTTPServer(("127.0.0.1", 0), Fixture)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        front = browser.pages[0]
        front.goto(url + "/front")
        front.evaluate("localStorage.setItem('shared','已登录')")
        front.fill("#q", "用户输入")
        def get_worker():
            for w in browser.service_workers:
                if "idgfenpdplbfijeffflcoheecmoplnao" in w.url:
                    return w
            return None
        worker = get_worker()
        deadline = time.monotonic() + 8
        while (not worker or not worker.evaluate("typeof toggleConnection === 'function'")) and time.monotonic() < deadline:
            front.wait_for_timeout(100)
            worker = get_worker()
        self.assertIsNotNone(worker, f"service workers: {[w.url for w in browser.service_workers]}")
        worker.evaluate("toggleConnection()")
        deadline = time.monotonic() + 5
        while not worker.evaluate("chrome.action.getBadgeText({})") and time.monotonic() < deadline:
            front.wait_for_timeout(50)
        self.assertEqual(worker.evaluate("chrome.action.getBadgeText({})"), "ON",
                         worker.evaluate("chrome.action.getTitle({})"))
        def open_tab(name):
            with browser.expect_page(timeout=5000) as created:
                run(f"{name}=cua.browser.open('{url}/{name}')")
            return created.value

        ai = open_tab("p")
        self.assertIn("工作页", run("inspect(p.snapshot())"))
        self.assertIn("Ambiguous", run("p.click('同名')", error=True))
        self.assertIn("another tab", run("p.click('跨页提交')", error=True))
        self.assertIn("HTTP(S)", run("p.goto('file:///example')", error=True))
        self.assertIn("中文已登录", run("p.fill('搜索','中文')\np.click('查询')\np.wait_text('已登录')\n"
                                   "inspect(p.get_text('css=output'))\nassert p.scroll(500)>0"))
        self.assertIn("富文本内容", run("p.fill('富文本','富文本内容')\ninspect(p.get_text('css=#ce'))"))
        # Verify hidden input[type=file] upload with multiple files including >512KiB chunked payload
        with tempfile.TemporaryDirectory() as up_dir:
            f1 = Path(up_dir) / "tiny.png"
            f2 = Path(up_dir) / "big.bin"
            f1.write_bytes(b"\x89PNG\r\n\x1a\n" + b"a" * 32)
            f2.write_bytes(b"B" * (600 * 1024))
            up_out = run(f"names = p.upload('css=#up', [{str(f1)!r}, {str(f2)!r}])\ninspect(names, p.get_text('css=#up-log'))")
            self.assertIn("tiny.png:40", up_out)
            self.assertIn(f"big.bin:{600 * 1024}", up_out)
        run("p.click('下一页')")
        ai.wait_for_url("**/next", timeout=3000)
        self.assertIn("/next", run("inspect(p.snapshot())"))
        self.assertEqual(len(browser.pages), 2)
        self.assertTrue(front.evaluate("!document.hidden && document.activeElement.id==='q'"))
        self.assertEqual(front.input_value("#q"), "用户输入")
        # Watching the AI tab live shows the WinCU overlay without breaking control.
        ai.bring_to_front()
        ai.wait_for_selector("#__wincu_host", state="attached", timeout=3000)
        self.assertIn("/next", run("inspect(p.snapshot())"))
        # Explicit takeover via Esc removes the overlay and permanently revokes control.
        ai.keyboard.press("Escape")
        ai.wait_for_selector("#__wincu_host", state="detached", timeout=3000)
        front.bring_to_front()
        self.assertIn("taken over", run("p.fill('搜索', '不应写入')", error=True))
        self.assertIn("taken over", run("p.close()", error=True))
        q = open_tab("q")
        run(f"q.goto('{url}/after')")
        q.wait_for_url("**/after", timeout=3000)
        run("q.wait_text('查询')\nq.close()")
        # Dragging a tab out of the WinCU group also revokes control.
        r = open_tab("r")
        self.assertIn("工作页", run("inspect(r.snapshot())"))
        worker.evaluate("chrome.tabs.ungroup(Array.from(pages.keys())[0])")
        deadline = time.monotonic() + 3
        while worker.evaluate("pages.size") > 0 and time.monotonic() < deadline:
            front.wait_for_timeout(50)
        self.assertIn("taken over", run("r.get_text()", error=True))
        worker.evaluate("toggleConnection()")
        self.assertTrue(run("p.get_text()", error=True))
        self.assertEqual(len(browser.pages), 3)
