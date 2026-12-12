"""Tray-owned, authenticated named-pipe broker for independent stdio MCP workers."""
from __future__ import annotations

import json
import logging
from multiprocessing.connection import Client, Listener
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import uuid

from .desktop_native import InstanceLock, ProcessJob, identity, protect
from .mcp_settings import validate_code_timeout

CLIENTS = ("antigravity", "workbuddy", "dsh")
MAX_MESSAGE = 32 * 1024 * 1024
log = logging.getLogger(__name__)


def default_data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "WindowsComputerUse"


def pipe_name(directory: Path) -> str:
    return r"\\.\pipe\WinCU-" + identity(directory)


def key_path(directory: Path) -> Path:
    return directory / ("ipc-" + identity(directory) + ".bin")


def send(connection, message):
    connection.send_bytes(json.dumps(message, ensure_ascii=False, allow_nan=False).encode("utf-8"))


def receive(connection):
    value = json.loads(connection.recv_bytes(MAX_MESSAGE))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def connect(directory: Path):
    key = protect(key_path(directory).read_bytes(), decrypt=True)
    return Client(pipe_name(directory), family="AF_PIPE", authkey=key)


def control(directory: Path, action: str) -> dict:
    with connect(directory) as connection:
        send(connection, {"kind": "control", "action": action})
        if not connection.poll(20):
            raise TimeoutError("Desktop service did not respond")
        return receive(connection)


def worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).with_name("WinCuMcp.exe")), "--worker"]
    return [sys.executable, "-m", "win_cu.desktop_app", "--worker"]


def tool_error(request_id, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "result": {"isError": True, "content": [{"type": "text", "text": message}]}}


class Session:
    def __init__(self, host, connection, options):
        self.host, self.connection = host, connection
        self.id = uuid.uuid4().hex
        self.client = options.get("client")
        self.image_mode = options.get("image_mode", "inline")
        timeout = validate_code_timeout(float(options.get("code_timeout_s", 20)))
        if self.client not in CLIENTS or self.image_mode not in ("inline", "text"):
            raise ValueError("Invalid client or image mode")
        self.closed = False
        self.close_lock, self.write_lock, self.send_lock = threading.Lock(), threading.Lock(), threading.Lock()
        self.pending = {}  # tool calls only; protected by host.lock
        self.held_path = host.directory / "runtime" / (self.id + ".json")
        self.held_path.parent.mkdir(parents=True, exist_ok=True)
        self.stderr = (host.directory / "logs" / (self.id + ".log")).open("w", encoding="utf-8")
        self.process = subprocess.Popen(worker_command(), cwd=host.directory,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr,
            text=True, encoding="utf-8", bufsize=1, creationflags=subprocess.CREATE_NO_WINDOW,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
                 "WIN_CU_IMAGE_MODE": self.image_mode, "WIN_CU_CODE_TIMEOUT_S": str(timeout),
                 "WIN_CU_HELD_INPUTS_FILE": str(self.held_path)})
        try:
            self.job = ProcessJob(self.process)
        except Exception:
            self.process.kill()
            self.process.wait()
            self.stderr.close()
            raise

    def emit(self, message):
        with self.send_lock:
            send(self.connection, message)

    def write(self, message):
        with self.write_lock:
            if not self.closed:
                self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                self.process.stdin.flush()

    def run(self):
        self.emit({"ready": True})
        threading.Thread(target=self.read_worker, daemon=True).start()
        try:
            while not self.closed:
                message = receive(self.connection)
                if message.get("kind") == "disconnect":
                    break
                method = message.get("method")
                if method == "tools/call":
                    with self.host.lock:
                        if not self.host.running or self.closed:
                            error = "[STOPPED] Start the service from the system tray."
                        elif self.host.owner not in (None, self.id):
                            owner = self.host.sessions.get(self.host.owner)
                            error = f"[DESKTOP_BUSY] Controlled by {owner.client if owner else 'another connection'}. Wait for desktop_reset or release control from the tray."
                        elif self.pending:
                            error = "[CALL_BUSY] Wait for the current tool call before submitting another."
                        else:
                            error = None
                            self.host.owner = self.id
                            self.pending[message.get("id")] = message.get("params", {}).get("name")
                    if error:
                        self.emit(tool_error(message.get("id"), error))
                        continue
                elif method == "notifications/cancelled":
                    with self.host.lock:
                        self.pending.pop(message.get("params", {}).get("requestId"), None)
                self.write(message)
        except (EOFError, OSError, ValueError):
            pass
        finally:
            self.close()

    def read_worker(self):
        try:
            for line in self.process.stdout:
                message = json.loads(line)
                with self.host.lock:
                    tool = self.pending.pop(message.get("id"), None)
                    result = message.get("result", {})
                    if tool == "desktop_reset" and "error" not in message and not result.get("isError") and not self.pending:
                        if self.host.owner == self.id:
                            self.host.owner = None
                result = message.get("result")
                if isinstance(result, dict) and "serverInfo" in result:
                    result["instructions"] = result.get("instructions", "") + (
                        " Managed desktop service: this MCP connection has its own Python state. "
                        "The first tool call acquires exclusive desktop control. Always call desktop_reset "
                        "when your workflow finishes to release control for other clients. DESKTOP_BUSY "
                        "means another connection owns the desktop; do not retry actions blindly. "
                        "Tray stop/exit disconnects this session and clears its Python state.")
                self.emit(message)
        except (OSError, EOFError, ValueError):
            pass
        finally:
            self.close()

    def close(self):
        # The owner is released only AFTER the old worker and descendants stop.
        if not self.close_lock.acquire(blocking=False):
            return
        try:
            if self.closed:
                return
            self.closed = True
            try:
                with self.write_lock:
                    self.process.stdin.close()  # Existing MCP EOF cancellation path.
                self.process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
                self.process.wait(timeout=3)
            finally:
                self.job.close()
            self.release_snapshot()
            self.connection.close()
            self.process.stdout.close()
            self.stderr.close()
            with self.host.lock:
                self.host.sessions.pop(self.id, None)
                if self.host.owner == self.id:
                    self.host.owner = None
        finally:
            self.close_lock.release()

    def release_snapshot(self):
        try:
            if self.held_path.exists():
                from .input_driver import release_input_snapshot
                snapshot = json.loads(self.held_path.read_text(encoding="utf-8"))
                release_input_snapshot(list(reversed(snapshot)))
                self.held_path.unlink(missing_ok=True)
        except Exception:
            log.exception("Held input recovery failed")


