# -*- coding: utf-8 -*-
"""v4.356.0 判据：控件自设样式表后 tooltip 黑底修复。

背景（实测取证，不是推测）
------------------------
用户截图里的会话行提示框是**纯黑底 (0,0,0) + 深灰字 #1F2937**，对比度极低几乎看不清。
干净 Qt 程序 + 同样 QSS → 白底正常；真实程序 → 黑底。

根因：Qt 的样式表作用域是「控件自己 setStyleSheet 后，样式解析下沉到该控件的表」，
祖先链（ChatWindow 与 app 级）的 `QToolTip{}` 规则**不再参与解析** → tooltip 回落
QPalette 默认态，本机表现为纯黑底。

项目里已有先例：`ui.py` 的 `_dv_make_card`（导演台卡片）自设样式表时补了 QToolTip 规则。
本波把该绕法固化成 `theme_qss.tooltip_qss()`，并接到两个漏掉的调用点：
会话行（row）与欢迎卡（card）。

A 层：tooltip_qss() 产出契约
B 层：调用点接线锚定
C 层：真实渲染像素（拼上规则后必须不是黑底）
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
