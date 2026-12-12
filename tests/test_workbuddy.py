"""WorkBuddy config and MCP response compatibility without model credentials."""

from __future__ import annotations

from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from win_cu.mcp_settings import MCPSettings
from win_cu.workbuddy_config import build_config, main as config_main
from test_dsh import StdioPeer


class TestWorkBuddyConfig(unittest.TestCase):
    def test_windows_unicode_paths_and_separate_timeout_fields(self):
        with tempfile.TemporaryDirectory(prefix="WorkBuddy 中文 ") as tmp:
            config = build_config(Path(sys.executable), Path(tmp))
            config = json.loads(json.dumps(config, ensure_ascii=False))
            server = config["mcpServers"]["windows-computer-use"]
            self.assertEqual(server["command"], str(Path(sys.executable).resolve()))
            self.assertEqual(server["cwd"], str(Path(tmp).resolve()))
            self.assertEqual(server["type"], "stdio")
            self.assertEqual(server["timeout"], 60000)
            self.assertEqual(server["env"]["WIN_CU_CODE_TIMEOUT_S"], "20")
            self.assertEqual(server["env"]["WIN_CU_IMAGE_MODE"], "inline")
            self.assertNotIn("toolCallTimeoutMs", server)

    def test_merge_preserves_other_servers_and_requires_explicit_replacement(self):
        existing = {"mcpServers": {"other": {"command": "tool", "env": {"EXAMPLE": "keep"}}}, "metadata": [1, 2]}
        original = deepcopy(existing)
        merged = build_config(Path(sys.executable), Path.cwd(), existing=existing)
        self.assertEqual(existing, original)
        self.assertEqual(merged["mcpServers"]["other"], original["mcpServers"]["other"])
        self.assertEqual(merged["metadata"], [1, 2])
        with self.assertRaises(ValueError):
            build_config(Path(sys.executable), Path.cwd(), existing=merged)
        replaced = build_config(Path(sys.executable), Path.cwd(), existing=merged, replace_server=True, image_mode="text")
        self.assertEqual(replaced["mcpServers"]["windows-computer-use"]["env"]["WIN_CU_IMAGE_MODE"], "text")
        self.assertEqual(merged["mcpServers"]["windows-computer-use"]["env"]["WIN_CU_IMAGE_MODE"], "inline")

    def test_invalid_configuration_is_rejected(self):
        cases = [
            {"server_name": "bad:name"}, {"server_name": ""}, {"server_name": "x" * 65},
            {"image_mode": "auto"}, {"code_timeout_s": 0}, {"code_timeout_s": 601},
            {"code_timeout_s": float("nan")}, {"code_timeout_s": float("inf")},
            {"connection_timeout_ms": 0}, {"connection_timeout_ms": 2.5},
            {"connection_timeout_ms": True}, {"existing": []}, {"existing": {"mcpServers": []}},
        ]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                build_config(Path(sys.executable), Path.cwd(), **kwargs)
        with self.assertRaises(FileNotFoundError):
            build_config(Path("missing-workbuddy-python.exe"), Path.cwd())
        with self.assertRaises(ValueError):
            build_config(Path.cwd(), Path.cwd())

    def test_cli_merges_bom_input_to_utf8_without_overwriting(self):
        with tempfile.TemporaryDirectory(prefix="配置 ") as tmp:
            source, output = Path(tmp) / "mcp.json", Path(tmp) / "workbuddy.local.mcp.json"
            original = '{"mcpServers":{"other":{"command":"示例"}},"extra":42}'
            source.write_text(original, encoding="utf-8-sig")
            source_bytes = source.read_bytes()
            args = ["--merge", str(source), "--output", str(output), "--cwd", tmp, "--image-mode", "text"]
            with patch("sys.stderr", new=io.StringIO()):
                self.assertEqual(config_main(args), 0)
                emitted = output.read_bytes()
                self.assertFalse(emitted.startswith(b"\xef\xbb\xbf"))
                self.assertIn("示例", emitted.decode("utf-8"))
                self.assertEqual(json.loads(emitted)["extra"], 42)
                with self.assertRaises(SystemExit):
                    config_main(args)
                self.assertEqual(output.read_bytes(), emitted)
                self.assertEqual(config_main(args + ["--force"]), 0)
                with self.assertRaises(SystemExit):
                    config_main(["--merge", str(source), "--output", str(source), "--force"])
            self.assertEqual(source.read_bytes(), source_bytes)

    def test_cli_rejects_malformed_or_duplicate_json_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "input.json", Path(tmp) / "output.json"
            for invalid in ('null', '[]', '{', '{"mcpServers":{},"mcpServers":{}}', '{"mcpServers":null}'):
                source.write_text(invalid, encoding="utf-8")
                with self.subTest(invalid=invalid), patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit):
                    config_main(["--merge", str(source), "--output", str(output)])
                self.assertFalse(output.exists())


