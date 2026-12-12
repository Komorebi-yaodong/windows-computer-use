"""Process-local MCP presentation and execution defaults shared by clients."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from typing import Mapping


def validate_code_timeout(value: float) -> float:
    if not math.isfinite(value) or not 0 < value <= 600:
        raise ValueError("code timeout must be finite and greater than 0, at most 600 seconds.")
    return value


@dataclass(frozen=True)
class MCPSettings:
    image_mode: str = "inline"
    code_timeout_s: float = 120.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> MCPSettings:
        env = os.environ if env is None else env
        image_mode = env.get("WIN_CU_IMAGE_MODE", "inline")
        if image_mode not in ("inline", "text"):
            raise ValueError("WIN_CU_IMAGE_MODE must be 'inline' or 'text'.")
        try:
            timeout = validate_code_timeout(float(env.get("WIN_CU_CODE_TIMEOUT_S", "120")))
        except ValueError as exc:
            raise ValueError(f"Invalid WIN_CU_CODE_TIMEOUT_S: {exc}") from exc
        return cls(image_mode=image_mode, code_timeout_s=timeout)

    @property
    def instructions(self) -> str:
        mode = (
            "Image output is disabled (WIN_CU_IMAGE_MODE=text). Use UIA/OCR text and "
            "inspect textual values; never infer pixels from an omitted-image notice. "
            if self.image_mode == "text" else
            "Image output is enabled; the client and selected model must support images. "
        )
        return (
            f" {mode}desktop_run_code defaults to {self.code_timeout_s:g} seconds. "
            "Split long workflows into short calls, keeping Python state between calls. "
            "An explicit timeout_s overrides this default, subject to the client's own timeout."
        )
