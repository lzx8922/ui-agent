# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Cooperative stop across CLI and MCP processes. Only the operator resumes."""
import ctypes
from ctypes import wintypes as wt
from contextlib import contextmanager

from . import screen as S


class Paused(S.GuardBlocked):
    pass


def flag():
    return S.config_path().parent / "paused"


def paused():
    return flag().exists()


def pause(*, handoff=False):
    path = flag()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            if handoff:
                stream.write(b"handoff")
    except FileExistsError:
        if not path.is_file():
            raise


def needs_handoff():
    try:
        with flag().open("rb") as stream:
            return stream.read(8) == b"handoff"
    except OSError:
        return False


def resume():
    flag().unlink(missing_ok=True)


def check():
    if paused():
        raise Paused("UI-Agent 已暂停，检查当前状态后由用户运行 run.py resume。")


class DoubleEscape:
    """Sample only the Esc down bit, never consume keystrokes or install hooks."""
    def __init__(self):
        self.down = False
        self.first = None

    def feed(self, down, now):
        edge = down and not self.down
        self.down = down
        if edge:
            if self.first is not None and now - self.first <= 1:
                self.first = None
                return True
            self.first = now
        return False


@contextmanager
def exclusive(enabled=True):
    """Serialize mutating commands in this interactive Windows session."""
    if not enabled:
        yield
        return
    check()
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    api.CreateMutexW.restype = wt.HANDLE
    api.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    api.WaitForSingleObject.restype = wt.DWORD
    api.CloseHandle.argtypes = api.ReleaseMutex.argtypes = [wt.HANDLE]
    handle = api.CreateMutexW(None, False, r"Local\ui-agent-desktop-input-v1")
    if not handle:
        raise S.GuardBlocked("无法创建桌面操作锁")
    try:
        if api.WaitForSingleObject(handle, 0) not in (0, 0x80):
            raise S.GuardBlocked("其他 Agent 正在操作桌面，本次未执行")
        try:
            check()
            yield
        finally:
            api.ReleaseMutex(handle)
    finally:
        api.CloseHandle(handle)
