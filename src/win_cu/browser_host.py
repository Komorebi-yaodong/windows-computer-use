"""Chrome/Edge native messaging host for the current Windows login session."""
from __future__ import annotations

import json
from multiprocessing import AuthenticationError
from multiprocessing.connection import Listener
import msvcrt
import os
from pathlib import Path
import queue
import secrets
import struct
import sys
import threading
import winreg

from .desktop_host import default_data_dir, key_path, pipe_name, receive, send
from .desktop_native import InstanceLock, protect

HOST = "io.github.windows_computer_use.browser"
ORIGIN = "chrome-extension://idgfenpdplbfijeffflcoheecmoplnao/"
BROWSERS = {"chrome": r"Google\Chrome", "edge": r"Microsoft\Edge"}
DIRECTORY = default_data_dir() / "browser"
MAX_BYTES = 1024 * 1024


def register(browser: str, remove: bool) -> None:
    folder = Path(__file__).with_name("extension")
    exe = Path(sys.executable).with_name("WinCuMcp.exe" if getattr(sys, "frozen", False)
                                         else "win-cu-desktop.exe")
    manifest = DIRECTORY / f"{browser}.json"
    name = rf"Software\{BROWSERS[browser]}\NativeMessagingHosts\{HOST}"
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, name)
    except FileNotFoundError:
        if remove:
            return
    else:
        with key:
            path = Path(winreg.QueryValue(key, None))
        if path != manifest or (path.exists() and Path(json.loads(path.read_text("utf-8"))["path"]) != exe):
            raise RuntimeError(f"Another installation owns {name}. Unregister it first.")
    if remove:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, name)
        manifest.unlink(missing_ok=True)
        return
    if not exe.is_file() or not (folder / "manifest.json").is_file():
        raise FileNotFoundError("Install the package in a persistent environment first.")
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        "name": HOST, "description": "Windows Computer Use", "path": str(exe),
        "type": "stdio", "allowed_origins": [ORIGIN],
    }), encoding="utf-8")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, name) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest))
    print(f"Load unpacked extension: {folder}")


def _write(message: dict) -> None:
    data = json.dumps(message, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError("Browser request exceeds 1 MiB")
    sys.stdout.buffer.write(struct.pack("<I", len(data)) + data)
    sys.stdout.buffer.flush()


def _serve(listener, replies):
    # At most one operation in flight. Never replay a click on transport errors.
    while True:
        try:
            with listener.accept() as client:
                request = receive(client)
                _write(request)
                reply = replies.get(timeout=12)
                if reply["id"] != request["id"]:
                    raise ValueError("Unexpected browser reply")
                send(client, reply)
        except (EOFError, OSError, AuthenticationError):
            continue  # The caller cancelled or disconnected.
        except (ValueError, KeyError, queue.Empty):
            # Ask the extension to disconnect so it drops handles and clears ON.
            _write({"fatal": True})
            return


def run() -> int:
    for stream in (sys.stdin, sys.stdout):
        msvcrt.setmode(stream.fileno(), os.O_BINARY)
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    lock = InstanceLock(DIRECTORY)
    key = secrets.token_bytes(32)
    replies = queue.Queue()
    try:
        with Listener(pipe_name(DIRECTORY), family="AF_PIPE", authkey=key) as listener:
            key_path(DIRECTORY).write_bytes(protect(key))
            _write({"ready": True})
            threading.Thread(target=_serve, args=(listener, replies), daemon=True).start()
            while header := sys.stdin.buffer.read(4):
                size, = struct.unpack("<I", header)
                if size > MAX_BYTES:
                    raise ValueError("Browser response exceeds 1 MiB")
                replies.put(json.loads(sys.stdin.buffer.read(size)))
    finally:
        key_path(DIRECTORY).unlink(missing_ok=True)
        lock.close()
    return 0
