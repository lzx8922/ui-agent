# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Windows UI Automation 访问层。

核心思路和 macOS 的 Accessibility（AXUIElement）一样：不截图、不做 OCR，
直接问系统「这个窗口里有哪些控件、叫什么、什么类型、能不能点」。
Windows 这边对应的就是 UI Automation（UIA，本身也是无障碍 API）。

读取用 CacheRequest 批量缓存属性（一次 COM 往返拿一整套属性），
比逐条 Current* 属性读快一个数量级。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

import comtypes
import comtypes.client

# --- 类型库：首次运行生成 comtypes.gen.UIAutomationClient，之后走缓存 -------------
try:
    import comtypes.gen.UIAutomationClient as _UIA  # noqa: F401
except ImportError:  # pragma: no cover
    comtypes.client.GetModule("UIAutomationCore.dll")
    import comtypes.gen.UIAutomationClient as _UIA  # noqa: F401


# --- 控制类型 ID -> 稳定的英文名（给程序/模型看，不用本地化字符串） --------------
CONTROL_TYPES: dict[int, str] = {
    50000: "Button", 50001: "Calendar", 50002: "CheckBox", 50003: "ComboBox",
    50004: "Edit", 50005: "Hyperlink", 50006: "Image", 50007: "ListItem",
    50008: "List", 50009: "Menu", 50010: "MenuBar", 50011: "MenuItem",
    50012: "ProgressBar", 50013: "RadioButton", 50014: "ScrollBar",
    50015: "Slider", 50016: "Spinner", 50017: "StatusBar", 50018: "Tab",
    50019: "TabItem", 50020: "Text", 50021: "ToolBar", 50022: "ToolTip",
    50023: "Tree", 50024: "TreeItem", 50025: "Custom", 50026: "Group",
    50027: "Thumb", 50028: "DataGrid", 50029: "DataItem", 50030: "Document",
    50031: "SplitButton", 50032: "Window", 50033: "Pane", 50034: "Header",
    50035: "HeaderItem", 50036: "Table", 50037: "TitleBar", 50038: "Separator",
    50039: "SemanticZoom", 50040: "AppBar",
}

# 容易被点/能输入的角色，渲染时优先级高
INTERACTIVE = {
    "Button", "CheckBox", "ComboBox", "Edit", "Hyperlink", "ListItem",
    "MenuItem", "RadioButton", "Slider", "TabItem", "TreeItem", "DataItem",
    "SplitButton", "Document", "Spinner",
}

# 缓存请求里要一次性抓回来的属性
CACHED_PROPS = [
    _UIA.UIA_NamePropertyId,               # 30005
    _UIA.UIA_ControlTypePropertyId,        # 30003
    _UIA.UIA_AutomationIdPropertyId,       # 30011
    _UIA.UIA_ClassNamePropertyId,          # 30012
    _UIA.UIA_IsEnabledPropertyId,          # 30010
    _UIA.UIA_IsOffscreenPropertyId,        # 30022
    _UIA.UIA_IsKeyboardFocusablePropertyId,
    _UIA.UIA_HasKeyboardFocusPropertyId,
    _UIA.UIA_BoundingRectanglePropertyId,
    _UIA.UIA_ValueValuePropertyId,         # 30045
    _UIA.UIA_IsPasswordPropertyId,
    _UIA.UIA_AcceleratorKeyPropertyId,
    _UIA.UIA_HelpTextPropertyId,
    _UIA.UIA_LocalizedControlTypePropertyId,
    _UIA.UIA_ProcessIdPropertyId,
    _UIA.UIA_NativeWindowHandlePropertyId,
    _UIA.UIA_ToggleToggleStatePropertyId,
    _UIA.UIA_SelectionItemIsSelectedPropertyId,
]

MAX_TEXT = 120  # 单个属性截断长度，防止一整个文档正文把 token 吃光


def _clip(s: Any, n: int = MAX_TEXT) -> str:
    if s is None:
        return ""
    s = str(s).replace("\r\n", "\\n").replace("\n", "\\n").replace("\t", " ")
    s = s.strip()
    return s if len(s) <= n else s[: n - 1] + "\u2026"


def _rect(v: Any) -> tuple[int, int, int, int] | None:
    if v is None:
        return None
    try:
        if hasattr(v, "left"):
            return (int(v.left), int(v.top), int(v.right), int(v.bottom))
        if isinstance(v, (list, tuple)) and len(v) == 4:
            return tuple(int(x) for x in v)  # type: ignore[return-value]
    except Exception:
        pass
    return None


