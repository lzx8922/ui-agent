# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Native glass overlay. GDI+ draws the avatar directly onto the surface."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import math
import sys
import winreg

gd = c.windll.gdiplus
ptr, ref = c.c_void_p, c.byref
_token = ptr()


class Startup(c.Structure):
    _fields_ = [("version", w.DWORD), ("callback", ptr), ("thread", w.BOOL), ("codec", w.BOOL)]


class Accent(c.Structure):
    _fields_ = [("mode", c.c_int), ("flags", c.c_int), ("color", w.DWORD), ("animation", c.c_int)]


class Attribute(c.Structure):
    _fields_ = [("attribute", c.c_int), ("data", ptr), ("length", c.c_size_t)]


def theme():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return (not winreg.QueryValueEx(key, "AppsUseLightTheme")[0],
                    bool(winreg.QueryValueEx(key, "EnableTransparency")[0]))
    except OSError:
        return True, False


def backdrop(hwnd, dark, transparent):
    """Best effort. A layered window can be denied blur even on supported builds."""
    handle = w.HWND(hwnd)
    if sys.getwindowsversion().build >= 22621:
        try:
            dwm = c.windll.dwmapi.DwmSetWindowAttribute
            dwm(handle, 20, ref(c.c_int(int(dark))), 4)
            if dwm(handle, 38, ref(c.c_int(3 if transparent else 1)), 4) == 0:
                return "acrylic" if transparent else "solid"
        except (OSError, AttributeError):
            pass
    try:
        # Older Windows 11 builds lack DWMWA_SYSTEMBACKDROP_TYPE.
        policy = Accent(4 if transparent else 0, 0, 0x99432610 if dark else 0x99FFF5E5, 0)
        data = Attribute(19, c.cast(ref(policy), ptr), c.sizeof(policy))
        if c.windll.user32.SetWindowCompositionAttribute(handle, ref(data)):
            return "accent" if transparent else "solid"
    except (OSError, AttributeError):
        pass
    return "tint" if transparent else "solid"


def checked(status):
    if status:
        raise OSError(f"GDI+ status {status}")


def _avatar(graphics, brush, x, y, size):
    path = ptr()
    checked(gd.GdipCreatePath(0, ref(path)))
    try:
        # Cubic contours of the original 40-unit signature, without the bitmap matte.
        checked(gd.GdipTranslateWorldTransform(graphics, c.c_float(x), c.c_float(y), 0))
        scale = c.c_float(size / 40)
        checked(gd.GdipScaleWorldTransform(graphics, scale, scale, 0))
        curves = [(7, 7.6, 6.9, 6.35, 9, 5.9, 11.4, 6.2),
                  (11.4, 6.2, 22.5, 7.1, 34.6, 20.9, 33.7, 31.2),
                  (33.7, 31.2, 33.5, 33.7, 31.7, 34, 31.2, 31.5),
                  (31.2, 31.5, 29.4, 20.1, 19.4, 9.5, 9.4, 8.6),
                  (9.4, 8.6, 8, 8.5, 7.1, 8.3, 7, 7.6)]
        for segment in curves:
            checked(gd.GdipAddPathBezier(path, *map(c.c_float, segment)))
        checked(gd.GdipFillPath(graphics, brush, path))
        for cx, cy in [(10.25, 18.65), (22.3, 30.55)]:
            checked(gd.GdipFillEllipse(graphics, brush, *map(c.c_float, (cx-2.2, cy-2.65, 4.4, 5.3))))
    finally:
        gd.GdipResetWorldTransform(graphics)
        gd.GdipDeletePath(path)


