#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PinTodo 的核心逻辑与界面冒烟测试。"""

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pintodo  # noqa: E402
from pintodo import (  # noqa: E402
    TodoItem,
    TodoStore,
    load_config,
    save_config,
)


class TodoItemTests(unittest.TestCase):
    def test_from_dict_accepts_legacy_simple_item_without_completed_at(self):
        # 旧简化版写入的条目没有 completed_at 字段
        item = TodoItem.from_dict(
            {
                "id": "abc",
                "text": "旧数据",
                "completed": False,
                "created_at": "2026-01-01T10:00:00",
            }
        )
        self.assertEqual(item.id, "abc")
        self.assertEqual(item.text, "旧数据")
        self.assertIsNone(item.completed_at)

    def test_from_dict_tolerates_missing_optional_fields(self):
        item = TodoItem.from_dict({"text": "只有文本"})
        self.assertTrue(item.id)
        self.assertFalse(item.completed)
        self.assertTrue(item.created_at)
        self.assertIsNone(item.completed_at)
        self.assertFalse(item.pinned)

    def test_pinned_roundtrip(self):
        item = TodoItem("置顶事项", pinned=True)
        self.assertTrue(item.to_dict()["pinned"])
        self.assertTrue(TodoItem.from_dict(item.to_dict()).pinned)

    def test_from_dict_rejects_invalid_items(self):
        for bad in (None, "text", {}, {"text": "   "}, {"text": 123}):
            with self.assertRaises(ValueError):
                TodoItem.from_dict(bad)

    def test_roundtrip(self):
        item = TodoItem("测试", completed=True, completed_at="2026-01-02T03:04:05")
        restored = TodoItem.from_dict(item.to_dict())
        self.assertEqual(restored.to_dict(), item.to_dict())


class TodoStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.data_file = self.dir / "data.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, path: Path, payload) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def test_save_and_load_new_format_roundtrip(self):
        store = TodoStore(self.data_file)
        store.add("第一条")
        store.add("第二条")
        store.toggle(store.todos[0].id)
        store.save()

        raw = json.loads(self.data_file.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], pintodo.SCHEMA_VERSION)
        self.assertEqual(len(raw["todos"]), 2)

        loaded = TodoStore(self.data_file)
        loaded.load()
        self.assertIsNone(loaded.load_error)
        self.assertEqual(len(loaded.todos), 2)
        self.assertEqual({t.text for t in loaded.todos}, {"第一条", "第二条"})

    def test_load_legacy_plain_list_with_missing_completed_at(self):
        self._write(
            self.data_file,
            [
                {
                    "id": "1",
                    "text": "简化版待办",
                    "completed": False,
                    "created_at": "2026-01-01T00:00:00",
                },
                {
                    "id": "2",
                    "text": "已完成待办",
                    "completed": True,
                    "created_at": "2026-01-01T01:00:00",
                },
            ],
        )
        store = TodoStore(self.data_file)
        store.load()
        self.assertIsNone(store.load_error)
        self.assertEqual(len(store.todos), 2)
        done = store.completed()
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0].text, "已完成待办")

    def test_load_corrupt_file_backs_up_and_does_not_overwrite(self):
        broken = "{not valid json"
        self.data_file.write_text(broken, encoding="utf-8")

        store = TodoStore(self.data_file)
        store.load()

        self.assertEqual(store.todos, [])
        self.assertIsNotNone(store.load_error)
        self.assertFalse(store.dirty)
        self.assertEqual(self.data_file.read_text(encoding="utf-8"), broken)
        corrupt_backups = list(self.dir.glob("data.json.corrupt-*"))
        self.assertEqual(len(corrupt_backups), 1)
        self.assertEqual(corrupt_backups[0].read_text(encoding="utf-8"), broken)

        # 用户真正修改后才写入新数据，损坏文件备份仍在
        store.add("新待办")
        store.save()
        reloaded = TodoStore(self.data_file)
        reloaded.load()
        self.assertEqual([t.text for t in reloaded.todos], ["新待办"])
        self.assertTrue(corrupt_backups[0].exists())

    def test_load_skips_invalid_entries_and_keeps_valid_ones(self):
        self._write(
            self.data_file,
            {
                "version": 2,
                "todos": [
                    {"id": "1", "text": "有效", "completed": False},
                    {"id": "2", "text": "", "completed": False},
                    "bad-entry",
                    {"id": "3", "text": "也有效", "completed": True},
                ],
            },
        )
        store = TodoStore(self.data_file)
        store.load()
        self.assertEqual(len(store.todos), 2)
        self.assertIn("跳过 2 条", store.load_error or "")

    def test_save_creates_backup_of_previous_version(self):
        store = TodoStore(self.data_file)
        store.add("v1")
        store.save()
        first_content = self.data_file.read_text(encoding="utf-8")

        store.add("v2")
        store.save()
        backup = self.data_file.with_name("data.json.bak")
        self.assertTrue(backup.exists())
        self.assertEqual(backup.read_text(encoding="utf-8"), first_content)

    def test_import_legacy_path_when_canonical_missing(self):
        legacy = self.dir / "legacy_todos.json"
        self._write(
            legacy,
            [
                {
                    "id": "old1",
                    "text": "来自旧版",
                    "completed": False,
                    "created_at": "2026-01-01T00:00:00",
                }
            ],
        )
        store = TodoStore(self.data_file)
        store.load(legacy_paths=[legacy, self.dir / "missing.json"])

        self.assertEqual(store.imported_from, legacy)
        self.assertEqual([t.text for t in store.todos], ["来自旧版"])
        self.assertTrue(self.data_file.exists())
        self.assertFalse(store.dirty)

        reloaded = TodoStore(self.data_file)
        reloaded.load(legacy_paths=[legacy])
        self.assertIsNone(reloaded.imported_from)
        self.assertEqual([t.text for t in reloaded.todos], ["来自旧版"])

    def test_add_toggle_delete_restore(self):
        store = TodoStore(self.data_file)
        item = store.add("  测试任务  ")
        self.assertEqual(item.text, "测试任务")
        self.assertTrue(store.dirty)
        self.assertIsNone(store.add("   "))

        toggled = store.toggle(item.id)
        self.assertTrue(toggled.completed)
        self.assertIsNotNone(toggled.completed_at)
        self.assertEqual(store.completed(), [toggled])

        toggled = store.toggle(item.id)
        self.assertFalse(toggled.completed)
        self.assertIsNone(toggled.completed_at)

        removed = store.delete(item.id)
        self.assertEqual(removed.id, item.id)
        self.assertEqual(store.todos, [])
        self.assertEqual(store.restore([removed]), 1)
        self.assertEqual(store.restore([removed]), 0)  # 不重复恢复
        self.assertEqual(len(store.todos), 1)

    def test_clear_completed_returns_removed(self):
        store = TodoStore(self.data_file)
        a = store.add("a")
        b = store.add("b")
        store.add("c")
        store.toggle(a.id)
        store.toggle(b.id)

        removed = store.clear_completed()
        self.assertEqual({t.id for t in removed}, {a.id, b.id})
        self.assertEqual([t.text for t in store.pending()], ["c"])

    def test_update_text(self):
        store = TodoStore(self.data_file)
        item = store.add("旧文本")
        self.assertTrue(store.update_text(item.id, "  新文本  "))
        self.assertEqual(item.text, "新文本")
        self.assertFalse(store.update_text(item.id, "   "))
        self.assertFalse(store.update_text("missing", "abc"))

    def test_ordering(self):
        store = TodoStore(self.data_file)
        older = TodoItem("旧", created_at="2026-01-01T00:00:00")
        newer = TodoItem("新", created_at="2026-01-02T00:00:00")
        store.todos = [older, newer]
        self.assertEqual([t.text for t in store.pending()], ["新", "旧"])

    def test_pinned_items_sort_first_and_toggle(self):
        store = TodoStore(self.data_file)
        old = TodoItem("旧的置顶", created_at="2026-01-01T00:00:00")
        mid = TodoItem("普通中间", created_at="2026-01-02T00:00:00")
        new = TodoItem("最新普通", created_at="2026-01-03T00:00:00")
        store.todos = [old, mid, new]
        self.assertEqual(
            [t.text for t in store.pending()], ["最新普通", "普通中间", "旧的置顶"]
        )
        toggled = store.toggle_pin(old.id)
        self.assertTrue(toggled.pinned)
        self.assertEqual(
            [t.text for t in store.pending()], ["旧的置顶", "最新普通", "普通中间"]
        )
        # 完成置顶项后从待办消失，但 pinned 标记保留
        store.toggle(old.id)
        self.assertEqual(
            [t.text for t in store.pending()], ["最新普通", "普通中间"]
        )
        store.toggle(old.id)
        self.assertEqual(store.pending()[0].text, "旧的置顶")
        self.assertFalse(store.toggle_pin(old.id).pinned)
        self.assertEqual(store.pending()[0].text, "最新普通")
        self.assertIsNone(store.toggle_pin("missing"))

        done_a = TodoItem("A", completed=True, completed_at="2026-01-01T00:00:00")
        done_b = TodoItem("B", completed=True, completed_at="2026-01-03T00:00:00")
        store.todos = [done_a, done_b]
        self.assertEqual([t.text for t in store.completed()], ["B", "A"])


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config_file = self.dir / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_when_missing(self):
        cfg = load_config(self.config_file)
        self.assertEqual(cfg["color_scheme"], pintodo.DEFAULT_SCHEME)
        self.assertTrue(cfg["topmost"])
        self.assertEqual(cfg["geometry"], "")
        self.assertEqual(cfg["layout_version"], 2)

    def test_roundtrip_and_validation(self):
        save_config(
            self.config_file,
            {"color_scheme": "雾霾蓝", "topmost": False, "geometry": "400x500+10+20"},
        )
        cfg = load_config(self.config_file)
        self.assertEqual(cfg["color_scheme"], "雾霾蓝")
        self.assertFalse(cfg["topmost"])
        self.assertEqual(cfg["geometry"], "400x500+10+20")

        self.config_file.write_text(
            json.dumps(
                {
                    "color_scheme": "不存在的配色",
                    "topmost": "yes",
                    "geometry": "not-a-geometry",
                }
            ),
            encoding="utf-8",
        )
        cfg = load_config(self.config_file)
        self.assertEqual(cfg["color_scheme"], pintodo.DEFAULT_SCHEME)
        self.assertTrue(cfg["topmost"])
        self.assertEqual(cfg["geometry"], "")

    def test_corrupt_config_falls_back(self):
        self.config_file.write_text("{broken", encoding="utf-8")
        cfg = load_config(self.config_file)
        self.assertEqual(cfg["color_scheme"], pintodo.DEFAULT_SCHEME)

    def test_legacy_theme_names_are_migrated(self):
        self.config_file.write_text(
            json.dumps({"color_scheme": "深空灰"}), encoding="utf-8"
        )
        cfg = load_config(self.config_file)
        self.assertEqual(cfg["color_scheme"], "石墨黑")