# --------------------------------------------------------------------------- #
# 节点
# --------------------------------------------------------------------------- #
@dataclass
class Node:
    idx: int
    depth: int
    path: tuple[int, ...]          # 从窗口根算起的子节点索引链，跨进程可用作定位符
    role: str
    ctid: int
    name: str
    auto_id: str
    cls: str
    value: str
    rect: tuple[int, int, int, int] | None
    states: list[str] = field(default_factory=list)
    pid: int = 0
    hwnd: int = 0
    truncated: bool = False
    kids: int = 0                  # 直接子节点数，用于剔掉空壳
    el: Any = None                 # 活元素，仅进程内可用（做点击/输入）

    # -- 序列化：给模型/JSON 用 ---------------------------------------------
    def to_dict(self) -> dict:
        d = {
            "id": self.idx,
            "depth": self.depth,
            "path": list(self.path),
            "role": self.role,
            "name": self.name,
        }
        if self.auto_id:
            d["automation_id"] = self.auto_id
        if self.cls:
            d["class"] = self.cls
        if self.value:
            d["value"] = self.value
        if self.rect:
            d["rect"] = list(self.rect)
        if self.states:
            d["states"] = self.states
        if self.role in INTERACTIVE:
            d["interactive"] = True
        if self.truncated:
            d["truncated"] = True
        return d

    def label(self) -> str:
        """`Button '保存'` 这种紧凑标签。"""
        nm = f" '{self.name}'" if self.name else " ''"
        return f"{self.role}{nm}"


# --------------------------------------------------------------------------- #
# 主入口
# --------------------------------------------------------------------------- #
class UIA:
    def __init__(self, timeout_ms: int = 2000):
        self.api = comtypes.client.CreateObject(
            _UIA.CUIAutomation, interface=_UIA.IUIAutomation
        )
        try:  # Win8+：卡死的程序别把整个进程拖住
            self.api.QueryInterface(_UIA.IUIAutomation2).put_ConnectionTimeout(timeout_ms)
        except Exception:
            pass
        self.req = self._make_cache()
        self.content = self.api.ContentViewWalker
        self.raw = self.api.RawViewWalker

    def _make_cache(self):
        req = self.api.CreateCacheRequest()
        for pid in CACHED_PROPS:
            try:
                req.AddProperty(pid)
            except Exception:
                pass
        req.AutomationElementMode = 1  # Full：保留活元素，才能调 Invoke/Value 等 pattern
        return req

    # -- 窗口 ---------------------------------------------------------------
    def root(self):
        return self.api.GetRootElement()

    def foreground(self):
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        return self.element_from_hwnd(hwnd)

    def element_from_hwnd(self, hwnd: int):
        return self.api.ElementFromHandle(ctypes.c_void_p(int(hwnd)))

    def focused(self):
        return self.api.GetFocusedElement()

    # -- 建节点 -------------------------------------------------------------
    def _node(self, el, idx: int, depth: int, path: tuple[int, ...]) -> Node:
        def g(attr, default=None):
            try:
                return getattr(el, attr)
            except Exception:
                return default

        # Value / ToggleState / IsSelected 在 UIA 里没有 Current* 访问器，
        # 只能按属性 ID 读（走 CacheRequest 拿到的是建树那一刻的快照，够快）。
        def cp(pid: int, default=None):
            try:
                v = el.GetCachedPropertyValue(pid)
                return default if v is None else v
            except Exception:
                return default

        ctid = int(g("CurrentControlType", 0) or 0)
        role = CONTROL_TYPES.get(ctid, f"Type{ctid}")
        states: list[str] = []
        if g("CurrentHasKeyboardFocus", 0):
            states.append("focus")
        if not g("CurrentIsEnabled", 1):
            states.append("disabled")
        if g("CurrentIsOffscreen", 0):
            states.append("offscreen")
        if g("CurrentIsPassword", 0):
            states.append("password")
        if cp(30086, 0) == 1:      # ToggleToggleState: 0=off 1=on 2=indeterminate
            states.append("checked")
        if cp(30079, 0):           # SelectionItemIsSelected
            states.append("selected")

        value = ""
        if role in {"Edit", "Document", "ComboBox", "Text", "DataItem",
                    "Slider", "Spinner", "ListItem"}:
            value = _clip(cp(30045, "") or "")
        if "password" in states:
            value = "***"

        return Node(
            idx=idx, depth=depth, path=path, role=role, ctid=ctid,
            name=_clip(g("CurrentName", "")),
            auto_id=_clip(g("CurrentAutomationId", ""), 60),
            cls=_clip(g("CurrentClassName", ""), 60),
            value=value, rect=_rect(g("CurrentBoundingRectangle", None)),
            states=states,
            pid=int(g("CurrentProcessId", 0) or 0),
            hwnd=int(g("CurrentNativeWindowHandle", 0) or 0),
            el=el,
        )

    # -- 遍历 ---------------------------------------------------------------
    def walk(
        self,
        root_el,
        max_depth: int = 12,
        max_nodes: int = 1200,
        raw: bool = False,
        visible_only: bool = False,
    ) -> list[Node]:
        walker = self.raw if raw else self.content
        nodes: list[Node] = []
        t0 = time.perf_counter()
        self.last_walk_ms = 0.0

        def rec(el, depth: int, path: tuple[int, ...]) -> Node:
            node = self._node(el, len(nodes), depth, path)
            nodes.append(node)
            if visible_only and "offscreen" in node.states and depth > 0:
                return node
            if depth >= max_depth or len(nodes) >= max_nodes:
                node.truncated = True
                return node
            try:
                child = walker.GetFirstChildElementBuildCache(el, self.req)
            except Exception:
                node.truncated = True
                child = None
            i = 0
            node.kids = 0
            # A null COM pointer is false but is not necessarily Python None.
            while child:
                if len(nodes) >= max_nodes:
                    node.truncated = True
                    break
                try:
                    rec(child, depth + 1, path + (i,))
                    node.kids += 1
                    child = walker.GetNextSiblingElementBuildCache(child, self.req)
                except Exception:
                    node.truncated = True
                    break
                i += 1
            return node

        # Unlike children from the cache-aware walker, HWND roots may be uncached.
        try:
            cached_root = root_el.BuildUpdatedCache(self.req)
            if cached_root:
                root_el = cached_root
        except (AttributeError, OSError, comtypes.COMError):
            pass
        rec(root_el, 0, ())
        # 控件的内部实现节点（ControlType=0、无名无值、无子）纯噪音，剔掉
        nodes = [n for n in nodes
                 if not (n.ctid == 0 and not n.name and not n.value and n.kids == 0)]
        for i, n in enumerate(nodes):   # 重新编号，保证 #N 连续
            n.idx = i
        self.last_walk_ms = (time.perf_counter() - t0) * 1000
        return nodes

    # -- 定位 ---------------------------------------------------------------
    def find_by_path(self, nodes: Iterable[Node], path: Iterable[int]) -> Node | None:
        want = tuple(path)
        for n in nodes:
            if n.path == want:
                return n
        return None

    def find_one(
        self, nodes: list[Node], name: str | None = None, auto_id: str | None = None,
        role: str | None = None, contains: bool = True,
    ) -> Node | None:
        def m(v: str, pat: str | None) -> bool:
            if not pat:
                return True
            return pat.lower() in v.lower() if contains else v.lower() == pat.lower()

        for n in nodes:
            if not m(n.name, name) or not m(n.auto_id, auto_id):
                continue
            if role and n.role.lower() != role.lower():
                continue
            return n
        return None

    def find_all(self, nodes: list[Node], name: str | None = None,
                 auto_id: str | None = None, role: str | None = None,
                 contains: bool = True) -> list[Node]:
        out = []
        for n in nodes:
            if name and (name.lower() not in n.name.lower() if contains else n.name.lower() != name.lower()):
                continue
            if auto_id and (auto_id.lower() not in n.auto_id.lower() if contains
                            else auto_id.lower() != n.auto_id.lower()):
                continue
            if role and n.role.lower() != role.lower():
                continue
            out.append(n)
        return out


