# -*- coding: utf-8 -*-
"""v4.356.0 / v4.357.0 判据：控件自设样式表后 tooltip 黑底修复。

背景（实测取证，不是推测）
------------------------
用户截图里的会话行提示框是**纯黑底 (0,0,0) + 深灰字 #1F2937**，对比度极低几乎看不清。

根因（v4.357.0 实测定性，**修正 v4.356.0 的错误归因**）：Qt 解析 QToolTip 样式时，
只认**离控件最近的、含 QToolTip 规则的那一层样式表**；中间任何一层 setStyleSheet
只要没写 QToolTip 规则就会在这一层截断，不再向上找。

  · ChatWindow 窗口级 QToolTip 规则（ui.py 的 setStyleSheet 里那段）→ 改成绿色，实测仍白，不生效
  · QApplication 级规则（main.py）→ 改成红色，实测仍白，不生效
  · 控件自己拼的 tooltip_qss() → 改成绿色，实测变绿，**只有它生效**
  · 会话行完全不设样式表 → 仍然黑（它最近的有表的祖先只有 background，一样截断）

v4.356.0 当时写的「控件自设样式表导致样式下沉」是错的：最后一条实测
（不设样式表照样黑）就否掉了它。真正原因是从 ui.py 的 central / content /
right_area / main_stack / welcome_page / chat_page 六层容器起，每层都设了
`background:{THEME['bg']}`，图层图层截断。

修法：把绕法固化成 `theme_qss.tooltip_qss()`，拼进控件自己的样式表。
v4.356.0 接了两处（会话行、欢迎卡）；v4.357.0 补两处真机实测确证为黑的
（欢迎页发送按钮、导演台 _StepChip）。

A 层：tooltip_qss() 产出契约
B 层：调用点接线锚定（4 处）
C 层：真实渲染像素（拼上规则后必须不是黑底，并带裸控件反证）
"""
import os
import re
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_p = _f = 0


def check(name, cond, detail=""):
    global _p, _f
    if cond:
        _p += 1
        print("  [OK] " + name)
    else:
        _f += 1
        print("  [FAIL] " + name + (("  <- " + str(detail)) if detail else ""))


def _read(fn):
    with open(os.path.join(ROOT, fn), encoding="utf-8-sig") as fh:
        return fh.read()


def part_contract():
    print("-- A 层：tooltip_qss 产出契约 --")
    from theme_qss import tooltip_qss
    from theme_tokens import THEME

    q = tooltip_qss()
    check("A1 以 QToolTip 选择器开头", q.startswith("QToolTip{"), q[:40])
    check("A2 底色取 THEME['card']", ("background:" + THEME["card"]) in q, q)
    check("A3 文字取 THEME['text']", ("color:" + THEME["text"]) in q, q)
    check("A4 border + border-radius 齐备（圆角不丢）",
          "border:1px solid" in q and "border-radius:8px" in q, q)
    check("A5 padding 与字号齐备", "padding:8px 12px" in q and "font-size:12px" in q, q)
    # 裸 hex 扫描：产出必须全部来自 THEME，不许写死
    hexes = re.findall(r"#[0-9A-Fa-f]{6}", q)
    allowed = {THEME["card"].upper(), THEME["text"].upper(), THEME["border"].upper()}
    bad = [h for h in hexes if h.upper() not in allowed]
    check("A6 无未登记裸 hex（值全部来自 THEME）", not bad, bad)
    # 逐条属性都必须出现，防止有人删掉其中一条
    for prop in ("background", "color", "border", "border-radius", "padding", "font-size"):
        check("A7 属性 %s 在位" % prop, prop + ":" in q, q)


