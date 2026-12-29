#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""图钉待办（PinTodo）- 轻量桌面待办便签。

单文件实现，仅依赖 Python 标准库（tkinter）。
- 无边框 macOS 风格三色圆点表头，窗口可拖动/缩放
- 系统托盘常驻（Windows），不在任务栏显示
- 图钉置顶开关，默认置顶
- 连续滚动列表、搜索过滤、单条图钉置顶
- 数据安全：原子写入、自动备份、损坏文件隔离、兼容旧版本数据
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import struct
import sys
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

APP_TITLE = "图钉待办"
SCHEMA_VERSION = 2
AUTOSAVE_MS = 30_000

if os.name == "nt":
    UI_FONT = "Microsoft YaHei UI"
elif sys.platform == "darwin":
    UI_FONT = "PingFang SC"
else:
    UI_FONT = "Noto Sans CJK SC"
GEOMETRY_RE = re.compile(r"\d{3,4}x\d{3,4}(?:[+-]\d+[+-]\d+)?")
TIME_FMT = "%m/%d %H:%M"

DEFAULT_SCHEME = "奶油白"

# 重新打磨的 8 套配色：低饱和底色 + 高对比前景 + 统一强调色
COLOR_SCHEMES = {
    "奶油白": {
        "bg": "#FAF6EF", "fg": "#3D3A35", "muted": "#A39C92",
        "accent": "#C96A4A", "card": "#FFFFFF", "entry_bg": "#F3EDE3",
        "button_bg": "#C96A4A", "button_fg": "#FFFFFF", "button_hover": "#B45A3C",
        "danger": "#D9534F", "danger_hover": "#BF423E", "border": "#E8DFD2",
    },
    "雾霾蓝": {
        "bg": "#F4F7FB", "fg": "#2F3B4C", "muted": "#94A3B8",
        "accent": "#4A7BDC", "card": "#FFFFFF", "entry_bg": "#ECF2F9",
        "button_bg": "#4A7BDC", "button_fg": "#FFFFFF", "button_hover": "#3A69C4",
        "danger": "#D9534F", "danger_hover": "#BF423E", "border": "#DCE5F0",
    },
    "鼠尾草绿": {
        "bg": "#F4F8F3", "fg": "#33453A", "muted": "#9BAFA1",
        "accent": "#4F8A61", "card": "#FFFFFF", "entry_bg": "#EAF2EB",
        "button_bg": "#4F8A61", "button_fg": "#FFFFFF", "button_hover": "#417652",
        "danger": "#D95D54", "danger_hover": "#C04B43", "border": "#DCE7DD",
    },
    "樱花粉": {
        "bg": "#FCF5F6", "fg": "#4A3A3E", "muted": "#B8A1A6",
        "accent": "#C96072", "card": "#FFFFFF", "entry_bg": "#F8ECEF",
        "button_bg": "#C96072", "button_fg": "#FFFFFF", "button_hover": "#B44F60",
        "danger": "#D9534F", "danger_hover": "#BF423E", "border": "#EEDDE0",
    },
    "紫水晶": {
        "bg": "#F7F4FC", "fg": "#3D3552", "muted": "#A79CB8",
        "accent": "#7466BE", "card": "#FFFFFF", "entry_bg": "#EFEAF9",
        "button_bg": "#7466BE", "button_fg": "#FFFFFF", "button_hover": "#6355AC",
        "danger": "#D65A63", "danger_hover": "#BF4851", "border": "#E5DEF2",
    },
    "暖沙棕": {
        "bg": "#F9F3EA", "fg": "#443A31", "muted": "#B3A392",
        "accent": "#A96B3D", "card": "#FFFDF9", "entry_bg": "#F3E9DC",
        "button_bg": "#A96B3D", "button_fg": "#FFFFFF", "button_hover": "#955B31",
        "danger": "#D9584C", "danger_hover": "#C2463B", "border": "#E9DCCB",
    },
    "石墨黑": {
        "bg": "#1F2126", "fg": "#ECEDEF", "muted": "#8B909A",
        "accent": "#7AA2F7", "card": "#282B32", "entry_bg": "#24272D",
        "button_bg": "#7AA2F7", "button_fg": "#101318", "button_hover": "#6A8FE6",
        "danger": "#F7768E", "danger_hover": "#F05A76", "border": "#343841",
    },
    "午夜蓝": {
        "bg": "#171A26", "fg": "#E4E7F0", "muted": "#7C8399",
        "accent": "#E0AF68", "card": "#1F2333", "entry_bg": "#1B1F2D",
        "button_bg": "#E0AF68", "button_fg": "#1A1C24", "button_hover": "#CF9E57",
        "danger": "#F7768E", "danger_hover": "#E05A74", "border": "#2B3044",
    },
}

PIN_STYLES = {
    "奶油白": {"pin_bg": "#FBECE3", "pin_border": "#E4A98C"},
    "雾霾蓝": {"pin_bg": "#E9F0FC", "pin_border": "#9FB8EA"},
    "鼠尾草绿": {"pin_bg": "#E8F2EA", "pin_border": "#9BC0A5"},
    "樱花粉": {"pin_bg": "#FBE9EC", "pin_border": "#E2A5AF"},
    "紫水晶": {"pin_bg": "#EEEAF9", "pin_border": "#B6ABE0"},
    "暖沙棕": {"pin_bg": "#F7EBDD", "pin_border": "#D3B08F"},
    "石墨黑": {"pin_bg": "#2B3550", "pin_border": "#7AA2F7"},
    "午夜蓝": {"pin_bg": "#2B2A22", "pin_border": "#B08A4F"},
}
for _scheme_name, _pin_style in PIN_STYLES.items():
    COLOR_SCHEMES[_scheme_name].update(_pin_style)

# 旧版配色名 -> 新配色（保证旧 config.json 平滑迁移）
LEGACY_THEME_ALIASES = {
    "北欧白": "雾霾蓝",
    "温暖米黄": "奶油白",
    "莫兰迪粉": "樱花粉",
    "莫兰迪蓝": "雾霾蓝",
    "莫兰迪绿": "鼠尾草绿",
    "日式和风": "暖沙棕",
    "渐变紫": "紫水晶",
    "深空灰": "石墨黑",
    "午夜黑": "午夜蓝",
}


# ---------------------------------------------------------------------------
# 路径与配置
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _log_error(message: str) -> None:
    """在 --windowed 打包模式下 sys.stderr 可能为 None，避免打印日志时崩溃。"""
    if sys.stderr is None:
        return
    try:
        print(message, file=sys.stderr)
    except Exception:
        pass


def app_data_dir() -> Path:
    """主数据目录。旧版数据会由 legacy 路径自动导入。"""
    if os.name == "nt":
        base = os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Roaming"
        return root / "PinTodo"
    return Path.home() / ".pintodo"


def default_data_file() -> Path:
    return app_data_dir() / "data.json"


def default_config_file() -> Path:
    return app_data_dir() / "config.json"


def legacy_data_files() -> list[Path]:
    """旧版（TodoNote / TodoStickyNote）数据位置，仅在新数据文件不存在时导入一次。"""
    if os.name == "nt":
        base = os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Roaming"
        return [
            root / "TodoNote" / "data.json",
            root / "TodoStickyNote" / "todos.json",
        ]
    return [
        Path.home() / ".todonote" / "data.json",
        Path.home() / ".todo_sticky_note" / "todos.json",
    ]


def legacy_config_files() -> list[Path]:
    if os.name == "nt":
        base = os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Roaming"
        return [
            root / "TodoNote" / "config.json",
            root / "TodoStickyNote" / "config.json",
        ]
    return [
        Path.home() / ".todonote" / "config.json",
        Path.home() / ".todo_sticky_note" / "config.json",
    ]


def resource_path(filename: str) -> Optional[Path]:
    """定位随程序分发的资源文件（源码运行 / PyInstaller 打包均可）。"""
    candidates = []
    frozen_dir = getattr(sys, "_MEIPASS", None)
    if frozen_dir:
        candidates.append(Path(frozen_dir) / filename)
    candidates.append(Path(__file__).resolve().parent / filename)
    candidates.append(Path.cwd() / filename)
    for path in candidates:
        if path.exists():
            return path
    return None