# --------------------------------------------------------------------------- #
# 顶层窗口枚举（用 Win32 API，比 UIA root 子节点更可靠）
# --------------------------------------------------------------------------- #
def top_windows(visible_only: bool = True) -> list[dict]:
    user32 = ctypes.windll.user32
    out: list[dict] = []
    EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        if visible_only and not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0 and not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        r = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        out.append({
            "hwnd": int(hwnd),
            "title": buf.value,
            "class": cls.value,
            "pid": pid.value,
            "rect": [r.left, r.top, r.right, r.bottom],
            "minimized": bool(user32.IsIconic(hwnd)),
        })
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return out


def match_window(pattern: str | None = None, pid: int | None = None,
                 hwnd: int | None = None, *, unique: bool = False) -> dict | None:
    """按标题子串/正则、进程号或句柄挑一个顶层窗口。"""
    import re

    wins = top_windows(visible_only=False)
    if hwnd:
        for w in wins:
            if w["hwnd"] == int(hwnd):
                if unique and pid and w["pid"] != int(pid):
                    return None
                if unique and pattern and not (re.search(pattern, w["title"] or "", re.I)
                                               or pattern.lower() in (w["title"] or "").lower()):
                    return None
                return w
        return None
    if pid:
        wins = [w for w in wins if w["pid"] == int(pid)]
    if pattern:
        rx = re.compile(pattern, re.I)
        hits = [w for w in wins if rx.search(w["title"] or "")]
        if not hits:  # 退回子串匹配，正则语法容易误伤
            hits = [w for w in wins if pattern.lower() in (w["title"] or "").lower()]
        wins = hits
    wins = [w for w in wins if w["title"] or w["class"] in ("Notepad", "CabinetWClass")]
    if not wins:
        return None
    if unique and len(wins) != 1:
        ids = ", ".join(hex(w["hwnd"]) for w in wins[:8])
        raise ValueError(f"匹配到 {len(wins)} 个窗口，请指定 hwnd: {ids}")
    wins.sort(key=lambda w: (w["minimized"], -(w["rect"][2] - w["rect"][0]) * (w["rect"][3] - w["rect"][1])))
    return wins[0]
