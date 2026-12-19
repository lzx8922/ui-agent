# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Native glass overlay. GDI+ draws the avatar directly onto the surface."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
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


def surface(hdc, width, height, scale, mode, dark):
    if not _token.value:
        checked(gd.GdiplusStartup(ref(_token), ref(Startup(1)), None))
    g, gradient, ink = ptr(), ptr(), ptr()
    checked(gd.GdipCreateFromHDC(w.HDC(hdc), ref(g)))
    try:
        checked(gd.GdipSetSmoothingMode(g, 4))
        top, bottom, accent = ((0xff334f67, 0xff101e36, 0xff8affef) if dark else
                               (0xfff6fcff, 0xffc3dfef, 0xff075d73))
        # Span the far corner so a repeated gradient never cuts through the badge.
        extent = (width * 0.45 + height) / (1 + 0.45**2) + 2
        a, b = w.POINT(0, 0), w.POINT(round(extent * 0.45), round(extent))
        checked(gd.GdipCreateLineBrushI(ref(a), ref(b), w.DWORD(top), w.DWORD(bottom), 3, ref(gradient)))
        checked(gd.GdipFillRectangleI(g, gradient, 0, 0, width, height))
        checked(gd.GdipCreateSolidFill(w.DWORD(0xaaffffff), ref(ink)))
        checked(gd.GdipFillRectangleI(g, ink, 0, 0, width, max(1, round(scale))))
        checked(gd.GdipSetSolidFillColor(ink, w.DWORD(accent)))
        size = {"start": 66, "paused": 36}.get(mode, 46) * scale
        x = (width-size)/2 if mode == "start" else 10*scale
        y = 14*scale if mode == "start" else (height-size)/2
        _avatar(g, ink, x, y, size)
        if mode == "start":
            gd.GdipFillRectangleI(g, ink, width//2-int(35*scale), height-int(20*scale),
                                  int(70*scale), max(2, round(2*scale)))
        else:
            bars = (13, 13) if mode == "paused" else (9, 18, 27, 18, 9)
            for i, h in enumerate(bars):
                left = width - round((19 + i*6)*scale)
                gd.GdipFillRectangleI(g, ink, left, (height-round(h*scale))//2,
                                      max(2, round(3*scale)), round(h*scale))
    finally:
        if ink.value:
            gd.GdipDeleteBrush(ink)
        if gradient.value:
            gd.GdipDeleteBrush(gradient)
        gd.GdipDeleteGraphics(g)
