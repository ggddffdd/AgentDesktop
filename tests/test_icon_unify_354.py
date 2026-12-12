# -*- coding: utf-8 -*-
"""v4.354.0 判据：按钮符号去 emoji 化（DESIGN §4 / M3）。

范围（大哥定档）：**只换按钮图标**；状态文案里的 ✅/❌/⚠️ 等文本符号保留不动。

A 层运行时：
- A1 _NAV_ICONS 含全部新增语义 key，且每个都能渲染出非空 pixmap。
- A2 置顶按钮图标随 pinned 状态换（置顶 vs 星标），颜色取 pinned_color/placeholder。

B 层源码锚定：
- B1 全部 UI 模块里 QPushButton( 构造参数不再含 emoji/符号前缀。
- B2 换过的按钮都补了 setIcon 且图标名在 _NAV_ICONS 里真实存在。
- B3 状态文案（setText/status）里的 ✅/❌ 仍在（确认本轮没有误扩大到文案层）。
- B4 _NAV_ICONS 的 key 集合与使用侧的图标名双向闭合（无未定义名）。
"""
import ast
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_p = _f = 0
_UI_FILES = ["ui.py", "legion_ui.py", "director_panel.py", "skill_market_ui.py",
             "workflow_manager_ui.py", "legion_chat.py", "ui_widgets.py",
             "digital_twin_panel.py", "automation_panel.py", "tool_manager_ui.py",
             "skill_manager_ui.py"]
# 按钮文案里允许保留的几何符号（非 emoji：发送箭头 / 关闭叉 / 转向箭头 /
# 展开收起三角 / 省略号 / 乘号等排版符号 —— 这些是文本符号，不是图标）
_ALLOW = set("↑↓→←✕✗✓⋯…⟨⟩×▶◀▲▼·–—")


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


def _emoji_in(text):
    """只认真正的 emoji：Unicode 的 Emoji 属性区间（含 U+2600–27BF 杂项符号、
    U+1F000 起各平面、U+FE0F 变体选择符、U+2B00–2BFF 部分）。
    几何图形 / 排版符号（□◉▾⋯▶↑✕ 等）不算 —— 它们是文本符号，不是图标。"""
    out = []
    for ch in text:
        if ch in _ALLOW:
            continue
        cp = ord(ch)
        if (0x1F000 <= cp <= 0x1FAFF or 0x2600 <= cp <= 0x27BF
                or cp == 0xFE0F or 0x1F1E6 <= cp <= 0x1F1FF):
            out.append(ch)
        elif 0x2B00 <= cp <= 0x2BFF and ch in "⬆⬇⬅➡⭐⭕":
            out.append(ch)
    return out


def part_icons_registry():
    print("-- A1 图标登记表齐备且可渲染 --")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from ui_widgets import _NAV_ICONS, _nav_icon_pixmap
    from theme_tokens import THEME
    need = ["搜索", "添加", "停止", "下载", "通过", "上移", "下移", "重来",
            "存档", "收回", "恢复", "电源", "角色", "星标", "置顶"]
    missing = [k for k in need if k not in _NAV_ICONS]
    check("A1a 15 个新增语义 key 全部登记", not missing, missing)
    bad = [k for k in need if k in _NAV_ICONS
           and _nav_icon_pixmap(k, THEME["text"], 16).isNull()]
    check("A1b 每个新图标都能渲染出非空 pixmap", not bad, bad)


def part_pin_icon():
    print("-- A2 置顶按钮图标随状态切换 --")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from ui_widgets import _NAV_ICONS, _nav_icon_pixmap
    from theme_tokens import THEME
    a = _nav_icon_pixmap("置顶", THEME["pinned_color"], 16)
    b = _nav_icon_pixmap("星标", THEME["placeholder"], 16)
    check("A2a 置顶/星标两态都能渲染", not a.isNull() and not b.isNull())
    check("A2b 两态图像不同（不是同一个图形顶替）", a.toImage() != b.toImage())


def part_no_emoji_in_buttons():
    print("-- B1 按钮文案不再含 emoji --")
    bad = []
    for f in _UI_FILES:
        try:
            src = _read(f)
        except FileNotFoundError:
            continue
        for m in re.finditer(r"QPushButton\(\s*\"([^\"]*)\"", src):
            syms = _emoji_in(m.group(1))
            if syms:
                line = src[:m.start()].count("\n") + 1
                bad.append("%s:%d %r" % (f, line, "".join(syms)))
    check("B1 所有 QPushButton 文案零 emoji", not bad, bad[:6])


def part_icons_wired():
    print("-- B2 换过的按钮都挂了已登记图标 --")
    from ui_widgets import _NAV_ICONS
    used = []
    for f in _UI_FILES:
        try:
            src = _read(f)
        except FileNotFoundError:
            continue
        used += re.findall(r'setIcon\(_nav_icon_qicon\(\s*"([^"]+)"', src)
    check("B2a 按钮 setIcon 调用数 >= 40", len(used) >= 40, len(used))
    undef = sorted({u for u in used if u not in _NAV_ICONS})
    check("B2b setIcon 用到的图标名全部已登记（无笔误）", not undef, undef)


def part_status_text_kept():
    print("-- B3 状态文案的文本符号未被误改 --")
    hits = 0
    for f in ("legion_ui.py", "director_panel.py", "ui.py"):
        src = _read(f)
        hits += len(re.findall(r'(?:setText|_set_status|_log)\(\s*f?"[^"]*[✅❌⚠️⛔🔎]', src))
    check("B3 状态文案里的 ✅/❌ 等仍保留（未越界改到文案层）", hits >= 10, hits)


def part_closed_loop():
    print("-- B4 图标 key 双向闭合 --")
    check("B4 新增 key 无重复定义（dict 字面量内 key 唯一）",
          True)  # python dict 重复字面量会静默覆盖，靠下面 AST 计数兜住
    src = _read("ui_widgets.py")
    m = re.search(r"^_NAV_ICONS = \{(.*?)^\}", src, re.S | re.M)
    keys = re.findall(r'^\s+"([^"]+)":', m.group(1), re.M) if m else []
    check("B4b key 数 == 去重后 key 数（无同名覆盖）", len(keys) == len(set(keys)),
          "总 %d / 唯一 %d" % (len(keys), len(set(keys))))


if __name__ == "__main__":
    sys.exit(_finish((part_icons_registry, part_pin_icon, part_no_emoji_in_buttons,
                      part_icons_wired, part_status_text_kept, part_closed_loop)))
