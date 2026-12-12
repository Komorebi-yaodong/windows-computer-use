"""Exercise the built EXEs from an unrelated directory, without real desktop input."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
from test_dsh import StdioPeer
from win_cu.desktop_host import control


def run(app_dir: Path, tray: bool):
    with tempfile.TemporaryDirectory(prefix="WinCU 安装验证 ") as tmp:
        data = Path(tmp) / "state"
        launcher = app_dir / ("WindowsComputerUse.exe" if tray else "WinCuMcp.exe")
        args = [str(launcher), "--data-dir", str(data)]
        if not tray:
            args += ["--service-headless"]
        with (Path(tmp) / "stderr.log").open("w+", encoding="utf-8") as errors:
            process = subprocess.Popen(args, cwd=tmp, stdout=subprocess.DEVNULL, stderr=errors, creationflags=subprocess.CREATE_NO_WINDOW)
            peers = []
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        errors.seek(0)
                        raise AssertionError(f"Application exited {process.returncode}: {errors.read()}")
                    try:
                        if control(data, "status")["running"]:
                            break
                    except (OSError, RuntimeError):
                        time.sleep(0.1)
                else:
                    raise AssertionError("Application did not become ready")
                for client, mode in (("antigravity", "inline"), ("workbuddy", "text"), ("dsh", "inline")):
                    entry = {"command": str(app_dir / "WinCuMcp.exe"), "args": ["--bridge", "--client", client, "--image-mode", mode, "--data-dir", str(data)]}
                    peer = StdioPeer(tmp, entry)
                    peers.append(peer)
                    peer.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "frozen-" + client, "version": "1"}})
                    peer.send("notifications/initialized", notification=True)
                    assert len(peer.request("tools/list")["tools"]) == 16
                    result = peer.call("desktop_run_code", code="from PIL import Image\nprobe = '冻结程序中文'\ninspect(probe, Image.new('RGB', (24,16), 'red'))")
                    assert not result.get("isError"), result
                    assert any(b["type"] == "image" for b in result["content"]) == (mode == "inline")
                    assert "冻结程序中文" in result["content"][0]["text"]
                    peer.call("desktop_reset")
                # Read actual Windows UIA/OCR and screenshot through the frozen runtime.
                native = peers[0].call("desktop_run_code", code="from win_cu import uia_scanner, ocr_engine\nfrom win_cu.models import Rect\nfrom PIL import Image, ImageDraw, ImageFont\nassert uia_scanner._get_thread_uia()[0].GetRootElement()\nassert ocr_engine.is_available()\nocr_image = Image.new('RGB', (400,100), 'white')\nImageDraw.Draw(ocr_image).text((10,10), 'HELLO 12345', fill='black', font=ImageFont.load_default(size=36))\nocr_lines, _ = ocr_engine.recognize_image(ocr_image, Rect(0,0,400,100))\nassert '12345' in ' '.join(line.text for line in ocr_lines), ocr_lines\ninspect('native OCR passed')")
                assert not native.get("isError"), native
                observed = peers[0].call("desktop_observe", scope="screen", include_ocr="true", include_image=True)
                assert not observed.get("isError"), observed
                assert any(b["type"] == "image" for b in observed["content"]), observed
                busy = peers[1].call("desktop_windows")
                assert busy.get("isError") and "DESKTOP_BUSY" in busy["content"][0]["text"]
                peers[0].call("desktop_reset")
                control(data, "stop")
                assert not control(data, "status")["running"]
                attempt = subprocess.run([str(app_dir / "WinCuMcp.exe"), "--bridge", "--data-dir", str(data)], input="", text=True, capture_output=True, timeout=10)
                assert attempt.returncode != 0
                assert not control(data, "status")["running"]
                control(data, "start")
                assert control(data, "status")["running"]
                print(json.dumps({"mode": "tray" if tray else "headless", "result": "PASS", "clients": 3,
                                  "checks": ["16 tools", "unicode", "images", "UIA/OCR", "ownership", "stop", "no auto-restart", "restart", "shutdown"]}))
            except Exception:
                for log in (data / "logs").glob("*.log"):
                    print(log.name, log.read_text(encoding="utf-8")[-5000:], file=sys.stderr)
                raise
            finally:
                for peer in peers:
                    peer.close()
                try:
                    control(data, "shutdown")
                except (OSError, RuntimeError):
                    pass
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise AssertionError("Application did not exit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-dir", type=Path, default=root / "dist/WindowsComputerUse")
    parser.add_argument("--tray", action="store_true")
    options = parser.parse_args()
    run(options.app_dir.resolve(), options.tray)
