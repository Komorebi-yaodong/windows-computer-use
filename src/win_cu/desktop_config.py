"""Reversible client registration and portable exports for the desktop installer."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import uuid

from .desktop_host import CLIENTS

SERVER = "windows-computer-use"
BEGIN = "# BEGIN WindowsComputerUse managed MCP\n"
END = "# END WindowsComputerUse managed MCP\n"


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Configuration has duplicate JSON keys; resolve them before installing.")
        result[key] = value
    return result


def read_json(path: Path):
    result = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_pairs) if path.exists() else {}
    if not isinstance(result, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return result


def client_paths(home: Path | None = None) -> dict[str, Path]:
    home = home or Path.home()
    def first(paths):
        return next((p for p in paths if p.exists()), paths[0])
    return {
        "antigravity": first([home / ".gemini/config/mcp_config.json", home / ".gemini/antigravity-ide/mcp_config.json", home / ".gemini/antigravity/mcp_config.json"]),
        "workbuddy": first([home / ".workbuddy-ai/mcp.json", home / ".workbuddy/mcp.json"]),
        "dsh": Path(os.environ.get("DSH_HOME", str(home / ".dsh"))) / "cordis.patch.yml",
    }


def bridge_entry(client: str, directory: Path, image_mode: str = "inline") -> dict:
    if client not in CLIENTS or image_mode not in ("inline", "text"):
        raise ValueError("Invalid client or image mode")
    if getattr(sys, "frozen", False):
        command = str(Path(sys.executable).with_name("WinCuMcp.exe"))
        args = []
    else:
        command, args = sys.executable, ["-m", "win_cu.desktop_app"]
    args += ["--bridge", "--client", client, "--image-mode", image_mode,
             "--code-timeout-s", "120" if client == "dsh" else "20", "--data-dir", str(directory.resolve())]
    return {"command": command, "args": args, "env": {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}}


def dsh_patch(entry: dict) -> str:
    # A single YAML list item; preserve all pre-existing user text outside our markers.
    import yaml
    config = {"serverName": "windows_cu", "transport": "stdio", **entry,
              "startupTimeoutMs": 60000, "toolCallTimeoutMs": 660000,
              "toolLoading": "eager", "failOnStartupError": True}
    return yaml.safe_dump([{"insert": [{"id": "windows-cu-desktop", "name": "@deepseek-ai/dsh-mcp-client", "config": config}]}], allow_unicode=True, sort_keys=False)


def strip_block(text: str) -> str:
    if BEGIN not in text and END not in text:
        return text
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise ValueError("DSH managed block markers are ambiguous; resolve them before updating.")
    start, end = text.index(BEGIN), text.index(END)
    if end < start:
        raise ValueError("DSH managed block markers are out of order")
    return text[:start] + text[end + len(END):]


def apply_selections(directory: Path, clients: list[str], paths: dict | None = None, image_mode=None) -> dict:
    if set(clients) - set(CLIENTS):
        raise ValueError("Unknown client selection")
    directory.mkdir(parents=True, exist_ok=True)
    exports = directory / "configs"
    exports.mkdir(exist_ok=True)
    manifest_path = directory / "integrations.json"
    old = read_json(manifest_path)
    records = deepcopy(old.get("clients", {}))
    image_mode = image_mode or old.get("image_mode", "inline")
    destinations = client_paths()
    destinations.update({c: Path(record["path"]) for c, record in records.items()})
    destinations.update({c: Path(v) for c, v in (paths or {}).items()})
    selected_paths = [destinations[c].expanduser().resolve() for c in clients]
    if len(set(selected_paths)) != len(selected_paths):
        raise ValueError("Each client must have its own configuration file.")
    writes = {}
    for client in CLIENTS:
        entry = bridge_entry(client, directory, image_mode)
        text = dsh_patch(entry) if client == "dsh" else json.dumps({"mcpServers": {SERVER: entry}}, ensure_ascii=False, indent=2) + "\n"
        atomic_write(exports / (client + (".patch.yml" if client == "dsh" else ".mcp.json")), text.encode("utf-8"))
        previous = records.get(client)
        if client not in clients:
            if previous:
                path = Path(previous["path"])
                if path.exists():
                    if client == "dsh":
                        body = path.read_text(encoding="utf-8-sig")
                        if BEGIN + previous["entry"] + END not in body:
                            raise ValueError(f"{client} configuration changed externally; keep it selected or resolve the managed block manually.")
                        writes[path] = strip_block(body).encode("utf-8")
                    else:
                        doc = read_json(path)
                        if doc.get("mcpServers", {}).get(SERVER) != previous["entry"]:
                            raise ValueError(f"{client} entry changed externally; it has been preserved.")
                        if previous["original"] is None:
                            doc["mcpServers"].pop(SERVER, None)
                        else:
                            doc["mcpServers"][SERVER] = previous["original"]
                        writes[path] = json_bytes(doc)
                records.pop(client)
            continue
        path = destinations[client].expanduser().resolve()
        if previous and Path(previous["path"]) != path:
            raise ValueError(f"Remove {client} integration before changing its configuration path.")
        if client == "dsh":
            import yaml
            body = path.read_text(encoding="utf-8-sig") if path.exists() else ""
            if previous and BEGIN + previous["entry"] + END not in body:
                raise ValueError("DSH managed block was changed externally; export is available for manual integration.")
            base = strip_block(body)
            parsed = yaml.safe_load(base)
            if parsed is not None and not isinstance(parsed, list):
                raise ValueError("DSH patch must be a YAML sequence")
            def conflicts(value):
                if isinstance(value, dict):
                    return value.get("id") == "windows-cu-desktop" or value.get("serverName") == "windows_cu" or any(conflicts(v) for v in value.values())
                return isinstance(value, list) and any(conflicts(v) for v in value)
            if conflicts(parsed):
                raise ValueError("DSH already has windows_cu; remove the old entry or merge the exported patch manually.")
            # Empty YAML [] must not precede a new block sequence.
            if base.strip() in ("[]", "null", "~"):
                base = ""
            candidate = (base + ("\n" if base and not base.endswith("\n") else "")) + BEGIN + text + END
            if not isinstance(yaml.safe_load(candidate), list):
                raise ValueError("Merged DSH patch must remain a single YAML sequence")
            writes[path] = candidate.encode("utf-8")
            records[client] = {"path": str(path), "entry": text, "original": None}
        else:
            doc = read_json(path)
            servers = doc.setdefault("mcpServers", {})
            if not isinstance(servers, dict):
                raise ValueError(f"mcpServers must be an object: {path}")
            if previous and servers.get(SERVER) != previous["entry"]:
                raise ValueError(f"{client} entry changed externally; exported config is available for manual integration.")
            original = previous["original"] if previous else deepcopy(servers.get(SERVER))
            servers[SERVER] = entry
            writes[path] = json_bytes(doc)
            records[client] = {"path": str(path), "entry": entry, "original": original}
    writes[manifest_path] = json_bytes({"clients": records, "image_mode": image_mode})
    snapshots = {p: p.read_bytes() if p.exists() else None for p in writes}
    changed = []
    try:
        for path, data in writes.items():
            original = snapshots[path]
            if original == data:
                continue
            if original is not None and path != manifest_path:
                suffix = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
                path.with_name(path.name + ".wincu-backup-" + suffix).write_bytes(original)
            atomic_write(path, data)
            changed.append(path)
    except Exception:
        for path in reversed(changed):
            if snapshots[path] is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, snapshots[path])
        raise
    return records


def remove_integrations(directory: Path):
    return apply_selections(directory, [])
