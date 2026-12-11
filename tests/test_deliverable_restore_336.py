# -*- coding: utf-8 -*-
"""v4.336.0 判据·E：右侧交付物卡片的「恢复上一版」。

E1 _deliverable_restore_btn：有备份 → 按钮（文案 / 样式），点了调 _restore_artifact(该文件)；
   没备份 → None；判断出错 → None。
E2 ui.py 的 _dv_make_card 调这个方法，且只在不为 None 时加进按钮行。
E3 _on_deliverable_added：同一文件再次写入不重复登记，但会刷新卡片（第一次写是新建、没有备份，
   第二次覆盖才有备份——不刷新的话按钮永远出不来）。
"""
import ast
import os
import shutil
import sys
import tempfile
import types
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_p = _f = 0


def check(name, cond, detail=""):
    global _p, _f
    if cond:
        _p += 1
        print("  [OK] " + name)
    else:
        _f += 1
        print("  [FAIL] " + name + (("  <- " + str(detail)) if detail else ""))


def _finish(parts):
    for part in parts:
        try:
            part()
        except Exception as e:
            check(part.__name__ + " 运行", False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


def _read(fn):
    with open(os.path.join(ROOT, fn), encoding="utf-8-sig") as fh:
        return fh.read()


def _class_methods(src, cls_name):
    tree = ast.parse(src)
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name), None)
    return {n.name: n for n in (cls.body if cls else []) if isinstance(n, ast.FunctionDef)}, cls



def part_btn():
    print("-- E1 按钮 --")
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance() or QApplication([])
    import ui_focus_host as H

    class _Host(H.FocusChromeMixin):
        def __init__(self, can):
            self.can = can
            self.restored = []

        def _artifact_restorable(self, rel):
            if self.can == "boom":
                raise RuntimeError("boom")
            return self.can

        def _restore_artifact(self, rel):
            self.restored.append(rel)
            return True
    h = _Host(True)
    btn = h._deliverable_restore_btn("notes/a.md", "QPushButton{color:red;}")
    check("E1 有备份 → 按钮", isinstance(btn, QPushButton) and btn.text() == "恢复上一版", btn)
    check("E1 样式套上", btn is not None and "color:red" in btn.styleSheet())
    if btn is not None:
        btn.click()
    check("E1 点了恢复这个文件", h.restored == ["notes/a.md"], h.restored)
    check("E1 没备份 → 不显示", _Host(False)._deliverable_restore_btn("a.md") is None)
    check("E1 判断出错 → 不显示、不崩", _Host("boom")._deliverable_restore_btn("a.md") is None)
    del app


def part_card():
    print("-- E2 卡片接线 --")
    src = _read("ui.py")
    cw, _c = _class_methods(src, "ChatWindow")
    seg = ast.get_source_segment(src, cw["_dv_make_card"]) if "_dv_make_card" in cw else ""
    i_call = seg.find("self._deliverable_restore_btn(rel")
    check("E2 卡片调恢复按钮方法", i_call >= 0)
    tail = seg[i_call:i_call + 260] if i_call >= 0 else ""
    check("E2 只在不为 None 时加进按钮行", "if _rb is not None:" in tail and "chip_row.addWidget(_rb)" in tail, tail)
    check("E2 打开 / 在文件夹显示照旧", "open_btn" in seg and "folder_btn" in seg)


def part_refresh():
    print("-- E3 再次写入刷新卡片 --")
    import ui
    sess = types.SimpleNamespace(deliverables=[])
    win = types.SimpleNamespace(
        store=types.SimpleNamespace(save=lambda: None), refreshed=[], chips=[])
    win._agent_write_session = lambda worker=None: sess
    win._dv_meta_from_rel = lambda rel, kind="": ("2026-12-11", "p")
    win._refresh_deliverables = lambda: win.refreshed.append(1)
    win._append_live_artifact_chip = lambda rel: win.chips.append(rel)
    ui.ChatWindow._on_deliverable_added(win, "notes/a.md", "file", "a.md")
    ui.ChatWindow._on_deliverable_added(win, "notes/a.md", "file", "a.md")
    check("E3 不重复登记", len(sess.deliverables) == 1, sess.deliverables)
    check("E3 再次写入也刷新卡片", len(win.refreshed) == 2, win.refreshed)
    check("E3 芯片不重复追加", win.chips == ["notes/a.md"], win.chips)


if __name__ == "__main__":
    sys.exit(_finish((part_btn, part_card, part_refresh)))
