"""Install/run/uninstall with isolated client files; requires no existing install."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import winreg

from smoke_test import run as smoke_run
from test_dsh import StdioPeer
from win_cu.desktop_config import client_paths, SERVER
from win_cu.desktop_host import control


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def run(installer: Path):
    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{A4989BCB-7216-4A88-80AC-923ABFD5A573}_is1"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY):
            raise RuntimeError("Refusing to replace an existing installation; use a clean test account.")
    except FileNotFoundError:
        pass
    real_paths = client_paths()
    before = {c: digest(p) for c, p in real_paths.items()}
    with tempfile.TemporaryDirectory(prefix="WinCU 安装卸载 ") as tmp:
        root = Path(tmp)
        profile, app, local = root / "profile", root / "app", root / "local"
        data = local / "WindowsComputerUse"
        env = {**os.environ, "USERPROFILE": str(profile), "LOCALAPPDATA": str(local), "DSH_HOME": str(profile / ".dsh")}
        paths = {"antigravity": profile / ".gemini/config/mcp_config.json",
                 "workbuddy": profile / ".workbuddy-ai/mcp.json", "dsh": profile / ".dsh/cordis.patch.yml"}
        original = {"mcpServers": {"unrelated": {"command": "keep-this"}}, "extra": "保留"}
        dsh = "# user comment\n- insert:\n  - id: existing\n    name: unrelated-package\n"
        for client, path in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(dsh if client == "dsh" else json.dumps(original, ensure_ascii=False), encoding="utf-8")
        process = peer = None
        try:
            result = subprocess.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS",
                "/LANG=chinesesimp", "/COMPONENTS=core,antigravity,workbuddy,dsh", "/TASKS=",
                "/DIR=" + str(app), "/LOG=" + str(root / "install.log")], env=env, timeout=120)
            assert result.returncode == 0, (root / "install.log").read_text(errors="replace")[-4000:]
            manifest = json.loads((data / "integrations.json").read_text(encoding="utf-8"))
            assert set(manifest["clients"]) == set(paths), manifest
            for client in ("antigravity", "workbuddy"):
                doc = json.loads(paths[client].read_text(encoding="utf-8"))
                assert doc["mcpServers"]["unrelated"] == original["mcpServers"]["unrelated"]
                assert doc["mcpServers"][SERVER]["command"] == str(app / "WinCuMcp.exe")
            smoke_run(app, tray=True)
            # Uninstall while an actual tray instance and MCP worker are running.
            process = subprocess.Popen([str(app / "WindowsComputerUse.exe")], env=env, creationflags=subprocess.CREATE_NO_WINDOW)
            for _ in range(100):
                try:
                    if control(data, "status")["running"]:
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise AssertionError("Installed tray did not start")
            peer = StdioPeer(str(root), manifest["clients"]["workbuddy"]["entry"])
            peer.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "installer-test", "version": "1"}})
            peer.send("notifications/initialized", notification=True)
            assert not peer.call("desktop_run_code", code="inspect('installed service')").get("isError")
        finally:
            uninstaller = app / "unins000.exe"
            if uninstaller.exists():
                removed = subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                                          "/LOG=" + str(root / "uninstall.log")], env=env, timeout=120)
                assert removed.returncode == 0, (root / "uninstall.log").read_text(errors="replace")[-4000:]
            if peer:
                peer.close()
            if process:
                process.wait(timeout=10)
            # Inno's temporary self-removal process can outlive its launcher.
            uninstall_log = root / "uninstall.log"
            if uninstall_log.exists():
                for _ in range(100):
                    try:
                        uninstall_log.rename(root / "uninstall-finished.log")
                        break
                    except PermissionError:
                        time.sleep(0.1)
                else:
                    raise AssertionError("Uninstaller cleanup did not release its log")
            assert {c: digest(p) for c, p in real_paths.items()} == before, "Real client configs changed"
        assert not (app / "WindowsComputerUse.exe").exists()
        for client in ("antigravity", "workbuddy"):
            assert json.loads(paths[client].read_text(encoding="utf-8")) == original
            assert list(paths[client].parent.glob("*.wincu-backup-*"))
        assert paths["dsh"].read_text(encoding="utf-8") == dsh
        assert json.loads((data / "integrations.json").read_text(encoding="utf-8"))["clients"] == {}
        print(json.dumps({"installer": "PASS", "clients": 3, "uninstall_restored_configs": True, "real_configs_unchanged": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("installer", type=Path)
    run(parser.parse_args().installer.resolve())
