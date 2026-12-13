"""Installed desktop application entry points (tray, stdio bridge, and worker)."""
from __future__ import annotations

import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys


def main(argv=None):
    args_in = sys.argv[1:] if argv is None else argv
    if args_in and args_in[0].startswith("chrome-extension://"):
        from . import browser_host
        if args_in[0] != browser_host.ORIGIN:
            return 1
        return browser_host.run()
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--bridge", action="store_true")
    modes.add_argument("--configure", action="store_true")
    modes.add_argument("--service-headless", action="store_true", help="Run the same managed service without a tray icon")
    modes.add_argument("--control", choices=("status", "start", "stop", "release", "shutdown"))
    modes.add_argument("--install-clients", help="Comma-separated client selections; export configs without starting service")
    modes.add_argument("--remove-integrations", action="store_true")
    modes.add_argument("--browser-install", choices=("chrome", "edge"))
    modes.add_argument("--browser-remove", choices=("chrome", "edge"))
    parser.add_argument("--client", choices=("antigravity", "workbuddy", "dsh"), default="workbuddy")
    parser.add_argument("--image-mode", choices=("inline", "text"), default="inline")
    parser.add_argument("--code-timeout-s", type=float, default=20)
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args(argv)
    # Frozen Python does not honor all PYTHON* environment settings. MCP always
    # uses UTF-8, including the bridge's incoming stdin on Chinese Windows.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if args.browser_install or args.browser_remove:
        from . import browser_host
        browser_host.register(args.browser_install or args.browser_remove, bool(args.browser_remove))
        return 0
    if args.worker:
        from . import input_driver
        journal = os.environ.get("WIN_CU_HELD_INPUTS_FILE")
        if journal:
            path = Path(journal)
            def record(snapshot):
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(snapshot), encoding="utf-8")
                temp.replace(path)
            input_driver.held_inputs_observer = record
            record([])
        from .mcp_server import main as run_mcp
        run_mcp()
        return 0
    from .desktop_host import DesktopHost, control, default_data_dir, run_bridge
    directory = (args.data_dir or default_data_dir()).resolve()
    if args.bridge:
        return run_bridge(directory, args.client, args.image_mode, args.code_timeout_s)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "logs").mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(
        directory / "logs" / "application.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")],
        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if args.control:
        try:
            result = control(directory, args.control)
            if sys.stdout:
                print(json.dumps(result, ensure_ascii=False))
            return 0
        except (OSError, RuntimeError, TimeoutError):
            return 1
    if args.install_clients is not None or args.remove_integrations:
        from .desktop_config import apply_selections, remove_integrations
        try:
            if args.remove_integrations:
                remove_integrations(directory)
            else:
                apply_selections(directory, [s for s in args.install_clients.split(",") if s])
            return 0
        except Exception as exc:
            logging.exception("Client integration failed; existing configuration preserved")
            if sys.stderr:
                print(str(exc), file=sys.stderr)
            return 1
    if args.configure:
        from .desktop_tray import configure_window
        configure_window(directory)
        return 0
    try:
        host = DesktopHost(directory)
    except RuntimeError as exc:
        if not args.service_headless:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(exc), "Windows Computer Use", 0x40)
        return 1
    host.start()
    try:
        if args.service_headless:
            host.exiting.wait()
        else:
            from .desktop_tray import run_tray
            run_tray(host)
    finally:
        host.close()
    return 0


if __name__ == "__main__":
    from multiprocessing import freeze_support
    freeze_support()
    raise SystemExit(main())
