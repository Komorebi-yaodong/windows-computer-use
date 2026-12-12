"""Managed desktop lifecycle, ownership, and reversible installer integrations."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from test_dsh import StdioPeer
from win_cu.desktop_config import apply_selections, bridge_entry, remove_integrations, SERVER
from win_cu.desktop_host import DesktopHost, control
from win_cu.desktop_native import InstanceLock, protect


class TestDesktopConfig(unittest.TestCase):
    def test_multiselect_merge_upgrade_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = {c: root / (c + (".yml" if c == "dsh" else ".json")) for c in ("antigravity", "workbuddy", "dsh")}
            original = {"mcpServers": {"other": {"command": "keep"}, SERVER: {"command": "old-python"}}, "extra": True}
            for client in ("antigravity", "workbuddy"):
                paths[client].write_text(json.dumps(original), encoding="utf-8")
            dsh = "# user comment\n- insert:\n  - id: user-entry\n    name: user-package\n"
            paths["dsh"].write_text(dsh, encoding="utf-8")
            data = root / "data"
            apply_selections(data, list(paths), paths)
            first = {c: p.read_bytes() for c, p in paths.items()}
            apply_selections(data, list(paths), paths)
            self.assertEqual(first, {c: p.read_bytes() for c, p in paths.items()})
            self.assertEqual(json.loads(paths["workbuddy"].read_text())["mcpServers"]["other"], {"command": "keep"})
            apply_selections(data, list(paths), paths, image_mode="text")
            self.assertIn("text", paths["workbuddy"].read_text())
            # Reinstallation without explicit UI overrides preserves custom
            # target paths and model image settings.
            configured = {c: p.read_bytes() for c, p in paths.items()}
            apply_selections(data, list(paths))
            self.assertEqual(configured, {c: p.read_bytes() for c, p in paths.items()})
            remove_integrations(data)
            for client in ("antigravity", "workbuddy"):
                self.assertEqual(json.loads(paths[client].read_text()), original)
            self.assertEqual(paths["dsh"].read_text(), dsh)
            self.assertTrue(list(root.glob("*.wincu-backup-*")))

    def test_external_edits_and_invalid_documents_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "mcp.json"
            data = root / "data"
            apply_selections(data, ["workbuddy"], {"workbuddy": target})
            target.write_text('{"mcpServers":{"windows-computer-use":{"command":"edited"}}}', encoding="utf-8")
            original = target.read_bytes()
            with self.assertRaises(ValueError):
                remove_integrations(data)
            self.assertEqual(target.read_bytes(), original)
            broken = root / "bad.json"
            broken.write_text('{"mcpServers": [], "mcpServers": {}}', encoding="utf-8")
            with self.assertRaises(ValueError):
                apply_selections(root / "second", ["antigravity", "workbuddy"], {"antigravity": root / "new.json", "workbuddy": broken})
            self.assertFalse((root / "new.json").exists())

    def test_dsh_collision_is_reported_without_replacing_user_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "patch.yml"
            body = '- insert:\n  - id: existing\n    config:\n      serverName: windows_cu\n'
            path.write_text(body, encoding="utf-8")
            with self.assertRaises(ValueError):
                apply_selections(root / "data", ["dsh"], {"dsh": path})
            self.assertEqual(path.read_text(), body)

    def test_partial_write_failure_rolls_back_other_targets(self):
        from win_cu import desktop_config
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = {"antigravity": root / "a.json", "workbuddy": root / "w.json"}
            paths["antigravity"].write_bytes(b'{"mcpServers":{},"keep":1}')
            before = paths["antigravity"].read_bytes()
            real_write = desktop_config.atomic_write
            def fail_second(path, data):
                if Path(path).resolve() == paths["workbuddy"].resolve():
                    raise OSError("test write failure")
                real_write(path, data)
            with patch.object(desktop_config, "atomic_write", side_effect=fail_second), self.assertRaises(OSError):
                apply_selections(root / "data", list(paths), paths)
            self.assertEqual(paths["antigravity"].read_bytes(), before)
            self.assertFalse(paths["workbuddy"].exists())


class TestDesktopService(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="win-cu 桌面 ")
        self.directory = Path(self.temp.name)
        self.host = DesktopHost(self.directory)
        self.host.start()
        self.peers = []

    def tearDown(self):
        for peer in self.peers:
            peer.close()
        self.host.close()
        self.temp.cleanup()

    def peer(self, client, mode="inline"):
        entry = bridge_entry(client, self.directory, mode)
        peer = StdioPeer(str(self.directory), entry)
        self.peers.append(peer)
        hello = peer.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": client, "version": "1"}})
        self.assertIn("Managed desktop service", hello["instructions"])
        peer.send("notifications/initialized", notification=True)
        self.assertEqual(len(peer.request("tools/list")["tools"]), 16)
        return peer

    def test_dpapi_and_single_instance(self):
        self.assertEqual(protect(protect(b"private-ipc-key"), decrypt=True), b"private-ipc-key")
        with self.assertRaises(RuntimeError):
            InstanceLock(self.directory)
        self.assertTrue(control(self.directory, "status")["running"])

    def test_three_clients_lease_reset_and_image_modes(self):
        peers = [self.peer("antigravity"), self.peer("workbuddy", "text"), self.peer("dsh")]
        first = peers[0].call("desktop_run_code", code="private_value = 42\ninspect('owner')")
        self.assertFalse(first.get("isError", False))
        for peer in peers[1:]:
            busy = peer.call("desktop_run_code", code="raise AssertionError('must not execute')")
            self.assertTrue(busy["isError"])
            self.assertIn("DESKTOP_BUSY", busy["content"][0]["text"])
        self.assertEqual(control(self.directory, "status")["owner"], "antigravity")
        peers[0].call("desktop_reset")
        isolated = peers[1].call("desktop_run_code", code="inspect('private_value' not in globals())\nfrom PIL import Image\ninspect(Image.new('RGB', (8,8), 'red'))")
        self.assertIn("True", isolated["content"][0]["text"])
        self.assertFalse(any(b["type"] == "image" for b in isolated["content"]))
        peers[1].call("desktop_reset")
        result = peers[2].call("desktop_run_code", code="from PIL import Image\ninspect(Image.new('RGB', (8,8), 'red'))")
        self.assertTrue(any(b["type"] == "image" for b in result["content"]))
        self.assertEqual(len({s.process.pid for s in self.host.sessions.values()}), 3)

    def test_stop_cancels_native_work_and_reconnect_does_not_restart(self):
        peer = self.peer("workbuddy")
        marker = self.directory / "active.txt"
        peer.send("tools/call", {"name": "desktop_run_code", "arguments": {"code": f"Path({str(marker)!r}).write_text('ready')\ntime.sleep(20)"}})
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(marker.exists())
        started = time.monotonic()
        self.assertFalse(control(self.directory, "stop")["running"])
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(self.host.sessions, {})
        entry = bridge_entry("dsh", self.directory)
        retry = subprocess.run([entry["command"], *entry["args"]], input="", text=True, capture_output=True, timeout=5)
        self.assertNotEqual(retry.returncode, 0)
        self.assertIn("tray", retry.stderr)
        self.assertFalse(self.host.running)
        control(self.directory, "start")
        new = self.peer("dsh")
        self.assertFalse(new.call("desktop_run_code", code="inspect('restarted')").get("isError", False))

    def test_release_control_disconnects_owner_and_clears_its_state(self):
        first, second = self.peer("workbuddy"), self.peer("dsh")
        first.call("desktop_run_code", code="old_value = 42")
        self.assertIsNone(control(self.directory, "release")["owner"])
        result = second.call("desktop_run_code", code="inspect('old_value' not in globals())")
        self.assertIn("True", result["content"][0]["text"])

    def test_held_input_journal_and_recovery_do_not_require_real_input(self):
        from win_cu import input_driver
        seen = []
        with patch.object(input_driver, "held_inputs_observer", lambda values: seen.append(values)), patch.object(input_driver, "release_key") as release:
            input_driver._record_held("key", "ctrl", True)
            self.assertIn(("key", "ctrl"), seen[-1])
            input_driver.release_all_held_inputs()
            self.assertEqual(seen[-1], [])
            release.assert_called_once()


if __name__ == "__main__":
    unittest.main()
