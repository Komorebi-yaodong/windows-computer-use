"""Run synchronous desktop tools on one worker without blocking MCP cancellation."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from inspect import signature
import threading
from typing import Callable

from .execution import ExecutionInterrupted, cancellation_scope


class DesktopDispatcher:
    """Serialize one server's tools, including cancelled work still unwinding.

    The worker owns the COM/thread-local capture state. This is neither a
    cross-process desktop lock nor isolation between clients sharing this server.
    """

    def __init__(self, release_inputs: Callable[[], object], interruption_error=RuntimeError) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="win-cu")
        self._release_inputs = release_inputs
        self._interruption_error = interruption_error
        self._events: set[threading.Event] = set()
        self._lock = threading.Lock()

    def wrap(self, fn):
        @wraps(fn)
        async def dispatch(*args, **kwargs):
            cancel = threading.Event()

            def invoke():
                try:
                    with cancellation_scope(cancel):
                        return fn(*args, **kwargs)
                except ExecutionInterrupted as exc:
                    raise self._interruption_error(str(exc)) from exc
                finally:
                    if cancel.is_set():
                        self._release_inputs()

            with self._lock:
                future = self._executor.submit(invoke)
                self._events.add(cancel)

            def finished(_future):
                with self._lock:
                    self._events.discard(cancel)

            future.add_done_callback(finished)
            try:
                return await asyncio.wrap_future(future)
            except asyncio.CancelledError:
                cancel.set()
                future.cancel()  # queued requests must never start after cancellation
                raise

        # Older SDKs resolve string annotations in the wrapper's globals rather
        # than the original function's. Resolve them at registration.
        dispatch.__signature__ = signature(fn, eval_str=True)
        return dispatch

    def cancel_all(self) -> None:
        with self._lock:
            for event in self._events:
                event.set()

    def close(self) -> None:
        self.cancel_all()
        self._executor.shutdown(wait=True, cancel_futures=True)
