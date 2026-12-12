"""Cooperative execution limits; these are not a Python sandbox."""

from __future__ import annotations

from contextlib import contextmanager
import math
import sys
import threading
import time


class ExecutionInterrupted(BaseException):
    """Bypass ordinary ``except Exception`` blocks during cancellation."""


_state = threading.local()


def checkpoint() -> None:
    event = getattr(_state, "cancel_event", None)
    if event is not None and event.is_set():
        raise ExecutionInterrupted("[CANCELLED] Desktop execution cancelled by the client.")
    deadline = getattr(_state, "deadline", None)
    if deadline is not None and time.monotonic() >= deadline:
        raise ExecutionInterrupted("[TIMEOUT] Python execution exceeded timeout_s.")


@contextmanager
def cancellation_scope(event: threading.Event):
    previous = getattr(_state, "cancel_event", None)
    _state.cancel_event = event
    try:
        checkpoint()
        yield
    finally:
        _state.cancel_event = previous


@contextmanager
def python_execution_limit(timeout_s: float):
    """Check user Python lines and GUI checkpoints; native calls must return first."""
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 600:
        raise ValueError("timeout_s must be finite and greater than 0, at most 600 seconds.")
    old_deadline = getattr(_state, "deadline", None)
    old_trace = sys.gettrace()
    deadline = time.monotonic() + timeout_s
    _state.deadline = min(old_deadline, deadline) if old_deadline is not None else deadline

    def trace(frame, event, arg):
        if frame.f_code.co_filename == "<desktop_run_code>":
            checkpoint()
            return trace
        return None

    try:
        checkpoint()
        sys.settrace(trace)
        yield
        checkpoint()
    finally:
        sys.settrace(old_trace)
        _state.deadline = old_deadline