def _rim(g, width, height, scale, mode):
    """Two concentric hairlines following the actual window region."""
    radius = {"start": 31, "paused": 26}.get(mode, 23)*scale
    for inset, color in ((0.85, 0x8de9faff), (1.9, 0x37b8eaff)):
        pen, path = ptr(), ptr()
        checked(gd.GdipCreatePath(0, ref(path)))
        try:
            checked(gd.GdipCreatePen1(w.DWORD(color), c.c_float(max(1, scale*.85)), 2, ref(pen)))
            v = inset*scale
            d = 2*(radius-v)
            for x, y, angle in ((v, v, 180), (width-d-v, v, 270),
                                (width-d-v, height-d-v, 0), (v, height-d-v, 90)):
                checked(gd.GdipAddPathArc(path, *map(c.c_float, (x, y, d, d, angle, 90))))
            gd.GdipClosePathFigure(path)
            checked(gd.GdipDrawPath(g, pen, path))
        finally:
            if pen.value:
                gd.GdipDeletePen(pen)
            gd.GdipDeletePath(path)


def levels(mode, clock=None):
    if mode in ("paused", "busy", "handoff"):
        return (13, 13)
    if mode in ("blocked", "failed"):
        return (5, 20)
    if mode == "done":
        return (6, 6, 6)
    base = (9, 18, 27, 18, 9)
    if clock is None:
        return base
    return tuple(round(h * (.84 + .16 * math.sin(clock * 5 - i * 1.1)))
                 for i, h in enumerate(base))


def surface(hdc, width, height, scale, mode, dark, clock=None):
    if not _token.value:
        checked(gd.GdiplusStartup(ref(_token), ref(Startup(1)), None))
    g, gradient, ink = ptr(), ptr(), ptr()
    checked(gd.GdipCreateFromHDC(w.HDC(hdc), ref(g)))
    try:
        checked(gd.GdipSetSmoothingMode(g, 4))
        accent = 0xff86ffef
        # Cobalt, cyan and indigo stay consistent across Windows themes.
        colors = (w.DWORD*5)(0xff1753c9, 0xff00b6ff, 0xff207aff, 0xff1a54ea, 0xff1037cd)
        stops = (c.c_float*5)(0, .35, .56, .79, 1)
        a, b = w.POINT(0, 0), w.POINT(width, round(height*.65))
        checked(gd.GdipCreateLineBrushI(ref(a), ref(b), w.DWORD(colors[0]), w.DWORD(colors[4]), 3, ref(gradient)))
        checked(gd.GdipSetLinePresetBlend(gradient, colors, stops, 5))
        checked(gd.GdipFillRectangleI(g, gradient, 0, 0, width, height))
        # Soft cyan reflection above the name and deeper blue along the base.
        sheen = ptr()
        try:
            b = w.POINT(0, height)
            checked(gd.GdipCreateLineBrushI(ref(a), ref(b), w.DWORD(0x16d6faff),
                                             w.DWORD(0x321029bb), 3, ref(sheen)))
            checked(gd.GdipFillRectangleI(g, sheen, 0, 0, width, height))
        finally:
            if sheen.value:
                gd.GdipDeleteBrush(sheen)
        _rim(g, width, height, scale, mode)
        checked(gd.GdipCreateSolidFill(w.DWORD(accent), ref(ink)))
        size = {"start": 66, "paused": 36}.get(mode, 46) * scale
        x = (width-size)/2 if mode == "start" else 12*scale
        y = 14*scale if mode == "start" else (height-size)/2
        _avatar(g, ink, x, y, size)
        if mode == "start":
            gd.GdipFillRectangleI(g, ink, width//2-int(35*scale), height-int(20*scale),
                                  int(70*scale), max(2, round(2*scale)))
        else:
            bars = levels(mode, clock)
            for i, h in enumerate(bars):
                left = width - round((19 + i*6)*scale)
                thickness = max(2, round(3*scale))
                y = (height-round(h*scale))//2
                length = round(h*scale)-thickness
                gd.GdipFillRectangleI(g, ink, left, y+thickness//2, thickness, length)
                for end in (y, y+length):
                    gd.GdipFillEllipseI(g, ink, left, end, thickness, thickness)
    finally:
        if ink.value:
            gd.GdipDeleteBrush(ink)
        if gradient.value:
            gd.GdipDeleteBrush(gradient)
        gd.GdipDeleteGraphics(g)
