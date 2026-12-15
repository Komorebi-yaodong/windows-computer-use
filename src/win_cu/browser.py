"""Synchronous background tabs for the persistent cua session."""
from __future__ import annotations

import base64
import json
import mimetypes
from pathlib import Path
import secrets
import time

from .browser_host import DIRECTORY, MAX_BYTES
from .desktop_host import connect, receive, send
from .execution import checkpoint

UPLOAD_CHUNK_BYTES = 512 * 1024  # ~683 KiB base64, safely below Chrome's 1 MiB host->ext limit
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MiB total cap per upload call


def _request(op, **params):
    checkpoint()
    request = {"id": secrets.token_hex(12), "op": op, **params}
    if len(json.dumps(request, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        raise ValueError("Browser request exceeds 1 MiB")
    try:
        channel = connect(DIRECTORY)
    except OSError as exc:
        raise ConnectionError(
            "No browser connected. Register the WinCU browser host and click the extension "
            "icon in Chrome or Edge. Do not switch to desktop input."
        ) from exc
    try:
        with channel:
            send(channel, request)
            deadline = time.monotonic() + 15
            while not channel.poll(0.1):
                checkpoint()
                if time.monotonic() >= deadline:
                    raise TimeoutError("Browser response timed out. Check state before retrying.")
            reply = receive(channel)
    except (EOFError, OSError) as exc:
        raise ConnectionError(
            "Browser connection closed while waiting for reply. Check state before retrying."
        ) from exc
    if reply["id"] != request["id"]:
        raise RuntimeError("Unexpected browser reply")
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply.get("result")


class Browser:
    def open(self, url: str) -> Page:
        """Create a new inactive HTTP(S) tab in the manually connected profile."""
        return Page(_request("open", url=url))


class Page:
    def __init__(self, handle):
        self._handle = handle

    def _call(self, op, *, timeout_s=10, **params):
        deadline = time.monotonic() + timeout_s
        while True:
            result = _request(op, **self._handle, **params)
            # Only poll explicit pre-action misses. Never re-issue an ambiguous write.
            if not result or not (result.get("loading") or result.get("missing")
                                  or result.get("found") is False):
                return result
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Browser {op}: page or target not ready in {timeout_s}s")
            time.sleep(0.15)

    def snapshot(self, limit: int = 3000, timeout_s: float = 15) -> dict:
        return self._call("snapshot", timeout_s=timeout_s, limit=max(0, min(limit, 50000)))

    def get_text(self, target: str = "", limit: int = 10000, timeout_s: float = 10) -> str:
        return self._call("text", timeout_s=timeout_s, target=target, limit=max(0, min(limit, 50000)))["text"]

    def wait_text(self, text: str, timeout_s: float = 10) -> None:
        self._call("wait_text", value=text, timeout_s=timeout_s)

    def click(self, target: str, timeout_s: float = 10) -> None:
        self._call("click", timeout_s=timeout_s, target=target)

    def fill(self, target: str, text: str, timeout_s: float = 10) -> None:
        self._call("fill", timeout_s=timeout_s, target=target, value=text)

    def scroll(self, delta_y: int, target: str = "") -> int:
        return self._call("scroll", target=target, value=delta_y)["y"]

    def goto(self, url: str) -> None:
        self._call("goto", url=url)

    def upload(self, target: str, paths: str | Path | list[str | Path], timeout_s: float = 10) -> list[str]:
        """Attach local file(s) to an <input type='file'> without opening an OS file dialog."""
        items = [paths] if isinstance(paths, (str, Path)) else list(paths)
        if not items:
            raise ValueError("At least one file path is required")
        resolved: list[tuple[Path, str, int]] = []
        total_size = 0
        for raw in items:
            file_path = Path(raw).expanduser().resolve()
            if not file_path.is_file():
                raise FileNotFoundError(f"Upload file not found: {file_path}")
            size = file_path.stat().st_size
            total_size += size
            if total_size > MAX_UPLOAD_BYTES:
                raise ValueError(f"Total upload size exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB")
            mime = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            resolved.append((file_path, mime, size))

        upload_id = secrets.token_hex(12)
        meta = [{"name": p.name, "type": mime, "size": size} for p, mime, size in resolved]
        _request("upload_begin", **self._handle, uploadId=upload_id, files=meta)
        try:
            for idx, (file_path, _mime, _size) in enumerate(resolved):
                with file_path.open("rb") as fh:
                    while chunk := fh.read(UPLOAD_CHUNK_BYTES):
                        _request(
                            "upload_chunk",
                            **self._handle,
                            uploadId=upload_id,
                            fileIndex=idx,
                            data=base64.b64encode(chunk).decode("ascii"),
                        )
            res = self._call("upload_commit", timeout_s=timeout_s, uploadId=upload_id, target=target)
            return res["files"]
        except BaseException:
            try:
                _request("upload_abort", **self._handle, uploadId=upload_id)
            except Exception:
                pass
            raise

    def close(self) -> None:
        self._call("close")
