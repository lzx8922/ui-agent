# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Coalesce UIA notifications into wakeups. Always verify on a fresh tree."""
from __future__ import annotations

import ctypes
import threading
import time
from contextlib import ExitStack

import comtypes

from .uia import UIA, _UIA


class _Structure(comtypes.COMObject):
    _com_interfaces_ = [_UIA.IUIAutomationStructureChangedEventHandler]

    def HandleStructureChangedEvent(self, this, sender, change, runtime_id):
        self.signal.set()
        return 0


class _Properties(comtypes.COMObject):
    _com_interfaces_ = [_UIA.IUIAutomationPropertyChangedEventHandler]

    def HandlePropertyChangedEvent(self, this, sender, prop, value):
        self.signal.set()
        return 0


class Changes:
    """Own UIA subscriptions on a separate MTA for one HWND, with timed fallback."""

    def __init__(self):
        self.dirty = threading.Event()
        self.stop = threading.Event()
        self.done = threading.Event()
        self.active = threading.Event()
        self.worker = None

    def bind(self, hwnd):
        if self.worker or not ctypes.windll.user32.IsWindow(ctypes.c_void_p(hwnd)):
            return
        self.worker = threading.Thread(target=self._run, args=(hwnd,), daemon=True)
        self.worker.start()

    def _run(self, hwnd):
        try:
            comtypes.CoInitializeEx(0)
            try:
                self._subscribe(hwnd)
            finally:
                comtypes.CoUninitialize()
        except Exception:
            # Some providers do not implement events. Keep the polling path usable.
            pass
        finally:
            self.active.clear()
            self.done.set()

    def _subscribe(self, hwnd):
        uia = UIA(timeout_ms=1000)
        api, root = uia.api, uia.element_from_hwnd(hwnd)
        structure, properties = _Structure(), _Properties()
        structure.signal = properties.signal = self.dirty
        scope = _UIA.TreeScope_Subtree
        ids = (ctypes.c_long * 6)(_UIA.UIA_NamePropertyId, _UIA.UIA_IsEnabledPropertyId,
                                  _UIA.UIA_IsOffscreenPropertyId, _UIA.UIA_AutomationIdPropertyId,
                                  _UIA.UIA_ValueValuePropertyId, _UIA.UIA_ToggleToggleStatePropertyId)
        with ExitStack() as cleanup:
            api.AddStructureChangedEventHandler(root, scope, None, structure)
            cleanup.callback(api.RemoveStructureChangedEventHandler, root, structure)
            api.AddPropertyChangedEventHandlerNativeArray(root, scope, None, properties, ids, len(ids))
            cleanup.callback(api.RemovePropertyChangedEventHandler, root, properties)
            self.active.set()
            self.stop.wait()

    def sleep(self, interval, *, fallback=None):
        if not self.active.is_set():
            time.sleep(min(interval, fallback) if fallback is not None else interval)
            return
        if self.dirty.wait(interval):
            self.dirty.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop.set()
        if self.worker:
            self.worker.join(timeout=0.3)
