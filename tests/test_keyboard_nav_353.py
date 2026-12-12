# -*- coding: utf-8 -*-
"""v4.353.0 判据：M0 规范修真源 + M5 键盘可达性。

M0（规范修真源）：
- B2 主窗口最小尺寸落成 960（M0.3，高度下限 520 保留）。
- B5 DESIGN.md §9 间距改六档 4/8/12/16/20/24、字号改下限 12px 口径、
  顶部有「最后同步」标注；旧五档句 / 旧字号句 / 过期注记已清。

M5（键盘可达性）：
- A1 offscreen 运行时：注册 10 个导航快捷键 + 1 个 Ctrl+K，注册数 == len(nav_buttons)。
- A2 Ctrl+数字触发 _switch_nav(对应下标)；A3 Ctrl+K 聚焦搜索框；
  A4 键位映射严格为 Ctrl+1..9 / Ctrl+0。
- B1/B3/B4 源码锚定：_init_ui 接线行、mixin 方法实现、Esc 清空后焦点返回输入框。
- B6 README 快捷键表收录 Ctrl+K 与 Ctrl+1。
"""
import ast
import os
import re
import sys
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


def _func_seg(src, name):
    fn = next((n for n in ast.walk(ast.parse(src))
               if isinstance(n, ast.FunctionDef) and n.name == name), None)
    return ast.get_source_segment(src, fn) if fn else ""


# ============ A 层：offscreen 运行时行为 ============

def part_runtime():
    print("-- A 层：快捷键注册与触发 --")
    from PySide6.QtWidgets import QApplication, QWidget, QLineEdit
    app = QApplication.instance() or QApplication([])
    import ui_focus_host as H

    class _Win(H.FocusChromeMixin, QWidget):
        pass

    win = _Win()
    win.nav_buttons = [object() for _ in range(10)]
    calls = []
    win._switch_nav = lambda i: calls.append(i)
    win.search_box = mock.Mock(spec=QLineEdit)
    H.FocusChromeMixin._install_keyboard_shortcuts(win)

    scs = getattr(win, "_nav_shortcuts", [])
    check("A1 注册 11 个快捷键（10 导航 + Ctrl+K），导航数 == len(nav_buttons)",
          len(scs) == 11 and len(scs) - 1 == len(win.nav_buttons),
          "实际 %d 个 / nav_buttons %d" % (len(scs), len(win.nav_buttons)))

    if len(scs) >= 3:
        scs[2].activated.emit()
        check("A2 第 3 个快捷键触发 _switch_nav(2)", calls == [2], calls)
    else:
        check("A2 第 3 个快捷键触发 _switch_nav(2)", False, "快捷键不足")

    if len(scs) == 11:
        scs[-1].activated.emit()
        check("A3 Ctrl+K 聚焦搜索框并全选",
              win.search_box.setFocus.called and win.search_box.selectAll.called,
              "setFocus=%s selectAll=%s" % (win.search_box.setFocus.called,
                                            win.search_box.selectAll.called))
        want_keys = ["Ctrl+%d" % ((i + 1) % 10) for i in range(10)] + ["Ctrl+K"]
        got_keys = [sc.key().toString() for sc in scs]
        check("A4 键位映射 Ctrl+1..9/Ctrl+0 + Ctrl+K（顺序 == nav 顺序）",
              got_keys == want_keys, got_keys)
    else:
        check("A3 Ctrl+K 聚焦搜索框并全选", False, "快捷键不足")
        check("A4 键位映射 Ctrl+1..9/Ctrl+0 + Ctrl+K（顺序 == nav 顺序）", False, "快捷键不足")


# ============ B 层：源码锚定 ============

def part_wiring():
    print("-- B1/B3/B4 快捷键源码锚定 --")
    ui_src = _read("ui.py")
    check("B1 _init_ui 尾部接线 self._install_keyboard_shortcuts()（行首锚定）",
          bool(re.search(r"^\s+self\._install_keyboard_shortcuts\(\)", ui_src, re.M)))

    host_src = _read("ui_focus_host.py")
    seg = _func_seg(host_src, "_install_keyboard_shortcuts")
    check("B3a mixin 方法存在且按 nav_buttons 数量注册",
          bool(seg) and "len(self.nav_buttons)" in seg, "seg 缺失或未见 nav_buttons")
    check("B3b Ctrl+数字 + Ctrl+K + WindowShortcut 上下文",
          bool(seg) and "Ctrl+%d" in seg and "Ctrl+K" in seg and "WindowShortcut" in seg,
          (seg or "")[:120])

    ef = _func_seg(ui_src, "eventFilter")
    esc_pos = ef.find("Qt.Key_Escape") if ef else -1
    tail = ef[esc_pos:] if esc_pos >= 0 else ""
    check("B4 Esc 分支清空后焦点返回输入框（setFocus）",
          esc_pos >= 0 and ".setFocus()" in tail, tail[:120])


def part_min_size():
    print("-- B2 主窗口最小尺寸（M0.3）--")
    ui_src = _read("ui.py")
    check("B2a setMinimumSize(960, 520) 行首锚定",
          bool(re.search(r"^\s+self\.setMinimumSize\(960, 520\)", ui_src, re.M)))
    check("B2b 旧 480 下限已清", "setMinimumSize(480" not in ui_src)


def part_design_sync():
    print("-- B5 DESIGN.md §9 修真源 --")
    d = _read("DESIGN.md")
    # 限定 §9 区段（§5.1 本来就有六档字样，全区断言会哑弹）
    m = re.search(r"## 9\. Agent Prompt Guide.*?(?=\n## |\Z)", d, re.S)
    s9 = m.group(0) if m else ""
    check("B5a §9 间距为六档 4/8/12/16/20/24", "4/8/12/16/20/24" in s9)
    check("B5b §9 字号改下限 12px 口径", "不低于 12px" in s9)
    check("B5c §9 顶部有「最后同步」标注", "最后同步" in s9)
    check("B5d 旧五档句已清", "间距只用 4/8/12/16/20px。" not in d)
    check("B5e 旧字号句已清", "字号 11/12/13/15/16px" not in d)
    check("B5f 过期注记已清", "第 2/3 条已过期" not in d)


def part_readme():
    print("-- B6 README 快捷键表 --")
    r = _read("README.md")
    check("B6a 收录 Ctrl+K", "Ctrl+K" in r)
    check("B6b 收录 Ctrl+1（导航直切）", "Ctrl+1" in r)


if __name__ == "__main__":
    sys.exit(_finish((part_runtime, part_wiring, part_min_size,
                      part_design_sync, part_readme)))
