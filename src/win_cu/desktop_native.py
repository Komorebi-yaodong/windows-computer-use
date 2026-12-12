"""Windows process lifetime, single-instance and per-user IPC credentials."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
import hashlib
import os
from pathlib import Path

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateMutexW.argtypes = [w.LPVOID, w.BOOL, w.LPCWSTR]
k32.CreateMutexW.restype = w.HANDLE
k32.CloseHandle.argtypes = [w.HANDLE]
k32.CloseHandle.restype = w.BOOL
k32.LocalFree.argtypes = [w.HLOCAL]
k32.LocalFree.restype = w.HLOCAL


def identity(directory: Path) -> str:
    session = w.DWORD()
    k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    return hashlib.sha256((str(directory.resolve()).lower() + f":{session.value}").encode()).hexdigest()[:24]


class InstanceLock:
    def __init__(self, directory: Path):
        self.handle = k32.CreateMutexW(None, False, "Local\\WinCU-" + identity(directory))
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            self.close()
            raise RuntimeError("Windows Computer Use is already running in this login session.")

    def close(self):
        if self.handle:
            k32.CloseHandle(self.handle)
            self.handle = None


class Blob(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(value: bytes, decrypt: bool = False) -> bytes:
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    source, target = Blob(len(value), buffer), Blob()
    if decrypt:
        fn = crypt.CryptUnprotectData
        second = None
    else:
        fn = crypt.CryptProtectData
        second = "Windows Computer Use IPC"
    fn.argtypes = [ctypes.POINTER(Blob), w.LPVOID if decrypt else w.LPCWSTR,
                   w.LPVOID, w.LPVOID, w.LPVOID, w.DWORD, ctypes.POINTER(Blob)]
    fn.restype = w.BOOL
    if not fn(ctypes.byref(source), second, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        k32.LocalFree(ctypes.cast(target.data, w.HLOCAL))


class BasicLimits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                ("flags", w.DWORD), ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t),
                ("active", w.DWORD), ("affinity", ctypes.c_size_t),
                ("priority", w.DWORD), ("scheduling", w.DWORD)]


class IOCounts(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in ("read_ops", "write_ops", "other_ops", "read", "write", "other")]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", BasicLimits), ("io", IOCounts),
                ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


class ProcessJob:
    """Kill owned worker processes and descendants if the controller exits."""
    def __init__(self, process):
        k32.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
        k32.CreateJobObjectW.restype = w.HANDLE
        k32.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
        k32.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        self.handle = k32.CreateJobObjectW(None, None)
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.handle or not k32.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())
        if not k32.AssignProcessToJobObject(self.handle, int(process._handle)):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self.handle:
            k32.CloseHandle(self.handle)
            self.handle = None