class IconAssetTests(unittest.TestCase):
    def test_icon_assets_exist_and_ico_header_valid(self):
        ico = ROOT / "pintodo.ico"
        png = ROOT / "pintodo.png"
        self.assertTrue(ico.exists())
        self.assertGreater(ico.stat().st_size, 2000)
        data = ico.read_bytes()
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind), (0, 1))
        self.assertGreaterEqual(count, 5)  # 多尺寸 ICO
        self.assertTrue(png.exists())
        self.assertEqual(png.read_bytes()[:8], bytes.fromhex("89504e470d0a1a0a"))

    def test_resource_path_finds_icon(self):
        path = pintodo.resource_path("pintodo.ico")
        self.assertIsNotNone(path)
        self.assertTrue(path.exists())


class PopupPositionTests(unittest.TestCase):
    def test_negative_secondary_monitor_is_not_clamped_to_primary(self):
        # 主屏 0..2560，左副屏 -3840..0；父窗口在左副屏上
        x, y = pintodo.popup_position(
            -3500, 800, 640, 1280, 480, 800,
            -3840, 0, 6400, 2734,
        )
        self.assertLess(x, 0)
        self.assertGreaterEqual(x, -3840)
        self.assertLessEqual(x + 480, 0)
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(y + 800, 2734)

    def test_right_secondary_monitor_uses_positive_coordinates(self):
        x, _y = pintodo.popup_position(
            2600, 100, 640, 1280, 480, 800,
            0, 0, 6400, 2734,
        )
        self.assertGreaterEqual(x, 2560)
        self.assertLessEqual(x + 480, 6400)

    def test_position_is_clamped_to_virtual_screen(self):
        x, y = pintodo.popup_position(
            -3800, -500, 640, 1280, 480, 800,
            -3840, 0, 6400, 2734,
        )
        self.assertGreaterEqual(x, -3840)
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(x + 480, 2560)
        self.assertLessEqual(y + 800, 2734)


class AppSmokeTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk

            probe = tk.Tk()
            probe.destroy()
        except Exception as exc:  # 无显示环境时跳过 GUI 测试
            self.skipTest(f"Tk 不可用: {exc}")
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_app_operations(self):
        data_file = self.dir / "data.json"
        config_file = self.dir / "config.json"
        app = pintodo.PinTodoApp(
            data_file=data_file, config_file=config_file, enable_tray=False
        )
        try:
            app.root.update()
            # 默认置顶 + 图钉存在 + 默认细长窗口
            self.assertTrue(app.topmost)
            self.assertGreater(app.root.winfo_height(), app.root.winfo_width() * 1.5)
            # 滚动条必须真实可见（不能因为 pack 顺序被挤成 1px）
            self.assertGreater(app.scrollbar.winfo_width(), 1)
            self.assertGreater(app.canvas.winfo_width(), app.scrollbar.winfo_width())
            # 高 DPI 下头部控件不应超出内容区宽度
            header = app.main_frame.winfo_children()[0]
            self.assertLessEqual(header.winfo_reqwidth(), app.main_frame.winfo_width())

            # 添加
            app._on_entry_focus_in()
            app.entry.insert(0, "买牛奶")
            app._add_todo()
            self.assertEqual([t.text for t in app.store.pending()], ["买牛奶"])
            self.assertTrue(data_file.exists())
            self.assertIn("待办 1", app.stats_label.cget("text"))

            # 完成 -> 进入历史
            todo_id = app.store.todos[0].id
            app._toggle_todo(todo_id)
            self.assertEqual(app.store.counts(), (0, 1))
            self.assertEqual(app._visible_items(), [])

            # 切到历史视图可见
            app._toggle_history()
            self.assertEqual([t.id for t in app._visible_items()], [todo_id])
            app._toggle_history()

            # 删除与撤销
            app._toggle_todo(todo_id)
            app._delete_todo(todo_id)
            self.assertEqual(app.store.todos, [])
            app._undo()
            self.assertEqual(len(app.store.todos), 1)

            # 搜索过滤
            app.store.add("写周报")
            app.search_var.set("周报")
            app._on_search_changed()
            self.assertEqual([t.text for t in app._visible_items()], ["写周报"])
            app.search_var.set("")
            app._on_search_changed()

            # 切换主题
            app._apply_theme("石墨黑")
            self.assertEqual(app.color_name, "石墨黑")
            self.assertEqual(load_config(config_file)["color_scheme"], "石墨黑")

            # 置顶切换
            app._toggle_topmost()
            self.assertFalse(app.topmost)
            self.assertFalse(load_config(config_file)["topmost"])

            # 清除已完成（mock 掉确认框）
            app._toggle_todo(app.store.pending()[0].id)
            with mock.patch.object(pintodo.messagebox, "askyesno", return_value=True):
                app._clear_completed()
            self.assertEqual(app.store.counts(), (1, 0))
            app._undo()
            self.assertEqual(app.store.counts(), (1, 1))
        finally:
            app._on_close()

        # 关闭时已落盘，重新加载数据一致
        store = TodoStore(data_file)
        store.load()
        self.assertEqual(len(store.todos), 2)

    def test_old_config_geometry_migrates_to_slender_default(self):
        data_file = self.dir / "data.json"
        config_file = self.dir / "config.json"
        config_file.write_text(
            json.dumps(
                {
                    "color_scheme": "鼠尾草绿",
                    "topmost": True,
                    "geometry": "659x879+481+456",
                }
            ),
            encoding="utf-8",
        )
        app = pintodo.PinTodoApp(
            data_file=data_file, config_file=config_file, enable_tray=False
        )
        try:
            app.root.update()
            self.assertGreater(app.root.winfo_height(), app.root.winfo_width() * 1.5)
            self.assertEqual(app.config["layout_version"], 2)
        finally:
            app._on_close()
        saved = load_config(config_file)
        self.assertEqual(saved["layout_version"], 2)

    def test_long_text_not_covered_by_pin_button(self):
        data_file = self.dir / "data.json"
        config_file = self.dir / "config.json"
        app = pintodo.PinTodoApp(
            data_file=data_file, config_file=config_file, enable_tray=False
        )
        try:
            app.root.update()
            app._on_entry_focus_in()
            app.entry.insert(
                0,
                "这是一条非常非常长的待办事项内容，用来测试图钉按钮是否会遮挡右侧文字，"
                "再加一些内容确保换行足够长",
            )
            app._add_todo()
            app.root.update()

            card = app.list_frame.winfo_children()[0]
            content = card.winfo_children()[0]
            children = content.winfo_children()
            text_frame = next(w for w in children if w.winfo_class() == "Frame")
            pin_canvas = next(w for w in children if w.winfo_class() == "Canvas")
            label = text_frame.winfo_children()[0]

            # 文本换行宽度不超过文本区域，且图钉按钮位于文本区域右侧不重叠
            self.assertLessEqual(int(label.cget("wraplength")), text_frame.winfo_width())
            self.assertGreaterEqual(
                pin_canvas.winfo_x(),
                text_frame.winfo_x() + text_frame.winfo_width(),
            )

            # 窄窗口下同样不能遮挡
            app.root.geometry(f"{app._px(280)}x{app._px(480)}")
            app.root.update()
            text_frame = next(
                w for w in content.winfo_children() if w.winfo_class() == "Frame"
            )
            pin_canvas = next(
                w for w in content.winfo_children() if w.winfo_class() == "Canvas"
            )
            label = text_frame.winfo_children()[0]
            self.assertLessEqual(int(label.cget("wraplength")), text_frame.winfo_width())
            self.assertGreaterEqual(
                pin_canvas.winfo_x(),
                text_frame.winfo_x() + text_frame.winfo_width(),
            )
        finally:
            app._on_close()

    def test_theme_picker_opens_and_is_viewable(self):
        data_file = self.dir / "data.json"
        config_file = self.dir / "config.json"
        app = pintodo.PinTodoApp(
            data_file=data_file, config_file=config_file, enable_tray=False
        )
        try:
            app._choose_theme()
            app.root.update()
            pickers = [
                w for w in app.root.winfo_children() if w.winfo_class() == "Toplevel"
            ]
            self.assertEqual(len(pickers), 1)
            picker = pickers[0]
            self.assertTrue(picker.winfo_viewable())
            # 弹窗应靠近父窗口所在位置，而不是被拉回屏幕左上角
            self.assertLess(
                abs(picker.winfo_rootx() - app.root.winfo_rootx()),
                app.root.winfo_width() + picker.winfo_width(),
            )
            picker.destroy()
        finally:
            app._on_close()

    def test_item_pinning_and_narrow_layout(self):
        data_file = self.dir / "data.json"
        config_file = self.dir / "config.json"
        app = pintodo.PinTodoApp(
            data_file=data_file, config_file=config_file, enable_tray=False
        )
        try:
            # 缩窄到最小尺寸附近，添加按钮和输入框仍应保留可用宽度
            app.root.geometry(f"{app._px(280)}x{app._px(480)}")
            app.root.update()
            self.assertGreater(app._add_btn.winfo_width(), app._px(24))
            self.assertGreater(app.entry.winfo_width(), app._px(30))
            self.assertGreater(app.search_entry.winfo_width(), app._px(15))

            app._on_entry_focus_in()
            for text in ("普通任务", "重要任务", "另一条"):
                app.entry.insert(0, text)
                app._add_todo()
            by_text = {t.text: t for t in app.store.todos}
            important = by_text["重要任务"]

            app._toggle_pin(important.id)
            self.assertTrue(app.store.find(important.id).pinned)
            self.assertEqual(app.store.pending()[0].text, "重要任务")
            app.root.update()
            self.assertEqual(app._visible_items()[0].text, "重要任务")

            # 置顶标记已落盘
            reloaded = TodoStore(data_file)
            reloaded.load()
            self.assertTrue(reloaded.find(important.id).pinned)

            # 取消置顶后恢复按时间排序
            app._toggle_pin(important.id)
            self.assertFalse(app.store.find(important.id).pinned)
            self.assertEqual(app.store.pending()[0].text, "另一条")
        finally:
            app._on_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