def _atomic_write_json(path: Path, payload) -> None:
    """同目录临时文件 + os.replace，避免写入中途损坏原文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}-", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def default_config() -> dict:
    return {
        "color_scheme": DEFAULT_SCHEME,
        "topmost": True,
        "geometry": "",
        "layout_version": 2,
    }


def load_config(path: Path) -> dict:
    cfg = default_config()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                scheme = data.get("color_scheme")
                scheme = LEGACY_THEME_ALIASES.get(scheme, scheme)
                if scheme in COLOR_SCHEMES:
                    cfg["color_scheme"] = scheme
                if isinstance(data.get("topmost"), bool):
                    cfg["topmost"] = data["topmost"]
                geo = data.get("geometry")
                if isinstance(geo, str) and GEOMETRY_RE.fullmatch(geo):
                    cfg["geometry"] = geo
                # 旧配置没有 layout_version，这里显式置 0 以触发一次性布局迁移
                layout_version = data.get("layout_version")
                cfg["layout_version"] = layout_version if isinstance(layout_version, int) else 0
    except Exception:
        pass
    return cfg


def popup_position(
    parent_x: int, parent_y: int, parent_w: int, parent_h: int,
    popup_w: int, popup_h: int,
    vroot_x: int, vroot_y: int, vroot_w: int, vroot_h: int,
) -> tuple[int, int]:
    """计算弹窗居中于父窗口的坐标，并限制在整个虚拟桌面范围内。

    注意：多显示器下左侧/上方副屏坐标为负数，不能用 max(0, x) 截断，
    否则弹窗会被强制拉回主屏。
    """
    x = parent_x + (parent_w - popup_w) // 2
    y = parent_y + (parent_h - popup_h) // 2
    if vroot_w > 0:
        x = max(vroot_x, min(x, vroot_x + vroot_w - popup_w))
    if vroot_h > 0:
        y = max(vroot_y, min(y, vroot_y + vroot_h - popup_h))
    return x, y


def save_config(path: Path, config: dict) -> None:
    try:
        _atomic_write_json(path, config)
    except Exception as exc:  # 配置写失败不应阻塞程序
        _log_error(f"[pintodo] 保存配置失败: {exc}")


# ---------------------------------------------------------------------------
# 数据模型与存储
# ---------------------------------------------------------------------------

class TodoItem:
    __slots__ = ("id", "text", "completed", "created_at", "completed_at", "pinned")

    def __init__(
        self,
        text: str,
        id: Optional[str] = None,
        completed: bool = False,
        created_at: Optional[str] = None,
        completed_at: Optional[str] = None,
        pinned: bool = False,
    ):
        self.id = str(id) if id else uuid.uuid4().hex
        self.text = str(text)
        self.completed = bool(completed)
        self.created_at = created_at or _now_iso()
        self.completed_at = completed_at if self.completed else None
        self.pinned = bool(pinned)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "completed": self.completed,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "pinned": self.pinned,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TodoItem":
        if not isinstance(data, dict):
            raise ValueError("待办条目必须是对象")
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("待办内容为空")
        completed = bool(data.get("completed", False))
        completed_at = data.get("completed_at") if completed else None
        if not isinstance(completed_at, str):
            completed_at = None
        created_at = data.get("created_at")
        if not isinstance(created_at, str) or not created_at:
            created_at = _now_iso()
        item_id = data.get("id") or uuid.uuid4().hex
        return cls(
            text,
            id=item_id,
            completed=completed,
            created_at=created_at,
            completed_at=completed_at,
            pinned=bool(data.get("pinned", False)),
        )


def _parse_payload(raw) -> tuple[list[TodoItem], int]:
    """接受新版 {"version":2,"todos":[...]} 与旧版裸列表，返回 (条目, 跳过数)。"""
    if isinstance(raw, dict):
        raw_items = raw.get("todos")
    elif isinstance(raw, list):
        raw_items = raw
    else:
        raise ValueError("无法识别的数据格式")
    if not isinstance(raw_items, list):
        raise ValueError("数据格式错误：todos 不是列表")
    items: list[TodoItem] = []
    skipped = 0
    for entry in raw_items:
        try:
            items.append(TodoItem.from_dict(entry))
        except Exception:
            skipped += 1
    return items, skipped


class TodoStore:
    """待办数据的加载、保存与操作，不依赖 GUI，便于测试。"""

    def __init__(self, data_file: Path, backup_file: Optional[Path] = None):
        self.data_file = Path(data_file)
        self.backup_file = (
            Path(backup_file)
            if backup_file
            else self.data_file.with_name(self.data_file.name + ".bak")
        )
        self.todos: list[TodoItem] = []
        self.load_error: Optional[str] = None
        self.imported_from: Optional[Path] = None
        self.dirty = False

    # -- 持久化 ----------------------------------------------------------

    def load(self, legacy_paths: Iterable[Path] = ()) -> None:
        self.todos = []
        self.load_error = None
        self.imported_from = None
        self.dirty = False

        if self.data_file.exists():
            items, skipped = self._read_file(self.data_file)
            if items is None:
                self._backup_corrupted()
                return
            self.todos = items
            if skipped:
                self.load_error = f"已跳过 {skipped} 条无效待办。"
            return

        # 主数据文件不存在：尝试从旧版本位置导入一次
        for legacy in legacy_paths:
            legacy = Path(legacy)
            if not legacy.exists():
                continue
            items, skipped = self._read_file(legacy)
            if items is None:
                continue
            self.todos = items
            self.imported_from = legacy
            if skipped:
                self.load_error = f"已从旧版本导入 {len(items)} 条待办（跳过 {skipped} 条无效数据）。"
            try:
                self.save()
            except Exception as exc:
                self.load_error = f"旧数据导入成功，但保存失败：{exc}"
                self.dirty = True
            return

    def _read_file(self, path: Path) -> tuple[Optional[list[TodoItem]], int]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            return _parse_payload(raw)
        except Exception as exc:
            self.load_error = f"数据文件无法解析：{exc}"
            return None, 0

    def _backup_corrupted(self) -> None:
        """隔离损坏文件，绝不直接覆盖用户原文件。"""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.data_file.with_name(f"{self.data_file.name}.corrupt-{stamp}")
        try:
            shutil.copy2(self.data_file, target)
            self.load_error = (
                (self.load_error or "数据文件损坏")
                + f"\n\n原文件已备份到：\n{target}"
            )
        except OSError:
            pass

    def save(self) -> None:
        payload = {
            "version": SCHEMA_VERSION,
            "todos": [t.to_dict() for t in self.todos],
        }
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        # 覆盖前保留一份上次成功保存的备份
        if self.data_file.exists():
            try:
                shutil.copy2(self.data_file, self.backup_file)
            except OSError:
                pass
        _atomic_write_json(self.data_file, payload)
        self.dirty = False

    # -- 查询 ------------------------------------------------------------

    def find(self, todo_id: str) -> Optional[TodoItem]:
        return next((t for t in self.todos if t.id == todo_id), None)

    def pending(self) -> list[TodoItem]:
        return sorted(
            (t for t in self.todos if not t.completed),
            key=lambda t: (t.pinned, t.created_at),
            reverse=True,
        )

    def completed(self) -> list[TodoItem]:
        return sorted(
            (t for t in self.todos if t.completed),
            key=lambda t: t.completed_at or "",
            reverse=True,
        )

    def counts(self) -> tuple[int, int]:
        done = sum(1 for t in self.todos if t.completed)
        return len(self.todos) - done, done

    # -- 修改 ------------------------------------------------------------

    def add(self, text: str) -> Optional[TodoItem]:
        text = text.strip()
        if not text:
            return None
        item = TodoItem(text)
        self.todos.insert(0, item)
        self.dirty = True
        return item

    def toggle_pin(self, todo_id: str) -> Optional[TodoItem]:
        item = self.find(todo_id)
        if item is None:
            return None
        item.pinned = not item.pinned
        self.dirty = True
        return item

    def toggle(self, todo_id: str) -> Optional[TodoItem]:
        item = self.find(todo_id)
        if item is None:
            return None
        item.completed = not item.completed
        item.completed_at = _now_iso() if item.completed else None
        self.dirty = True
        return item

    def delete(self, todo_id: str) -> Optional[TodoItem]:
        item = self.find(todo_id)
        if item is None:
            return None
        self.todos.remove(item)
        self.dirty = True
        return item

    def restore(self, items: Iterable[TodoItem]) -> int:
        restored = 0
        for item in items:
            if self.find(item.id) is None:
                self.todos.append(item)
                restored += 1
        if restored:
            self.dirty = True
        return restored

    def update_text(self, todo_id: str, text: str) -> bool:
        text = text.strip()
        item = self.find(todo_id)
        if item is None or not text:
            return False
        if item.text != text:
            item.text = text
            self.dirty = True
        return True

    def clear_completed(self) -> list[TodoItem]:
        removed = [t for t in self.todos if t.completed]
        if removed:
            self.todos = [t for t in self.todos if not t.completed]
            self.dirty = True
        return removed


# ---------------------------------------------------------------------------
# Windows 系统托盘（纯 ctypes，无第三方依赖）
# ---------------------------------------------------------------------------

def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _dist_to_segment(px: float, py: float, x1: float, y1: float,
                     x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return ((px - x1) ** 2 + (py - y1) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    cx, cy = x1 + t * dx, y1 + t * dy
    return ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5


def _build_tray_ico(color: str = "#C96A4A", size: int = 32) -> bytes:
    """绘制一个带白色对勾的圆形托盘图标（32 位 RGBA ICO 字节）。"""
    r, g, b = _hex_to_rgb(color)
    radius = size / 2.0 - 2.0
    center = (size - 1) / 2.0
    pixels = bytearray()
    # ICO 的 DIB 自下而上存储
    for y in range(size - 1, -1, -1):
        for x in range(size):
            inside = (x - center) ** 2 + (y - center) ** 2 <= radius * radius
            if inside:
                d1 = _dist_to_segment(x, y, 8, 16, 14, 22)
                d2 = _dist_to_segment(x, y, 14, 22, 24, 10)
                if min(d1, d2) <= 2.3:
                    pixels.extend((255, 255, 255, 255))
                else:
                    pixels.extend((b, g, r, 255))
            else:
                pixels.extend((0, 0, 0, 0))
    and_mask = bytes(((size + 31) // 32) * 4 * size)
    bih = struct.pack(
        "<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0,
        len(pixels) + len(and_mask), 0, 0, 0, 0,
    )
    image = bih + bytes(pixels) + and_mask
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(image), 22)
    return header + entry + image


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _LRESULT = ctypes.c_ssize_t
    _WNDPROC = ctypes.WINFUNCTYPE(
        _LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", _GUID),
            ("hBalloonIcon", wintypes.HICON),
        ]

    class _WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", _WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class WindowsTrayIcon:
        """在后台线程维护 Shell_NotifyIcon 托盘图标与右键菜单。"""

        WM_TRAY = 0x8001
        WM_LBUTTONUP = 0x0202
        WM_LBUTTONDBLCLK = 0x0203
        WM_RBUTTONUP = 0x0205
        NIM_ADD = 0x00000000
        NIM_DELETE = 0x00000002
        NIF_MESSAGE = 0x00000001
        NIF_ICON = 0x00000002
        NIF_TIP = 0x00000004

        def __init__(self, actions: "queue.Queue[str]", color: str = "#C96A4A"):
            self._actions = actions
            self._color = color
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._wndproc_cb = _WNDPROC(self._wndproc)
            self._stop_event = threading.Event()
            self._thread: Optional[threading.Thread] = None
            self._hwnd: Optional[int] = None
            self._hicon = None
            self._icon_owned = False
            self._nid = None
            self._icon_deleted = False
            self._class_registered = False
            self._class_name = ""
            self._added = False
            self._setup_prototypes()

        def _setup_prototypes(self) -> None:
            u, s, k = self._user32, self._shell32, self._kernel32
            k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            k.GetModuleHandleW.restype = wintypes.HMODULE
            u.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
            u.RegisterClassExW.restype = wintypes.ATOM
            u.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
            u.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
            ]
            u.CreateWindowExW.restype = wintypes.HWND
            u.DestroyWindow.argtypes = [wintypes.HWND]
            u.DefWindowProcW.argtypes = [
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            ]
            u.DefWindowProcW.restype = _LRESULT
            u.GetMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                wintypes.UINT, wintypes.UINT,
            ]
            u.GetMessageW.restype = ctypes.c_int
            u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            u.DispatchMessageW.restype = _LRESULT
            u.PostMessageW.argtypes = [
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            ]
            u.PostQuitMessage.argtypes = [ctypes.c_int]
            u.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            u.LoadImageW.restype = wintypes.HANDLE
            u.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
            u.LoadIconW.restype = wintypes.HICON
            u.DestroyIcon.argtypes = [wintypes.HICON]
            u.GetSystemMetrics.argtypes = [ctypes.c_int]
            u.GetSystemMetrics.restype = ctypes.c_int
            u.CreatePopupMenu.restype = wintypes.HMENU
            u.AppendMenuW.argtypes = [
                wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR
            ]
            u.AppendMenuW.restype = wintypes.BOOL
            u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            u.SetForegroundWindow.argtypes = [wintypes.HWND]
            u.TrackPopupMenu.argtypes = [
                wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
            ]
            u.TrackPopupMenu.restype = ctypes.c_int
            u.DestroyMenu.argtypes = [wintypes.HMENU]
            s.Shell_NotifyIconW.argtypes = [
                wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)
            ]
            s.Shell_NotifyIconW.restype = wintypes.BOOL

        def start(self) -> None:
            self._thread = threading.Thread(
                target=self._run, name="PinTodoTray", daemon=True
            )
            self._thread.start()

        def stop(self) -> None:
            self._stop_event.set()
            hwnd = self._hwnd
            if hwnd:
                try:
                    self._user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                except Exception:
                    pass
            thread = self._thread
            if thread and thread.is_alive():
                thread.join(timeout=2.0)

        # -- 后台线程 ----------------------------------------------------

        def _run(self) -> None:
            try:
                self._run_inner()
            except Exception as exc:
                _log_error(f"[pintodo] 托盘线程异常: {exc}")

        def _run_inner(self) -> None:
            u, k = self._user32, self._kernel32
            hinst = k.GetModuleHandleW(None)
            class_name = f"PinTodoTray_{os.getpid()}_{id(self)}"
            self._class_name = class_name
            wc = _WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc_cb
            wc.hInstance = hinst
            wc.lpszClassName = class_name
            if not u.RegisterClassExW(ctypes.byref(wc)):
                return
            self._class_registered = True
            hwnd = u.CreateWindowExW(
                0, class_name, APP_TITLE, 0, 0, 0, 0, 0, None, None, hinst, None
            )
            if not hwnd:
                self._cleanup(hinst)
                return
            self._hwnd = hwnd

            icon = self._load_icon()
            self._hicon = icon
            nid = _NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            flags = self.NIF_MESSAGE | self.NIF_TIP
            if icon:
                flags |= self.NIF_ICON
            nid.uFlags = flags
            nid.uCallbackMessage = self.WM_TRAY
            nid.hIcon = icon or 0
            nid.szTip = APP_TITLE
            self._nid = nid
            self._added = bool(self._shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid)))

            if self._stop_event.is_set():
                self._cleanup(hinst)
                return

            msg = wintypes.MSG()
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
            self._cleanup(hinst)

        def _cleanup(self, hinst) -> None:
            try:
                if self._nid is not None and not self._icon_deleted:
                    self._shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(self._nid))
                    self._icon_deleted = True
            except Exception:
                pass
            try:
                if self._hwnd:
                    self._user32.DestroyWindow(self._hwnd)
                    self._hwnd = None
            except Exception:
                pass
            try:
                if self._icon_owned and self._hicon:
                    self._user32.DestroyIcon(self._hicon)
                    self._hicon = None
            except Exception:
                pass
            try:
                if self._class_registered and self._class_name:
                    self._user32.UnregisterClassW(self._class_name, hinst)
                    self._class_registered = False
            except Exception:
                pass

        def _load_icon(self):
            u = self._user32
            # 优先使用随程序分发的应用图标（含 16/24/32/48/64/128/256 多尺寸）
            icon_file = resource_path("pintodo.ico")
            if icon_file is not None:
                try:
                    size = u.GetSystemMetrics(49) or 16  # SM_CXSMICON
                    handle = u.LoadImageW(
                        None, str(icon_file), 1, size, size, 0x0010  # IMAGE_ICON | LR_LOADFROMFILE
                    )
                    if handle:
                        self._icon_owned = True
                        return handle
                except Exception:
                    pass
            # 兜底 1：运行时生成同色系圆形对勾图标
            try:
                ico_path = Path(tempfile.gettempdir()) / (
                    f"pintodo_tray_{os.getpid()}_{id(self)}.ico"
                )
                ico_path.write_bytes(_build_tray_ico(self._color))
                handle = u.LoadImageW(None, str(ico_path), 1, 0, 0, 0x0010)
                try:
                    ico_path.unlink()
                except OSError:
                    pass
                if handle:
                    self._icon_owned = True
                    return handle
            except Exception:
                pass
            # 兜底 2：系统默认应用图标
            try:
                return u.LoadIconW(None, 32512)
            except Exception:
                return None

        def _wndproc(self, hwnd, msg, wparam, lparam):
            try:
                if msg == self.WM_TRAY:
                    if lparam in (self.WM_LBUTTONUP, self.WM_LBUTTONDBLCLK):
                        self._actions.put("show")
                    elif lparam == self.WM_RBUTTONUP:
                        self._popup_menu(hwnd)
                    return 0
                if msg == 0x0002:  # WM_DESTROY
                    self._user32.PostQuitMessage(0)
                    return 0
                return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)
            except Exception:
                return 0

        def _popup_menu(self, hwnd) -> None:
            u = self._user32
            menu = u.CreatePopupMenu()
            if not menu:
                return
            try:
                u.AppendMenuW(menu, 0x0000, 1, "显示图钉待办")
                u.AppendMenuW(menu, 0x0800, 0, None)  # 分隔线
                u.AppendMenuW(menu, 0x0000, 2, "退出")
                pt = wintypes.POINT()
                u.GetCursorPos(ctypes.byref(pt))
                u.SetForegroundWindow(hwnd)
                cmd = u.TrackPopupMenu(
                    menu, 0x0100 | 0x0002, pt.x, pt.y, 0, hwnd, None  # TPM_RETURNCMD|TPM_RIGHTBUTTON
                )
                u.PostMessageW(hwnd, 0x0000, 0, 0)
                if cmd == 1:
                    self._actions.put("show")
                elif cmd == 2:
                    self._actions.put("quit")
            finally:
                u.DestroyMenu(menu)


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------

def _enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


class PinTodoApp:
    def __init__(
        self,
        data_file: Optional[Path] = None,
        config_file: Optional[Path] = None,
        enable_tray: Optional[bool] = None,
    ):
        _enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        icon = resource_path("pintodo.ico")
        if icon is not None:
            try:
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass  # 非 Windows 平台可能不支持 .ico
        try:
            dpi = self.root.winfo_fpixels("1i")
        except tk.TclError:
            dpi = 96.0
        self.scale = min(3.0, max(1.0, dpi / 96.0))

        using_default_paths = data_file is None and config_file is None
        self.data_file = Path(data_file) if data_file else default_data_file()
        if config_file:
            self.config_file = Path(config_file)
        elif data_file:
            self.config_file = self.data_file.with_name("config.json")
        else:
            self.config_file = default_config_file()

        self.config = load_config(self.config_file)
        if using_default_paths and not self.config_file.exists():
            self._migrate_legacy_config()
        if self.config_file.exists() and self.config.get("layout_version") != 2:
            # 旧配置只迁移一次：改用新的细长默认尺寸，之后仍记住用户调整
            self.config["geometry"] = ""
            self.config["layout_version"] = 2
        self.color_name = self.config["color_scheme"]
        self.colors = COLOR_SCHEMES[self.color_name]
        self.topmost = bool(self.config["topmost"])
        self.show_history = False
        self.search_text = ""
        self._undo_items: list[TodoItem] = []
        self._placeholder_active = False
        self._placeholder_text = "添加待办，回车确认"
        self._closing = False
        self._save_error_shown = False
        self._maximized = False
        self._normal_geometry = ""
        self._drag_offset: Optional[tuple[int, int]] = None
        self._resize_start = None
        self._light_dots: list[tuple[int, int, int, int]] = []
        self._focus_after_id = None
        self._notice_after_id = None
        self._autosave_after_id = None
        self._tray_after_id = None

        self.store = TodoStore(self.data_file)
        self.store.load(legacy_paths=legacy_data_files() if using_default_paths else ())

        self._tray: Optional["WindowsTrayIcon"] = None
        self._tray_queue: "queue.Queue[str]" = queue.Queue()
        tray_enabled = (os.name == "nt") if enable_tray is None else bool(enable_tray)

        self._setup_window()
        self._build_ui()
        self._bind_shortcuts()
        self._render(reset_scroll=True)
        self._schedule_autosave()

        if tray_enabled and os.name == "nt":
            try:
                self._tray = WindowsTrayIcon(self._tray_queue)
                self._tray.start()
                self._tray_after_id = self.root.after(150, self._poll_tray)
            except Exception as exc:
                _log_error(f"[pintodo] 托盘图标不可用: {exc}")
                self._tray = None

        self._focus_after_id = self.root.after(100, self._initial_focus)
        if self.store.load_error or self.store.imported_from:
            self._notice_after_id = self.root.after(250, self._show_load_notice)

    # -- 窗口与初始化 ----------------------------------------------------

    def _px(self, value: int) -> int:
        """逻辑像素按屏幕 DPI 缩放，保证高 DPI 下布局不裁切。"""
        return max(1, int(round(value * self.scale)))

    def _migrate_legacy_config(self) -> None:
        """首次使用 PinTodo 数据目录时，沿用旧版配色 / 置顶 / 窗口位置配置。"""
        for path in legacy_config_files():
            try:
                if not path.exists():
                    continue
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(data, dict):
                    continue
                scheme = data.get("color_scheme")
                scheme = LEGACY_THEME_ALIASES.get(scheme, scheme)
                if scheme in COLOR_SCHEMES:
                    self.config["color_scheme"] = scheme
                if isinstance(data.get("topmost"), bool):
                    self.config["topmost"] = data["topmost"]
                geo = data.get("geometry")
                if isinstance(geo, str) and GEOMETRY_RE.fullmatch(geo):
                    self.config["geometry"] = geo
                layout_version = data.get("layout_version")
                if isinstance(layout_version, int):
                    self.config["layout_version"] = layout_version
                return
            except Exception:
                continue

    def _setup_window(self) -> None:
        # 无边框窗口：去掉原生标题栏（最小化/最大化/关闭与默认图标），使用自绘表头
        self.root.overrideredirect(True)
        if os.name == "nt":
            try:
                self.root.attributes("-toolwindow", True)  # 不在任务栏 / Alt+Tab 显示
            except tk.TclError:
                pass

        geometry = self.config.get("geometry") or f"{self._px(320)}x{self._px(640)}"
        self.root.geometry(geometry)
        self.root.minsize(self._px(270), self._px(400))
        if self.topmost:
            self.root.attributes("-topmost", True)
        self.root.configure(bg=self.colors["border"])
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.root.bind_all("<MouseWheel>", self._on_mousewheel)
        self.root.bind_all("<Button-4>", self._on_mousewheel)
        self.root.bind_all("<Button-5>", self._on_mousewheel)

        # 无边框窗口的边缘拖拽缩放
        self.root.bind("<Button-1>", self._on_root_press, add="+")
        self.root.bind("<B1-Motion>", self._on_root_motion, add="+")
        self.root.bind("<ButtonRelease-1>", self._on_root_release, add="+")
        self.root.bind("<Motion>", self._on_root_hover, add="+")

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-n>", self._focus_entry)
        self.root.bind("<Control-l>", self._focus_entry)
        self.root.bind("<Control-h>", self._shortcut_toggle_history)
        self.root.bind("<Escape>", self._on_escape)

    def _initial_focus(self) -> None:
        if self._closing:
            return
        try:
            self.root.focus_force()
            self.root.lift()
        except tk.TclError:
            pass

    def _shortcut_toggle_history(self, _event=None) -> str:
        self._toggle_history()
        return "break"

    def _focus_entry(self, _event=None) -> str:
        if self._placeholder_active:
            self._on_entry_focus_in()
        self.entry.focus_set()
        self.entry.icursor(tk.END)
        return "break"

    def _on_escape(self, _event=None) -> str:
        try:
            if self.root.focus_get() is self.search_entry and self.search_var.get():
                self.search_var.set("")
                self._on_search_changed()
                return "break"
        except (tk.TclError, KeyError):
            pass
        if self._placeholder_active:
            self.entry.focus_set()
            return "break"
        text = self.entry.get().strip()
        if text:
            self.entry.delete(0, tk.END)
            self.entry.config(fg=self.colors["fg"])
        elif self.show_history:
            self._toggle_history()
        return "break"

    # -- 无边框窗口：拖动 / 缩放 / 最大化 / 托盘 ------------------------

    def _on_header_press(self, event) -> None:
        if self._maximized:
            return
        self._drag_offset = (
            event.x_root - self.root.winfo_x(),
            event.y_root - self.root.winfo_y(),
        )

    def _on_header_motion(self, event) -> None:
        if self._drag_offset is None or self._maximized:
            return
        dx, dy = self._drag_offset
        self.root.geometry(f"+{event.x_root - dx}+{event.y_root - dy}")

    def _on_header_release(self, _event=None) -> None:
        self._drag_offset = None

    def _edges_at(self, x: int, y: int):
        width = self.root.winfo_width()
        height = self.root.winfo_height()
        margin = self._px(6)
        left = x <= margin
        right = x >= width - margin
        top = y <= margin
        bottom = y >= height - margin
        if not (left or right or top or bottom):
            return None
        return left, right, top, bottom

    def _on_root_press(self, event) -> None:
        if self._drag_offset is not None or self._maximized:
            return
        x = event.x_root - self.root.winfo_rootx()
        y = event.y_root - self.root.winfo_rooty()
        edges = self._edges_at(x, y)
        if edges is None:
            return
        self._resize_start = (
            event.x_root, event.y_root,
            self.root.winfo_x(), self.root.winfo_y(),
            self.root.winfo_width(), self.root.winfo_height(),
            edges,
        )

    def _on_root_motion(self, event) -> None:
        if self._resize_start is None:
            return
        sx, sy, x0, y0, w0, h0, (left, right, top, bottom) = self._resize_start
        dx = event.x_root - sx
        dy = event.y_root - sy
        min_w, min_h = self._px(330), self._px(440)
        x, y, w, h = x0, y0, w0, h0
        if right:
            w = max(min_w, w0 + dx)
        if bottom:
            h = max(min_h, h0 + dy)
        if left:
            new_w = max(min_w, w0 - dx)
            x = x0 + (w0 - new_w)
            w = new_w
        if top:
            new_h = max(min_h, h0 - dy)
            y = y0 + (h0 - new_h)
            h = new_h
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _on_root_release(self, _event=None) -> None:
        self._resize_start = None

    def _on_root_hover(self, event) -> None:
        if self._resize_start is not None:
            return
        try:
            x = event.x_root - self.root.winfo_rootx()
            y = event.y_root - self.root.winfo_rooty()
            edges = self._edges_at(x, y)
            if edges is None:
                cursor = ""
            else:
                left, right, top, bottom = edges
                if (left and top) or (right and bottom):
                    cursor = "size_nw_se"
                elif (right and top) or (left and bottom):
                    cursor = "size_ne_sw"
                elif left or right:
                    cursor = "size_we"
                else:
                    cursor = "size_ns"
            if self.root.cget("cursor") != cursor:
                self.root.config(cursor=cursor)
        except tk.TclError:
            pass

    def _work_area(self) -> tuple[int, int, int, int]:
        if os.name == "nt":
            try:
                from ctypes import wintypes
                rect = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(
                    0x0030, 0, ctypes.byref(rect), 0
                ):
                    return (
                        rect.left, rect.top,
                        rect.right - rect.left, rect.bottom - rect.top,
                    )
            except Exception:
                pass
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _toggle_zoom(self) -> None:
        if self._maximized:
            self._maximized = False
            if self._normal_geometry:
                self.root.geometry(self._normal_geometry)
            return
        self._normal_geometry = self.root.geometry()
        x, y, w, h = self._work_area()
        self._maximized = True
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _hide_to_tray(self) -> None:
        if self._tray is not None:
            self.root.withdraw()
        else:
            try:
                self.root.iconify()
            except tk.TclError:
                pass

    def _show_window(self) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
            if self.topmost:
                self.root.attributes("-topmost", True)
            self.root.focus_force()
        except tk.TclError:
            pass

    def _poll_tray(self) -> None:
        if self._closing:
            return
        try:
            while True:
                action = self._tray_queue.get_nowait()
                if action == "show":
                    self._show_window()
                elif action == "quit":
                    self._on_close()
                    return
        except queue.Empty:
            pass
        self._tray_after_id = self.root.after(120, self._poll_tray)

    # -- 界面构建 --------------------------------------------------------

    def _build_ui(self) -> None:
        c = self.colors
        self._light_dots = []
        self.main_frame = tk.Frame(
            self.root, bg=c["bg"], padx=self._px(14), pady=self._px(10)
        )
        self.main_frame.pack(fill=tk.BOTH, expand=True, padx=self._px(1), pady=self._px(1))
        self._build_header()
        self._build_input()
        self._build_toolbar()
        self._build_list()

    def _make_tool_button(self, parent: tk.Widget, text: str, command) -> tk.Button:
        c = self.colors
        btn = tk.Button(
            parent,
            text=text,
            font=(UI_FONT, 9),
            bg=c["bg"],
            fg=c["muted"],
            activebackground=c["bg"],
            activeforeground=c["accent"],
            relief=tk.FLAT,
            bd=0,
            padx=self._px(5),
            pady=self._px(2),
            cursor="hand2",
            command=command,
        )
        btn.bind("<Enter>", lambda e, b=btn: b.config(fg=c["accent"]))
        btn.bind("<Leave>", lambda e, b=btn: b.config(fg=c["muted"]))
        return btn

    def _draw_traffic_lights(self) -> None:
        c = self.colors
        s = self.scale
        lights = tk.Canvas(
            self.header,
            width=self._px(58),
            height=self._px(22),
            bg=c["bg"],
            highlightthickness=0,
            bd=0,
        )
        lights.pack(side=tk.LEFT)
        self._lights = lights
        self._light_dots = []
        specs = (
            ("#FF5F57", "#6B1D18", "×"),
            ("#FEBC2E", "#7A5200", "−"),
            ("#28C840", "#0B5A1E", "+"),
        )
        cy = self._px(11)
        r = self._px(5)
        glyph_font = ("Segoe UI", -max(7, int(round(9 * s))), "bold")
        for x_logical, (fill, glyph_color, glyph) in zip((9, 27, 45), specs):
            cx = self._px(x_logical)
            dot = lights.create_oval(
                cx - r, cy - r, cx + r, cy + r, fill=fill, outline=""
            )
            txt = lights.create_text(
                cx, cy, text=glyph, font=glyph_font,
                fill=glyph_color, state="hidden",
            )
            self._light_dots.append((cx, r, dot, txt))
        lights.bind("<Button-1>", self._on_light_click)
        lights.bind("<Motion>", self._on_light_motion)
        lights.bind("<Leave>", self._on_light_leave)

    def _light_index_at(self, x: int) -> Optional[int]:
        pad = self._px(2)
        for index, (cx, r, _dot, _txt) in enumerate(self._light_dots):
            if cx - r - pad <= x <= cx + r + pad:
                return index
        return None

    def _on_light_click(self, event) -> None:
        index = self._light_index_at(event.x)
        if index == 0:
            self._on_close()
        elif index == 1:
            self._hide_to_tray()
        elif index == 2:
            self._toggle_zoom()

    def _on_light_motion(self, event) -> None:
        index = self._light_index_at(event.x)
        for i, (_cx, _r, _dot, txt) in enumerate(self._light_dots):
            self._lights.itemconfigure(txt, state="normal" if i == index else "hidden")
        self._lights.config(cursor="hand2" if index is not None else "")

    def _on_light_leave(self, _event=None) -> None:
        for _cx, _r, _dot, txt in self._light_dots:
            self._lights.itemconfigure(txt, state="hidden")
        self._lights.config(cursor="")

    def _draw_pin(self, canvas: tk.Canvas, color: str, filled: bool) -> None:
        canvas.delete("all")
        s = self.scale
        lw = max(1, int(round(1.3 * s)))
        fill = color if filled else ""
        # 图钉：圆形钉帽 + 钉身 + 针尖
        canvas.create_oval(3.5 * s, 0.5 * s, 12.5 * s, 9.5 * s,
                           fill=fill, outline=color, width=lw)
        canvas.create_polygon(
            4.8 * s, 8.2 * s, 11.2 * s, 8.2 * s,
            9.8 * s, 13.4 * s, 6.2 * s, 13.4 * s,
            fill=fill, outline=color, width=lw,
        )
        canvas.create_line(8.0 * s, 13.4 * s, 8.0 * s, 18.5 * s,
                           fill=color, width=lw)

    def _refresh_pin_button(self) -> None:
        c = self.colors
        color = c["accent"] if self.topmost else c["muted"]
        self._draw_pin(self._pin_canvas, color, self.topmost)
        self._pin_label.config(fg=color)

    def _build_header(self) -> None:
        c = self.colors
        self.header = tk.Frame(self.main_frame, bg=c["bg"])
        self.header.pack(fill=tk.X, pady=(0, self._px(8)))

        self._draw_traffic_lights()

        # 拖拽区（标题文字已移除，保持表头简洁）
        self._drag_area = tk.Label(self.header, text="", bg=c["bg"], cursor="fleur")
        self._drag_area.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(self._px(4), 0))
        for widget in (self.header, self._drag_area):
            widget.bind("<Button-1>", self._on_header_press)
            widget.bind("<B1-Motion>", self._on_header_motion)
            widget.bind("<ButtonRelease-1>", self._on_header_release)
            widget.bind("<Double-Button-1>", lambda e: self._toggle_zoom())

        btns = tk.Frame(self.header, bg=c["bg"])
        btns.pack(side=tk.RIGHT)

        # 图钉置顶按钮
        self._pin_btn = tk.Frame(btns, bg=c["bg"], cursor="hand2")
        self._pin_btn.pack(side=tk.LEFT, padx=(0, self._px(6)))
        self._pin_canvas = tk.Canvas(
            self._pin_btn,
            width=self._px(16),
            height=self._px(19),
            bg=c["bg"],
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._pin_canvas.pack(side=tk.LEFT)
        self._pin_label = tk.Label(
            self._pin_btn,
            text="置顶",
            font=(UI_FONT, 9),
            bg=c["bg"],
            cursor="hand2",
        )
        self._pin_label.pack(side=tk.LEFT, padx=(self._px(2), 0))
        self._refresh_pin_button()
        for widget in (self._pin_btn, self._pin_canvas, self._pin_label):
            widget.bind("<Button-1>", lambda e: self._toggle_topmost())

        self.history_btn = self._make_tool_button(btns, "历史", self._toggle_history)
        self.history_btn.pack(side=tk.LEFT, padx=self._px(2))

        self._theme_btn = self._make_tool_button(btns, "配色", self._choose_theme)
        self._theme_btn.pack(side=tk.LEFT, padx=self._px(2))

    def _build_input(self) -> None:
        c = self.colors
        self._input_frame = tk.Frame(self.main_frame, bg=c["bg"])
        self._input_frame.pack(fill=tk.X, pady=(0, self._px(8)))
        # grid 布局：输入框列可收缩，搜索与添加按钮列保持固定宽度，窄窗口不被挤压
        self._input_frame.columnconfigure(0, weight=1, minsize=self._px(70))
        self._input_frame.columnconfigure(1, weight=0)
        self._input_frame.columnconfigure(2, weight=0)

        entry_wrap = tk.Frame(
            self._input_frame,
            bg=c["entry_bg"],
            highlightbackground=c["border"],
            highlightcolor=c["accent"],
            highlightthickness=self._px(1),
        )
        entry_wrap.grid(row=0, column=0, sticky="nsew", padx=(0, self._px(6)))

        self.entry = tk.Entry(
            entry_wrap,
            font=(UI_FONT, 11),
            bg=c["entry_bg"],
            fg=c["fg"],
            insertbackground=c["fg"],
            selectbackground=c["accent"],
            selectforeground=c["button_fg"],
            relief=tk.FLAT,
            bd=self._px(4),
            width=1,
        )
        self.entry.pack(fill=tk.BOTH, expand=True)
        self.entry.bind("<Return>", lambda e: self._add_todo())
        self.entry.bind("<FocusIn>", self._on_entry_focus_in)
        self.entry.bind("<FocusOut>", self._on_entry_focus_out)

        # 搜索框（按内容过滤当前列表）
        search_wrap = tk.Frame(
            self._input_frame,
            bg=c["entry_bg"],
            highlightbackground=c["border"],
            highlightthickness=self._px(1),
        )
        search_wrap.grid(row=0, column=1, sticky="nsew", padx=(0, self._px(6)))
        tk.Label(
            search_wrap,
            text="🔍",
            font=(UI_FONT, 8),
            bg=c["entry_bg"],
            fg=c["muted"],
        ).pack(side=tk.LEFT, padx=(self._px(3), 0))
        self.search_var = tk.StringVar(value=self.search_text)
        self.search_entry = tk.Entry(
            search_wrap,
            textvariable=self.search_var,
            font=(UI_FONT, 9),
            width=5,
            bg=c["entry_bg"],
            fg=c["fg"],
            insertbackground=c["fg"],
            selectbackground=c["accent"],
            selectforeground=c["button_fg"],
            relief=tk.FLAT,
            bd=self._px(2),
        )
        self.search_entry.pack(side=tk.LEFT, fill=tk.Y)
        self.search_entry.bind("<KeyRelease>", self._on_search_changed)

        self._placeholder_active = False
        self._show_placeholder()

        add_btn = tk.Button(
            self._input_frame,
            text="添加",
            font=(UI_FONT, 10, "bold"),
            bg=c["button_bg"],
            fg=c["button_fg"],
            activebackground=c["button_hover"],
            activeforeground=c["button_fg"],
            relief=tk.FLAT,
            bd=0,
            padx=self._px(10),
            pady=self._px(4),
            cursor="hand2",
            command=self._add_todo,
        )
        add_btn.grid(row=0, column=2, sticky="nsew")
        add_btn.bind("<Enter>", lambda e, b=add_btn: b.config(bg=c["button_hover"]))
        add_btn.bind("<Leave>", lambda e, b=add_btn: b.config(bg=c["button_bg"]))
        self._add_btn = add_btn

    def _build_toolbar(self) -> None:
        c = self.colors
        bar = tk.Frame(self.main_frame, bg=c["bg"])
        bar.pack(fill=tk.X, pady=(0, self._px(6)))

        self.stats_label = tk.Label(
            bar, text="", font=(UI_FONT, 9), bg=c["bg"], fg=c["muted"]
        )
        self.stats_label.pack(side=tk.LEFT)

        self._clear_btn = tk.Button(
            bar,
            text="清除已完成",
            font=(UI_FONT, 9),
            bg=c["bg"],
            fg=c["muted"],
            activebackground=c["bg"],
            activeforeground=c["accent"],
            disabledforeground=c["border"],
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            command=self._clear_completed,
        )
        self._clear_btn.pack(side=tk.RIGHT)

        self._undo_btn = tk.Button(
            bar,
            text="↩ 撤销",
            font=(UI_FONT, 9),
            bg=c["bg"],
            fg=c["accent"],
            activebackground=c["bg"],
            activeforeground=c["fg"],
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            command=self._undo,
        )

    def _build_list(self) -> None:
        c = self.colors
        container = tk.Frame(self.main_frame, bg=c["bg"])
        container.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(container, bg=c["bg"], highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(
            container, orient=tk.VERTICAL, command=self.canvas.yview
        )
        self.list_frame = tk.Frame(self.canvas, bg=c["bg"])
        self._canvas_window = self.canvas.create_window(
            (0, 0), window=self.list_frame, anchor="nw"
        )
        self.list_frame.bind("<Configure>", self._on_list_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        # 先 pack 滚动条，再让 Canvas 占用剩余空间，否则滚动条会被挤成 1px
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    # -- 事件与渲染 ------------------------------------------------------

    def _on_list_configure(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._canvas_window, width=event.width)

    def _calc_wrap(self) -> int:
        """初始估算换行宽度；实际渲染后由 text_frame 的 <Configure> 精确同步。"""
        try:
            width = self.canvas.winfo_width()
        except tk.TclError:
            width = 0
        if width <= 1:
            width = self._px(380)
        # 预留：复选框 + 图钉 + 删除按钮 + 卡片内边距
        return max(self._px(100), width - self._px(116))

    def _on_mousewheel(self, event) -> None:
        try:
            if getattr(event, "num", None) == 4:
                self.canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                self.canvas.yview_scroll(1, "units")
            else:
                delta = getattr(event, "delta", 0)
                if delta:
                    self.canvas.yview_scroll(-1 if delta > 0 else 1, "units")
        except tk.TclError:
            pass

    def _on_search_changed(self, _event=None) -> None:
        new_text = self.search_var.get().strip().lower()
        if new_text != self.search_text:
            self.search_text = new_text
            self._render(reset_scroll=True)

    # -- 列表渲染 --------------------------------------------------------

    def _filtered_items(self) -> list[TodoItem]:
        source = self.store.completed() if self.show_history else self.store.pending()
        if not self.search_text:
            return source
        return [t for t in source if self.search_text in t.text.lower()]

    def _visible_items(self) -> list[TodoItem]:
        """当前视图过滤后的条目（测试与渲染共用）。"""
        return self._filtered_items()

    def _render(self, reset_scroll: bool = False) -> None:
        if not hasattr(self, "canvas"):
            return
        pos = 0.0
        if not reset_scroll:
            try:
                pos = self.canvas.yview()[0]
            except tk.TclError:
                pos = 0.0

        for widget in self.list_frame.winfo_children():
            widget.destroy()

        pending, done = self.store.counts()
        self.stats_label.config(text=f"待办 {pending} · 已完成 {done}")
        self.history_btn.config(
            text=f"待办 {pending}" if self.show_history else f"历史 {done}"
        )
        self._clear_btn.config(state=tk.NORMAL if done else tk.DISABLED)
        if self._undo_items:
            self._undo_btn.pack(side=tk.RIGHT, padx=(0, self._px(8)))
        else:
            self._undo_btn.pack_forget()

        items = self._filtered_items()

        if not items:
            if self.search_text:
                empty_text = "没有匹配的待办"
            elif self.show_history:
                empty_text = "还没有已完成的待办"
            else:
                empty_text = "还没有待办\n在上方输入内容，按 Enter 添加"
            tk.Label(
                self.list_frame,
                text=empty_text,
                font=(UI_FONT, 10),
                bg=self.colors["bg"],
                fg=self.colors["muted"],
                justify=tk.CENTER,
            ).pack(pady=self._px(60))
        else:
            wrap = self._calc_wrap()
            for item in items:
                self._create_card(item, wrap)

        self.list_frame.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(0.0 if reset_scroll else pos)

    def _create_card(self, item: TodoItem, wrap: int) -> None:
        c = self.colors
        card_bg = c["pin_bg"] if item.pinned else c["card"]
        card_border = c["pin_border"] if item.pinned else c["border"]
        card = tk.Frame(
            self.list_frame,
            bg=card_bg,
            padx=self._px(10),
            pady=self._px(8),
            highlightbackground=card_border,
            highlightthickness=self._px(1),
        )
        card.pack(fill=tk.X, pady=self._px(4), padx=self._px(2))
        content = tk.Frame(card, bg=card_bg)
        content.pack(fill=tk.X)

        check_btn = tk.Button(
            content,
            text="●" if item.completed else "○",
            font=("Segoe UI", 13),
            bg=card_bg,
            fg=c["muted"] if item.completed else c["accent"],
            activebackground=card_bg,
            activeforeground=c["accent"],
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            command=lambda i=item.id: self._toggle_todo(i),
        )
        check_btn.pack(side=tk.LEFT, padx=(0, self._px(6)))

        # 先 pack 右侧按钮，再让文本区域占用剩余宽度，窄窗口下按钮不会被挤掉
        delete_btn = tk.Button(
            content,
            text="×",
            font=("Segoe UI", 12),
            bg=card_bg,
            fg=c["danger"],
            activebackground=card_bg,
            activeforeground=c["danger_hover"],
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            command=lambda i=item.id: self._delete_todo(i),
        )
        delete_btn.pack(side=tk.RIGHT, padx=(self._px(4), 0))
        delete_btn.bind("<Enter>", lambda e, b=delete_btn: b.config(fg=c["danger_hover"]))
        delete_btn.bind("<Leave>", lambda e, b=delete_btn: b.config(fg=c["danger"]))

        if not item.completed:
            pin_color = c["accent"] if item.pinned else c["muted"]
            pin_btn = tk.Canvas(
                content,
                width=self._px(16),
                height=self._px(19),
                bg=card_bg,
                highlightthickness=0,
                bd=0,
                cursor="hand2",
            )
            pin_btn.pack(side=tk.RIGHT, padx=(self._px(4), 0))
            self._draw_pin(pin_btn, pin_color, item.pinned)
            pin_btn.bind("<Button-1>", lambda e, i=item.id: self._toggle_pin(i))

        text_frame = tk.Frame(content, bg=card_bg)
        text_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)

        text_font = (
            (UI_FONT, 10, "overstrike") if item.completed else (UI_FONT, 10)
        )
        label = tk.Label(
            text_frame,
            text=item.text,
            font=text_font,
            bg=card_bg,
            fg=c["muted"] if item.completed else c["fg"],
            wraplength=wrap,
            justify=tk.LEFT,
            anchor=tk.W,
            cursor="xterm",
        )
        label.pack(anchor=tk.W, fill=tk.X)
        label.bind("<Double-Button-1>", lambda e, i=item.id: self._edit_todo(i))

        # 根据文本区域实际宽度精确设置换行，避免文字被右侧图钉/删除按钮遮挡
        def _sync_wrap(event, lbl=label):
            if event.width > 1:
                try:
                    lbl.config(wraplength=max(self._px(60), event.width))
                except tk.TclError:
                    pass

        text_frame.bind("<Configure>", _sync_wrap)

        if item.completed and item.completed_at:
            try:
                time_str = datetime.fromisoformat(item.completed_at).strftime(TIME_FMT)
            except (ValueError, TypeError):
                time_str = str(item.completed_at)[:16]
            tk.Label(
                text_frame,
                text=f"✓ {time_str}",
                font=(UI_FONT, 8),
                bg=card_bg,
                fg=c["muted"],
            ).pack(anchor=tk.W)

    # -- 输入框占位符 ----------------------------------------------------

    def _show_placeholder(self) -> None:
        if self._placeholder_active:
            return
        self.entry.delete(0, tk.END)
        self.entry.insert(0, self._placeholder_text)
        self.entry.config(fg=self.colors["muted"])
        self._placeholder_active = True

    def _on_entry_focus_in(self, _event=None) -> None:
        try:
            if self._placeholder_active:
                self._placeholder_active = False
                self.entry.delete(0, tk.END)
                self.entry.config(fg=self.colors["fg"])
        except tk.TclError:
            pass

    def _on_entry_focus_out(self, _event=None) -> None:
        try:
            if not self._placeholder_active and not self.entry.get().strip():
                self._placeholder_active = False
                self._show_placeholder()
        except tk.TclError:
            pass

    # -- 业务操作 --------------------------------------------------------

    def _add_todo(self) -> None:
        if self._placeholder_active:
            return
        text = self.entry.get().strip()
        if not text:
            return
        self.store.add(text)
        self.entry.delete(0, tk.END)
        self._placeholder_active = False
        self._save()
        self._render(reset_scroll=True)
        self.entry.focus_set()

    def _toggle_todo(self, todo_id: str) -> None:
        if self.store.toggle(todo_id) is None:
            return
        self._save()
        self._render()

    def _delete_todo(self, todo_id: str) -> None:
        item = self.store.delete(todo_id)
        if item is None:
            return
        self._undo_items = [item]
        self._save()
        self._render()

    def _clear_completed(self) -> None:
        removed = [t for t in self.store.todos if t.completed]
        if not removed:
            return
        if not messagebox.askyesno(
            "清除已完成",
            f"确定清除 {len(removed)} 条已完成的待办吗？\n清除后可用「撤销」恢复。",
            parent=self.root,
        ):
            return
        self._undo_items = self.store.clear_completed()
        self._save()
        self._render()

    def _undo(self) -> None:
        if not self._undo_items:
            return
        items, self._undo_items = self._undo_items, []
        if self.store.restore(items):
            self._save()
        self._render()

    def _edit_todo(self, todo_id: str) -> None:
        item = self.store.find(todo_id)
        if item is None:
            return
        new_text = simpledialog.askstring(
            "编辑待办", "修改内容：", initialvalue=item.text, parent=self.root
        )
        if new_text is None:
            return
        if self.store.update_text(todo_id, new_text):
            self._save()
            self._render()

    def _toggle_history(self) -> None:
        self.show_history = not self.show_history
        self._render(reset_scroll=True)

    def _toggle_pin(self, todo_id: str) -> None:
        if self.store.toggle_pin(todo_id) is None:
            return
        self._save()
        self._render()

    def _toggle_topmost(self) -> None:
        self.topmost = not self.topmost
        self.root.attributes("-topmost", self.topmost)
        self.config["topmost"] = self.topmost
        self._refresh_pin_button()
        save_config(self.config_file, self.config)
        if self.topmost:
            self.root.lift()

    # -- 主题 ------------------------------------------------------------

    def _choose_theme(self) -> None:
        picker = tk.Toplevel(self.root)
        picker.withdraw()  # 先隐藏，定位后再显示，避免在主屏闪一下
        picker.title("选择配色")
        picker.transient(self.root)
        picker.resizable(False, False)
        if self.topmost:
            picker.attributes("-topmost", True)
        picker.configure(bg=self.colors["bg"])

        tk.Label(
            picker,
            text="选择配色方案",
            font=(UI_FONT, 12, "bold"),
            bg=self.colors["bg"],
            fg=self.colors["fg"],
        ).pack(pady=(self._px(12), self._px(8)))

        for name, scheme in COLOR_SCHEMES.items():
            is_current = name == self.color_name
            btn = tk.Button(
                picker,
                text=("✓ " if is_current else "   ") + name,
                font=(UI_FONT, 10),
                bg=scheme["bg"],
                fg=scheme["fg"],
                activebackground=scheme["accent"],
                activeforeground=scheme["button_fg"],
                relief=tk.FLAT,
                bd=self._px(1),
                anchor=tk.W,
                padx=self._px(14),
                pady=self._px(6),
                cursor="hand2",
                highlightthickness=self._px(1),
                highlightbackground=scheme["border"],
                command=lambda n=name: self._apply_theme(n, picker),
            )
            btn.pack(fill=tk.X, padx=self._px(14), pady=self._px(3))

        picker.update_idletasks()
        w = max(self._px(240), picker.winfo_reqwidth())
        h = picker.winfo_reqheight()
        x, y = popup_position(
            self.root.winfo_rootx(), self.root.winfo_rooty(),
            self.root.winfo_width(), self.root.winfo_height(),
            w, h,
            self.root.winfo_vrootx(), self.root.winfo_vrooty(),
            self.root.winfo_vrootwidth(), self.root.winfo_vrootheight(),
        )
        picker.geometry(f"{w}x{h}+{x}+{y}")
        picker.deiconify()
        picker.lift()

    def _apply_theme(self, scheme_name: str, picker: Optional[tk.Toplevel] = None) -> None:
        if scheme_name not in COLOR_SCHEMES:
            return
        typed = "" if self._placeholder_active else self.entry.get()
        had_focus = self.root.focus_get() is self.entry
        self.color_name = scheme_name
        self.colors = COLOR_SCHEMES[scheme_name]
        self.config["color_scheme"] = scheme_name
        save_config(self.config_file, self.config)

        if picker is not None:
            picker.destroy()

        self.root.configure(bg=self.colors["border"])
        self.main_frame.destroy()
        self._build_ui()
        if typed:
            self._placeholder_active = False
            self.entry.delete(0, tk.END)
            self.entry.insert(0, typed)
            self.entry.config(fg=self.colors["fg"])
        if had_focus:
            self._on_entry_focus_in()
            self.entry.focus_set()
        self._render(reset_scroll=True)

    # -- 保存与退出 ------------------------------------------------------

    def _save(self) -> None:
        try:
            self.store.save()
            self._save_error_shown = False
        except Exception as exc:
            if not self._save_error_shown:
                self._save_error_shown = True
                messagebox.showerror(
                    "保存失败", f"无法保存待办数据：\n{exc}", parent=self.root
                )

    def _schedule_autosave(self) -> None:
        if not self._closing:
            self._autosave_after_id = self.root.after(AUTOSAVE_MS, self._auto_save)

    def _auto_save(self) -> None:
        if self._closing:
            return
        if self.store.dirty:
            self._save()
        self._schedule_autosave()

    def _show_load_notice(self) -> None:
        try:
            if self._closing:
                return
            if self.store.load_error:
                messagebox.showwarning("数据提示", self.store.load_error, parent=self.root)
            elif self.store.imported_from:
                messagebox.showinfo(
                    "已导入旧数据",
                    f"已从旧版本数据文件导入 {len(self.store.todos)} 条待办：\n"
                    f"{self.store.imported_from}",
                    parent=self.root,
                )
        except tk.TclError:
            pass

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            geo = self._normal_geometry if self._maximized else self.root.geometry()
            if geo and GEOMETRY_RE.fullmatch(geo):
                self.config["geometry"] = geo
        except tk.TclError:
            pass
        self.config["color_scheme"] = self.color_name
        self.config["topmost"] = self.topmost
        self.config["layout_version"] = 2
        save_config(self.config_file, self.config)
        if self.store.dirty:
            self._save()
        for attr in (
            "_focus_after_id", "_notice_after_id", "_autosave_after_id", "_tray_after_id"
        ):
            after_id = getattr(self, attr, None)
            if after_id:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        try:
            self.root.unbind_all("<MouseWheel>")
            self.root.unbind_all("<Button-4>")
            self.root.unbind_all("<Button-5>")
            self.root.destroy()
        except tk.TclError:
            pass
        if self._tray is not None:
            self._tray.stop()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    try:
        app = PinTodoApp()
    except Exception as exc:
        try:
            messagebox.showerror(APP_TITLE, f"启动失败：{exc}")
        except Exception:
            _log_error(f"启动失败：{exc}")
        raise
    app.run()


if __name__ == "__main__":
    main()
