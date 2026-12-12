# -*- coding: utf-8 -*-
"""v4.355.0 判据：欢迎卡 hover 收敛（收尾体检版）。

背景：欢迎卡 hover 原来同时改「边框色 + 背景色」——两个属性一起跳，
观感是整张卡忽然变色（闪烁感）。改为只改边框色，渐变动量为一半。
本判据锁住这个决定，防止后来者把背景变化加回去。

A 层运行时：
- A1 卡片 hover 段不含 background（只改边框）
- A2 hover 后的 border-color 是 accent（有反馈，不是干脆没 hover）
- A3 常态写了 background（卡片底色仍在）
- A4 QSS 引用的 THEME 键全部存在（防静默降级）

B 层源码锚定：
- B1 欢迎卡 QSS 的 `:hover` 段不含 background
- B2 欢迎卡 QSS 同时写了常态 background 与 border（结构完整）
- B3 没有为这个改动引入 QPropertyAnimation / QVariantAnimation（守住 §11.7-B 决策）
"""
import ast
import os
import re
import sys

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


def _welcome_card_qss(src):
    """截取欢迎页卡片那段 card.setStyleSheet(...) 的完整实参。

    坑：不能写 `\\(\\s*(.*?)\\)` —— f-string 实参里每行都有 `{THEME['x']}`，
    非贪婪会在**第一个** `)` 处收尾，只截到第一句，`:hover` 段根本没进采样，
    判据就变成「对空串断言不含 background」的假绿。改成按括号配对走到匹配右括号。
    """
    i = src.find("card_data = [")
    if i < 0:
        return ""
    j = src.find("card.setStyleSheet(", i)
    if j < 0:
        return ""
    k = src.index("(", j)
    depth = 0
    for n in range(k, len(src)):
        c = src[n]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return src[k + 1:n]
    return ""


# ============ A 层：offscreen 实测 ============

def part_runtime():
    print("-- A 层：hover 只改边框 --")
    src = _read("ui.py")
    qss = _welcome_card_qss(src)

    # 实参是 f-string，先按源码里的 THEME 键取真值再解析 —— 项目禁止裸 hex，
    # 所以判据也必须认 `{THEME['card']}` 这种取值形式，不能只认 `#RRGGBB`。
    from ui import THEME
    resolved = re.sub(r"\{THEME\[['\"]([a-z_0-9]+)['\"]\]\}",
                      lambda m: str(THEME.get(m.group(1), "<无此键:%s>" % m.group(1))),
                      qss)

    base = re.search(r"QPushButton\{([^}]*)\}", resolved)
    base_body = base.group(1) if base else ""
    hover = re.search(r"QPushButton:hover\{([^}]*)\}", resolved)
    hover_body = hover.group(1) if hover else ""

    check("A1 hover 段不含 background（只改边框）",
          bool(hover_body) and "background" not in hover_body, hover_body)
    check("A2 hover 段有 border-color 反馈", "border-color" in hover_body, hover_body)
    check("A3 常态底色取 THEME['card']（不是任意 background 字样）",
          "background:" + str(THEME.get("card")) in base_body
          and "background:" + str(THEME.get("bg")) not in base_body,
          base_body)
    # A4：THEME 键必须真实存在，防止写成不存在的键后视觉静默降级
    check("A4 QSS 引用的 THEME 键全部存在", "<无此键:" not in resolved,
          [s for s in re.findall(r"<无此键:[^>]*>", resolved)])


def part_source():
    print("-- B 层：源码锚定 --")
    src = _read("ui.py")
    qss = _welcome_card_qss(src)
    check("B1 截到了欢迎卡 QSS 段", bool(qss) and "QPushButton:hover" in qss, qss[:80])
    check("B2 常态同时有 background 与 border", "background" in qss and "border:" in qss,
          qss[:120])
    # 守住 §11.7-B：项目不引入 QPropertyAnimation / QVariantAnimation
    bad = []
    for f in ("ui.py", "ui_widgets.py", "empty_state.py"):
        s = _read(f)
        if "QPropertyAnimation" in s or "QVariantAnimation" in s:
            bad.append(f)
    check("B3 未引入 QPropertyAnimation / QVariantAnimation（守 §11.7-B 决策）",
          not bad, bad)


if __name__ == "__main__":
    sys.exit(_finish((part_runtime, part_source)))
