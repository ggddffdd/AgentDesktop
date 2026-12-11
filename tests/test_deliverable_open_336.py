# -*- coding: utf-8 -*-
"""v4.336.0 判据·C：右侧交付物卡片整体点击与「打开」按钮用同一套找文件规则。

C1 _on_deliverable_open 交给 _open_artifact(rel, reveal=False)。
C2 源码里不再按 APP_DIR 拼路径。
C3 行为：相对路径只在工作区里存在时，点卡片也能打开（真走 _open_artifact 的查找）。
"""
import ast
import json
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
# 假密钥在运行时拼出来，源码里没有连续的 sk-+32 位，不触发仓库密钥扫描
GLUED_KEY = "sk-" + "a1b2c3d4" * 4
FAKE_KEY = "sk-abcdefghijklmnop12"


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



def part_delegate():
    print("-- C1 交给 _open_artifact --")
    import ui
    calls = []
    win = types.SimpleNamespace(_open_artifact=lambda rel, reveal=False: calls.append((rel, reveal)))
    ui.ChatWindow._on_deliverable_open(win, "notes/a.md")
    check("C1 交给 _open_artifact、不在文件夹里显示", calls == [("notes/a.md", False)], calls)
    print("-- C2 源码 --")
    src = _read("ui.py")
    fn = next((n for n in ast.walk(ast.parse(src))
               if isinstance(n, ast.FunctionDef) and n.name == "_on_deliverable_open"), None)
    seg = ast.get_source_segment(src, fn) if fn else ""
    check("C2 不再按 APP_DIR 拼路径", seg and "APP_DIR" not in seg, seg)


def part_real():
    print("-- C3 真走查找 --")
    import ui
    import ui_focus_host as H
    d = tempfile.mkdtemp(prefix="dvopen336_")
    try:
        ws, app = os.path.join(d, "ws"), os.path.join(d, "app")
        os.makedirs(os.path.join(ws, "notes"))
        os.makedirs(app)
        target = os.path.join(ws, "notes", "a.md")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("x")
        opened = []

        class _Win(H.FocusChromeMixin):
            status_label = types.SimpleNamespace(setText=lambda t: opened.append(("status", t)))

            def _artifact_roots(self):
                return [os.path.join(d, "products"), ws, app]
        with mock.patch.object(H.QDesktopServices, "openUrl",
                               side_effect=lambda u: opened.append(("open", u.toLocalFile()))):
            ui.ChatWindow._on_deliverable_open(_Win(), os.path.join("notes", "a.md"))
        got = [x for x in opened if x[0] == "open"]
        check("C3 工作区里的相对路径能打开",
              got and os.path.normcase(os.path.abspath(got[0][1])) == os.path.normcase(target), opened)
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(_finish((part_delegate, part_real)))