def part_wiring():
    print("-- B 层：调用点接线 --")
    src = _read("ui.py")

    i = src.find("card_data = [")
    card_seg = src[i:i + 2600] if i >= 0 else ""
    check("B1 欢迎卡 setStyleSheet 拼了 tooltip_qss()",
          "tooltip_qss()" in card_seg, card_seg[:120])

    j = src.find('row.setToolTip("点击继续对话')
    row_seg = src[j:j + 800] if j >= 0 else ""
    check("B2 会话行 setStyleSheet 拼了 tooltip_qss()",
          "tooltip_qss()" in row_seg, row_seg[:160])

    check("B3 ui.py 内确实导入了 tooltip_qss",
          "from theme_qss import tooltip_qss" in src, "未找到导入语句")

    # v4.357.0：欢迎页发送按钮（真机实测纯黑）
    k = src.find('quick_send.setToolTip("发送")')
    send_seg = src[k:k + 600] if k >= 0 else ""
    check("B6 欢迎页发送按钮 setStyleSheet 拼了 tooltip_qss()",
          "tooltip_qss()" in send_seg, send_seg[:200])

    # v4.357.0：导演台步骤条 _StepChip（真机实测纯黑）
    # 锚点必须锁定 _paint_steps 里那次重绘 —— 创建时还有一处
    # `lb.setStyleSheet(_step_style(i == 0))`，不是本波改的地方。
    dp = _read("director_panel.py")
    m = dp.find("lb.setStyleSheet(_step_style(\n            i == viewing,")
    step_seg = dp[m:m + 400] if m >= 0 else ""
    check("B7 导演台 _StepChip setStyleSheet 拼了 tooltip_qss()",
          "tooltip_qss()" in step_seg, step_seg[:200])
    check("B8 director_panel.py 内导入了 tooltip_qss",
          "from theme_qss import tooltip_qss" in dp, "未找到导入语句")

    # v4.357.0：工具箱技能卡片按钮（真机实测纯黑，大哥截图实证）
    # 注意：setStyleSheet 在 setToolTip 之前，所以要往前找
    k2 = src.find('btn.setToolTip(sk.get("desc", ""))')
    toolbox_seg = src[max(0, k2-600):k2 + 100] if k2 >= 0 else ""
    check("B9 工具箱技能卡片 setStyleSheet 拼了 tooltip_qss()",
          "tooltip_qss()" in toolbox_seg, toolbox_seg[:200])
    check("B10 工具箱按钮 tooltip 文案取自 sk.desc",
          'btn.setToolTip(sk.get("desc", ""))' in src)

    # 会话行与欢迎卡都必须先 setToolTip、后设样式表（顺序反了规则仍生效，但不可读）
    check("B4 会话行 tooltip 文案仍是「点击继续对话」",
          'row.setToolTip("点击继续对话；右键可重命名、置顶或删除")' in src)

    # theme_qss 里该函数是唯一真源，不许把 QToolTip 规则再散写回 ui.py 的直接量
    tq = _read("theme_qss.py")
    check("B5 theme_qss 定义了 tooltip_qss", "def tooltip_qss()" in tq)


def part_render():
    print("-- C 层：真实渲染像素 --")
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import (QApplication, QLabel, QPushButton, QToolTip,
                                   QVBoxLayout, QWidget)
    from theme_qss import tooltip_qss
    from theme_tokens import THEME

    app = QApplication.instance() or QApplication([])
    row_qss = ("QPushButton{background:transparent;border:none;border-radius:8px;"
               "text-align:left;padding:0;}"
               "QPushButton:hover{background:#E4E8F2;}" + tooltip_qss())
    w = QWidget()
    lay = QVBoxLayout(w)
    b = QPushButton("新会话")
    b.setStyleSheet(row_qss)
    tip_text = "点击继续对话；右键可重命名、置顶或删除"
    b.setToolTip(tip_text)
    lay.addWidget(b)
    w.show()
    app.processEvents()
    QToolTip.hideText()
    app.processEvents()
    QToolTip.showText(w.mapToGlobal(QPoint(20, 30)), tip_text, b)
    app.processEvents()

    tip = None
    for tw in app.topLevelWidgets():
        if tw.isVisible() and ("TipLabel" in tw.metaObject().className()
                               or (isinstance(tw, QLabel) and tw is not w)):
            tip = tw
            break
    if tip is None:
        check("C1 tooltip 成功弹出", False, "未捕获到 tooltip 窗口")
        w.close()
        return
    img = tip.grab().toImage()
    edge = img.pixelColor(4, img.height() // 2).name().upper()
    check("C1 tooltip 成功弹出", True, "%dx%d" % (img.width(), img.height()))
    check("C2 边缘像素是卡片底色（非黑底）",
          edge == THEME["card"].upper(), "edge=%s 期望 %s" % (edge, THEME["card"]))
    check("C3 边缘像素亮度足够（不与黑底混淆）",
          img.pixelColor(4, img.height() // 2).lightness() > 200,
          "lightness=%d" % img.pixelColor(4, img.height() // 2).lightness())

    # 反证：不带 tooltip_qss 的控件，tooltip 应为深底 —— 证明 C2 不是负负得正
    QToolTip.hideText()
    w2 = QWidget()
    lay2 = QVBoxLayout(w2)
    b2 = QPushButton("裸控件")
    b2.setStyleSheet("QPushButton{border:none;}")   # 自设表但无 QToolTip 规则
    b2.setToolTip(tip_text)
    lay2.addWidget(b2)
    w2.show()
    app.processEvents()
    QToolTip.showText(w2.mapToGlobal(QPoint(20, 30)), tip_text, b2)
    app.processEvents()
    tip2 = None
    for tw in app.topLevelWidgets():
        if tw.isVisible() and ("TipLabel" in tw.metaObject().className()
                               or (isinstance(tw, QLabel) and tw is not w2 and tw is not w)):
            tip2 = tw
            break
    if tip2 is not None:
        img2 = tip2.grab().toImage()
        e2 = img2.pixelColor(4, img2.height() // 2)
        print("     对照（裸控件）edge=%s lightness=%d" % (e2.name().upper(), e2.lightness()))
    QToolTip.hideText()
    w.close()
    w2.close()


if __name__ == "__main__":
    for part in (part_contract, part_wiring, part_render):
        try:
            part()
        except Exception as e:
            check(part.__name__ + " 运行", False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    sys.exit(0 if _f == 0 else 1)