class TestMCPSettings(unittest.TestCase):
    def test_legacy_defaults_and_workbuddy_overrides(self):
        self.assertEqual(MCPSettings.from_env({}), MCPSettings("inline", 120))
        settings = MCPSettings.from_env({"WIN_CU_IMAGE_MODE": "text", "WIN_CU_CODE_TIMEOUT_S": "20"})
        self.assertEqual(settings, MCPSettings("text", 20))
        self.assertIn("disabled", settings.instructions)
        self.assertIn("20 seconds", settings.instructions)

    def test_bad_environment_fails_explicitly(self):
        for env in ({"WIN_CU_IMAGE_MODE": "wrong"}, *({"WIN_CU_CODE_TIMEOUT_S": value} for value in ("bad", "nan", "inf", "0", "-1", "601"))):
            with self.subTest(env=env), self.assertRaises(ValueError):
                MCPSettings.from_env(env)


@unittest.skipUnless(sys.platform == "win32", "Windows MCP presentation")
class TestTextImageMode(unittest.TestCase):
    def test_observation_and_post_action_keep_text_without_encoding_images(self):
        from win_cu import mcp_server
        from win_cu.models import Observation, Rect
        observation = Observation(0, Rect(0, 0, 32, 24), 32, 24, "")
        engine = Mock()
        engine.observe.return_value = observation
        engine.format_observation_text.return_value = "UIA: 确定 (Button)"
        with patch.object(mcp_server, "_settings", MCPSettings("text", 20)), patch.object(mcp_server, "_engine", engine):
            for blocks in (mcp_server._obs_to_blocks(observation), mcp_server._post_action_blocks("clicked", settle_ms=0)):
                self.assertTrue(all(block.type == "text" for block in blocks))
                self.assertIn("UIA: 确定", blocks[0].text)
                self.assertIn("IMAGE_OMITTED", blocks[-1].text)
            engine.ensure_observation_bytes.assert_not_called()

    def test_explicit_no_image_preserves_existing_output(self):
        from win_cu import mcp_server
        engine = Mock()
        engine.format_observation_text.return_value = "text only"
        with patch.object(mcp_server, "_settings", MCPSettings("text", 20)), patch.object(mcp_server, "_engine", engine):
            blocks = mcp_server._obs_to_blocks(Mock(), include_image=False)
            self.assertEqual(len(blocks), 1)
            self.assertEqual(blocks[0].text, "text only")
            engine.ensure_observation_bytes.assert_not_called()


@unittest.skipUnless(sys.platform == "win32", "Windows stdio integration")
class TestWorkBuddyStdio(unittest.TestCase):
    def test_generated_config_launches_inline_and_text_sessions(self):
        with tempfile.TemporaryDirectory(prefix="workbuddy 中文 ") as tmp:
            for mode in ("inline", "text"):
                with self.subTest(mode=mode):
                    config = build_config(Path(sys.executable), Path(tmp), image_mode=mode)
                    peer = StdioPeer(tmp, config["mcpServers"]["windows-computer-use"])
                    try:
                        hello = peer.request("initialize", {
                            "protocolVersion": "2024-11-05", "capabilities": {},
                            "clientInfo": {"name": "workbuddy-compat-probe", "version": "1"},
                        })
                        self.assertIn("20 seconds", hello["instructions"])
                        peer.send("notifications/initialized", notification=True)
                        tools = peer.request("tools/list")["tools"]
                        self.assertEqual(len(tools), 16)
                        tool = next(tool for tool in tools if tool["name"] == "desktop_run_code")
                        self.assertEqual(tool["inputSchema"]["properties"]["timeout_s"]["default"], 20)
                        reference = peer.call("desktop_run_code", get_api_reference=True)
                        self.assertIn("MCP session settings:", reference["content"][0]["text"])
                        result = peer.call("desktop_run_code", code="from PIL import Image\nprobe = '中文状态'\ninspect(probe, Image.new('RGB', (16, 12), 'red'))")
                        self.assertFalse(result.get("isError", False))
                        self.assertIn("中文状态", result["content"][0]["text"])
                        self.assertEqual(any(block["type"] == "image" for block in result["content"]), mode == "inline")
                        if mode == "text":
                            self.assertIn("IMAGE_OMITTED", result["content"][-1]["text"])
                        error = peer.call("desktop_run_code", code="raise ValueError('预期错误')")
                        self.assertTrue(error["isError"])
                        recovered = peer.call("desktop_run_code", code="inspect(probe)")
                        self.assertIn("中文状态", recovered["content"][0]["text"])
                        peer.call("desktop_reset")
                        reset = peer.call("desktop_run_code", code="inspect('probe' not in globals())")
                        self.assertIn("True", reset["content"][0]["text"])
                    finally:
                        peer.close()

    def test_environment_default_budget_interrupts_and_explicit_override_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = build_config(Path(sys.executable), Path(tmp), code_timeout_s=0.05)
            peer = StdioPeer(tmp, config["mcpServers"]["windows-computer-use"])
            try:
                peer.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "workbuddy-budget-probe", "version": "1"}})
                peer.send("notifications/initialized", notification=True)
                timed_out = peer.call("desktop_run_code", code="while True: pass")
                self.assertTrue(timed_out["isError"])
                self.assertIn("TIMEOUT", timed_out["content"][0]["text"])
                overridden = peer.call("desktop_run_code", code="time.sleep(0.1); inspect('override works')", timeout_s=2)
                self.assertFalse(overridden.get("isError", False))
                self.assertIn("override works", overridden["content"][0]["text"])
            finally:
                peer.close()


if __name__ == "__main__":
    unittest.main()
