"""Harness compatibility without a model, credentials, or real desktop input."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from win_cu.dsh_config import build_patch, main as config_main
from win_cu.mcp_dispatch import DesktopDispatcher


class TestDshConfig(unittest.TestCase):
    def test_paths_are_quoted_and_timeout_covers_maximum_program(self):
        with tempfile.TemporaryDirectory(prefix="dsh 中文 ") as tmp:
            doc = build_patch(Path(sys.executable), Path(tmp), "windows_cu")
            # Parse the emitted quoted path using JSON's YAML-compatible escaping.
            for key, expected in (("command", Path(sys.executable).resolve()), ("cwd", Path(tmp).resolve())):
                line = next(s for s in doc.splitlines() if s.strip().startswith(key + ":"))
                self.assertEqual(json.loads(line.split(":", 1)[1].strip()), str(expected))
            self.assertIn("- insert:", doc)
            self.assertIn("toolCallTimeoutMs: 660000", doc)
            self.assertIn("PYTHONUTF8: '1'", doc)

    def test_invalid_server_name_and_missing_executable_are_rejected(self):
        with self.assertRaises(ValueError):
            build_patch(Path(sys.executable), Path.cwd(), "bad: name")
        with self.assertRaises(FileNotFoundError):
            build_patch(Path("missing-python-for-dsh.exe"), Path.cwd())

    def test_output_is_utf8_and_existing_file_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "dsh.patch.yml"
            with patch("sys.stderr", new=io.StringIO()):
                self.assertEqual(config_main(["--output", str(output)]), 0)
                original = output.read_bytes()
                with self.assertRaises(SystemExit):
                    config_main(["--output", str(output)])
                self.assertEqual(output.read_bytes(), original)
                self.assertEqual(config_main(["--output", str(output), "--force"]), 0)
            self.assertFalse(original.startswith(b"\xef\xbb\xbf"))


class TestDispatcher(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_native_work_keeps_exclusive_access_until_it_returns(self):
        started, release = threading.Event(), threading.Event()
        cleanup = Mock()
        dispatcher = DesktopDispatcher(cleanup)
        seen = []

        def blocked():
            seen.append("start")
            started.set()
            release.wait(3)
            seen.append("end")

        first = asyncio.create_task(dispatcher.wrap(blocked)())
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            second = asyncio.create_task(dispatcher.wrap(lambda: seen.append("next"))())
            await asyncio.sleep(0.05)
            self.assertEqual(seen, ["start"])
            release.set()
            await asyncio.wait_for(second, 2)
            self.assertEqual(seen, ["start", "end", "next"])
            cleanup.assert_called_once()
        finally:
            release.set()
            dispatcher.close()

    async def test_cancelled_queued_request_never_executes(self):
        started, release = threading.Event(), threading.Event()
        dispatcher = DesktopDispatcher(lambda: None)
        called = Mock()

        def blocked():
            started.set()
            release.wait(3)

        first = asyncio.create_task(dispatcher.wrap(blocked)())
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            queued = asyncio.create_task(dispatcher.wrap(called)())
            await asyncio.sleep(0.05)
            queued.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await queued
            release.set()
            await asyncio.wait_for(first, 2)
            await dispatcher.wrap(lambda: None)()
            called.assert_not_called()
        finally:
            release.set()
            dispatcher.close()


@unittest.skipUnless(sys.platform == "win32", "Windows runtime")
class TestRuntimeLimits(unittest.TestCase):
    def test_timeout_releases_inputs_and_restores_trace(self):
        from win_cu.code_runtime import PersistentCodeRuntime
        runtime = PersistentCodeRuntime(Mock())
        previous = sys.gettrace()
        with patch("win_cu.input_driver.release_all_held_inputs", return_value=["key:ctrl"]) as release:
            result = runtime.run("while True:\n    pass", timeout_s=0.05)
        self.assertFalse(result.ok)
        self.assertIn("[TIMEOUT]", result.error)
        self.assertEqual(result.released_on_error, ["key:ctrl"])
        release.assert_called_once()
        self.assertIs(sys.gettrace(), previous)
        self.assertTrue(runtime.run("inspect(42)").ok)

    def test_invalid_limits_and_system_exit_leave_runtime_usable(self):
        from win_cu.code_runtime import PersistentCodeRuntime
        runtime = PersistentCodeRuntime(Mock())
        for value in (0, -1, 601, float("nan"), float("inf")):
            result = runtime.run("raise AssertionError('must not run')", timeout_s=value)
            self.assertFalse(result.ok)
            self.assertIn("timeout_s must", result.error)
        result = runtime.run("print('before exit'); raise SystemExit(7)")
        self.assertFalse(result.ok)
        self.assertIn("before exit", result.stdout)
        self.assertIn("SystemExit", result.error)
        self.assertTrue(runtime.run("inspect('recovered')").ok)


class StdioPeer:
    """A real JSON-RPC peer, independent of MCP SDK client-version differences."""

    def __init__(self, cwd: str, server_config: dict | None = None):
        config = server_config or {
            "command": sys.executable, "args": ["-m", "win_cu.mcp_server"],
            "env": {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        }
        self.stderr = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        self.process = subprocess.Popen(
            [config["command"], *config.get("args", [])], cwd=config.get("cwd", cwd),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr,
            text=True, encoding="utf-8", bufsize=1,
            env={**os.environ, **config.get("env", {})},
        )
        self.messages = queue.Queue()
        self.next_id = 0
        self.ignored_ids = set()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            try:
                self.messages.put(json.loads(line))
            except ValueError:
                self.messages.put({"invalid_stdout": line})

    def send(self, method, params=None, notification=False):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notification:
            self.next_id += 1
            message["id"] = self.next_id
        self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.process.stdin.flush()
        return message.get("id")

    def receive(self, request_id, timeout=15):
        deadline = time.monotonic() + timeout
        while True:
            message = self.messages.get(timeout=max(0.01, deadline - time.monotonic()))
            if "invalid_stdout" in message:
                raise AssertionError(f"MCP stdout polluted: {message}")
            if message.get("id") in self.ignored_ids or "id" not in message:
                continue
            if message.get("id") != request_id:
                raise AssertionError(f"Unexpected response order: {message}")
            if "error" in message:
                raise AssertionError(message["error"])
            return message["result"]

    def request(self, method, params=None):
        return self.receive(self.send(method, params))

    def call(self, name, **arguments):
        return self.request("tools/call", {"name": name, "arguments": arguments})

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
            raise AssertionError("MCP server did not shut down after EOF")
        finally:
            self.reader.join(timeout=2)
            self.process.stdout.close()
            self.stderr.seek(0)
            self.log = self.stderr.read()
            self.stderr.close()
        if self.process.returncode:
            raise AssertionError(f"MCP exit={self.process.returncode}: {self.log[-4000:]}")


@unittest.skipUnless(sys.platform == "win32", "Windows stdio integration")
class TestStdioIntegration(unittest.TestCase):
    def test_eof_cancels_active_python_before_shutdown(self):
        with tempfile.TemporaryDirectory(prefix="dsh-eof-") as tmp:
            peer = StdioPeer(tmp)
            try:
                peer.request("initialize", {
                    "protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "dsh-shutdown-test", "version": "1"},
                })
                peer.send("notifications/initialized", notification=True)
                marker = Path(tmp) / "active.txt"
                peer.send("tools/call", {"name": "desktop_run_code", "arguments": {
                    "code": f"Path({str(marker)!r}).write_text('active')\nwhile True: pass",
                    "timeout_s": 30}})
                deadline = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(marker.exists())
            finally:
                peer.close()

    def test_handshake_persistence_images_errors_concurrency_cancel_and_reset(self):
        with tempfile.TemporaryDirectory(prefix="dsh-stdio-") as tmp:
            peer = StdioPeer(tmp)  # Installed package must work outside the checkout.
            try:
                hello = peer.request("initialize", {
                    "protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "dsh-compat-test", "version": "1"},
                })
                self.assertIn("synchronous Python", hello["instructions"])
                peer.send("notifications/initialized", notification=True)
                tools = peer.request("tools/list")["tools"]
                self.assertEqual(len(tools), 16)
                self.assertIn("desktop_run_code", {t["name"] for t in tools})
                api = peer.call("desktop_run_code", get_api_reference=True)
                self.assertFalse(api.get("isError", False))
                self.assertIn("timeout_s", api["content"][0]["text"])

                first = peer.call("desktop_run_code", code="answer = 41\nprint('中文输出')")
                self.assertIn("中文输出", first["content"][0]["text"])
                second = peer.call("desktop_run_code", code="inspect(answer + 1)")
                self.assertIn("42", second["content"][0]["text"])
                image = peer.call("desktop_run_code", code="from PIL import Image\ninspect('合成图', Image.new('RGB', (32, 24), 'red'))")
                self.assertEqual([b["type"] for b in image["content"]], ["text", "image"])
                self.assertEqual(image["content"][1]["mimeType"], "image/jpeg")
                decoded = Image.open(io.BytesIO(base64.b64decode(image["content"][1]["data"])))
                self.assertEqual(decoded.size, (32, 24))

                for name, arguments, expected in (
                    ("desktop_run_code", {"code": "print('partial output'); raise ValueError('intentional')"}, "partial output"),
                    ("desktop_demo", {"action": "invalid"}, "Unknown demo action"),
                    ("desktop_run_code", {"code": "raise SystemExit(7)"}, "SystemExit"),
                    ("desktop_run_code", {"code": "while True: pass", "timeout_s": 0.05}, "[TIMEOUT]"),
                ):
                    result = peer.call(name, **arguments)
                    self.assertTrue(result["isError"], result)
                    self.assertIn(expected, result["content"][0]["text"])

                # Shared REPL / stdout must not interleave between requests.
                a = peer.send("tools/call", {"name": "desktop_run_code", "arguments": {
                    "code": "order = ['start']; time.sleep(0.15); order.append('end')"}})
                b = peer.send("tools/call", {"name": "desktop_run_code", "arguments": {
                    "code": "order.append('next'); inspect(order)"}})
                self.assertFalse(peer.receive(a).get("isError", False))
                self.assertIn("['start', 'end', 'next']", peer.receive(b)["content"][0]["text"])

                marker = Path(tmp) / "started.txt"
                request_id = peer.send("tools/call", {"name": "desktop_run_code", "arguments": {
                    "code": f"Path({str(marker)!r}).write_text('started')\nwhile True:\n    pass",
                    "timeout_s": 10}})
                deadline = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(marker.exists(), "long-running script did not start")
                peer.ignored_ids.add(request_id)
                peer.send("notifications/cancelled", {"requestId": request_id, "reason": "test cancellation"}, notification=True)
                t0 = time.monotonic()
                recovered = peer.call("desktop_run_code", code="inspect('after cancellation')")
                self.assertLess(time.monotonic() - t0, 5, "cancellation did not interrupt Python")
                self.assertFalse(recovered.get("isError", False))
                peer.call("desktop_reset")
                result = peer.call("desktop_run_code", code="inspect('answer' not in globals())")
                self.assertIn("True", result["content"][0]["text"])
            finally:
                peer.close()


if __name__ == "__main__":
    unittest.main()
