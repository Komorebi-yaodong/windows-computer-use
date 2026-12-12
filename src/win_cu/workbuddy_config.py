"""Generate WorkBuddy stdio MCP JSON for the installed Windows desktop server."""

from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
from typing import Any

from .mcp_settings import validate_code_timeout


def build_config(
    python: Path,
    cwd: Path,
    server_name: str = "windows-computer-use",
    *,
    image_mode: str = "inline",
    code_timeout_s: float = 20.0,
    connection_timeout_ms: int = 60000,
    existing: dict[str, Any] | None = None,
    replace_server: bool = False,
) -> dict[str, Any]:
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", server_name) or len(server_name) > 64:
        raise ValueError("server_name must be a kebab-case identifier of at most 64 characters.")
    if image_mode not in ("inline", "text"):
        raise ValueError("image_mode must be 'inline' or 'text'.")
    code_timeout_s = validate_code_timeout(code_timeout_s)
    if isinstance(connection_timeout_ms, bool) or not isinstance(connection_timeout_ms, int) or connection_timeout_ms <= 0:
        raise ValueError("connection_timeout_ms must be a positive integer.")
    python = python.expanduser().resolve(strict=True)
    cwd = cwd.expanduser().resolve(strict=True)
    if not python.is_file() or not cwd.is_dir():
        raise ValueError("python must be an executable file path and cwd must be a directory.")
    if existing is not None and not isinstance(existing, dict):
        raise ValueError("Existing configuration must be a JSON object.")
    config = deepcopy(existing) if existing is not None else {}
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("mcpServers must be a JSON object.")
    if server_name in servers and not replace_server:
        raise ValueError(f"Server '{server_name}' already exists; use --replace-server to replace that entry.")
    servers[server_name] = {
        "type": "stdio",
        "command": str(python),
        "args": ["-m", "win_cu.mcp_server"],
        "cwd": str(cwd),
        # WorkBuddy documents this as CONNECTION timeout, not tool-call timeout.
        "timeout": connection_timeout_ms,
        "env": {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "WIN_CU_IMAGE_MODE": image_mode,
            "WIN_CU_CODE_TIMEOUT_S": f"{code_timeout_s:g}",
        },
    }
    return config


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Existing JSON contains duplicate keys; resolve them before merging.")
        result[key] = value
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, default=Path(sys.executable), help="Python with this project installed")
    parser.add_argument("--cwd", type=Path, default=Path.cwd(), help="Server working directory (WorkBuddy 4.22.15+)")
    parser.add_argument("--server-name", default="windows-computer-use")
    parser.add_argument("--image-mode", choices=("inline", "text"), default="inline", help="Use text for models without image input")
    parser.add_argument("--code-timeout-s", type=float, default=20.0, help="Default cooperative Python budget, not a client timeout")
    parser.add_argument("--connection-timeout-ms", type=int, default=60000)
    parser.add_argument("--merge", type=Path, help="Read existing MCP JSON and preserve other entries; never modify this file")
    parser.add_argument("--replace-server", action="store_true", help="Replace a same-named server in the generated result")
    parser.add_argument("--output", type=Path, help="Write UTF-8 JSON here; default: stdout")
    parser.add_argument("--force", action="store_true", help="Replace an existing output file")
    args = parser.parse_args(argv)
    try:
        if args.merge and args.output:
            same_path = args.merge.resolve() == args.output.resolve()
            if args.output.exists() and args.merge.exists():
                same_path = same_path or args.output.samefile(args.merge)
            if same_path:
                raise ValueError("--output must differ from --merge; generate a separate file for review.")
        existing = None
        if args.merge:
            existing = json.loads(args.merge.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
            if not isinstance(existing, dict):
                raise ValueError("Existing configuration must be a JSON object.")
        config = build_config(
            args.python, args.cwd, args.server_name,
            image_mode=args.image_mode, code_timeout_s=args.code_timeout_s,
            connection_timeout_ms=args.connection_timeout_ms,
            existing=existing, replace_server=args.replace_server,
        )
        document = json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("w" if args.force else "x", encoding="utf-8", newline="\n") as stream:
                stream.write(document)
            print(f"WorkBuddy MCP config written to {args.output.resolve()}", file=sys.stderr)
        else:
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
            print(document, end="")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