class DesktopHost:
    def __init__(self, directory: Path):
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / "logs").mkdir(exist_ok=True)
        self.instance = InstanceLock(self.directory)
        self.lock = threading.RLock()
        self.sessions = {}
        self.owner = None
        self.running = True
        self.exiting = threading.Event()
        self.key = secrets.token_bytes(32)
        try:
            self.listener = Listener(pipe_name(self.directory), family="AF_PIPE", authkey=self.key)
            key_path(self.directory).write_bytes(protect(self.key))
        except Exception:
            self.instance.close()
            raise

    def start(self):
        threading.Thread(target=self.accept_loop, daemon=True).start()

    def status(self):
        with self.lock:
            owner = self.sessions.get(self.owner)
            return {"running": self.running, "owner": owner.client if owner else None,
                    "connections": [{"id": s.id, "client": s.client} for s in self.sessions.values()]}

    def accept_loop(self):
        while not self.exiting.is_set():
            try:
                connection = self.listener.accept()
                threading.Thread(target=self.handle, args=(connection,), daemon=True).start()
            except (OSError, EOFError):
                break
            except Exception:
                log.exception("IPC connection rejected")

    def handle(self, connection):
        session = None
        try:
            if not connection.poll(5):
                return
            hello = receive(connection)
            if hello.get("kind") == "control":
                action = hello.get("action")
                if action == "stop":
                    self.stop()
                elif action == "start":
                    with self.lock:
                        if not self.exiting.is_set():
                            self.running = True
                elif action == "release":
                    self.release_owner()
                elif action == "shutdown":
                    self.stop()
                    self.exiting.set()
                elif action != "status":
                    raise ValueError("Unknown control action")
                send(connection, self.status())
                return
            if hello.get("kind") != "bridge":
                raise ValueError("Unknown connection type")
            with self.lock:
                if not self.running or self.exiting.is_set():
                    send(connection, {"error": "Service stopped. Start it from the system tray."})
                    return
                session = Session(self, connection, hello)
                self.sessions[session.id] = session
            session.run()
        except Exception:
            log.exception("Connection ended")
        finally:
            if session:
                session.close()
            else:
                connection.close()

    def stop(self):
        with self.lock:
            self.running = False
            sessions = list(self.sessions.values())
        for session in sessions:
            session.close()
        # Other cleanup threads may already own close(); wait for their cleanup.
        for session in sessions:
            with session.close_lock:
                pass

    def release_owner(self):
        with self.lock:
            session = self.sessions.get(self.owner)
        if session:
            session.close()

    def close(self):
        self.stop()
        self.exiting.set()
        self.listener.close()
        self.instance.close()


def run_bridge(directory: Path, client: str, image_mode: str, code_timeout_s: float) -> int:
    try:
        connection = connect(directory)
        send(connection, {"kind": "bridge", "client": client, "image_mode": image_mode,
                          "code_timeout_s": code_timeout_s})
        if not connection.poll(15):
            raise TimeoutError("Service startup response timed out")
        ready = receive(connection)
        if not ready.get("ready"):
            raise RuntimeError(ready.get("error", "Service unavailable"))
    except Exception as exc:
        print(f"Windows Computer Use unavailable. Open the tray application first. {exc}", file=sys.stderr)
        return 1

    def input_loop():
        try:
            for line in sys.stdin:
                if line.strip():
                    send(connection, json.loads(line))
            send(connection, {"kind": "disconnect"})
        except (OSError, EOFError, ValueError):
            connection.close()

    threading.Thread(target=input_loop, daemon=True).start()
    try:
        while True:
            message = receive(connection)
            print(json.dumps(message, ensure_ascii=False), flush=True)
    except (EOFError, OSError):
        return 0
    finally:
        connection.close()
