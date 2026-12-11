# -*- coding: utf-8 -*-
"""v4.336.0 判据·D：ui.py 减压——富格式导出族整块外移到 ui_export_mixin.ChatExportMixin。

D1 新模块定义七个导出方法。
D2 ui.py 的 ChatWindow 不再定义它们（防「搬了又抄回来」两份并存）。
D3 ChatWindow 继承 ChatExportMixin，且 ChatWindow 上取到的就是 mixin 那一份。
D4 入口 export_session 仍在 ui.py，且照旧分派到四种导出。
D5 行为：Markdown / HTML / Word / PDF 真跑一遍都能产出内容。
D6 规模：ui.py < 9900 行（留出 ≥ 100 行余量）。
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

MOVED = ("_export_css", "_md_to_html", "_session_html_body", "_export_md",
         "_export_html", "_export_pdf", "_export_docx")


def part_static():
    print("-- D1 / D2 / D4 / D6 源码 --")
    mx, _c = _class_methods(_read("ui_export_mixin.py"), "ChatExportMixin")
    check("D1 新模块定义七个导出方法", all(m in mx for m in MOVED), sorted(set(MOVED) - set(mx)))
    ui_src = _read("ui.py")
    cw, cls = _class_methods(ui_src, "ChatWindow")
    check("D2 ui.py 的 ChatWindow 不再定义它们", not any(m in cw for m in MOVED),
          [m for m in MOVED if m in cw])
    es = ast.get_source_segment(ui_src, cw["export_session"]) if "export_session" in cw else ""
    check("D4 export_session 仍在 ui.py", bool(es))
    check("D4 照旧分派四种导出", all(("self.%s(session, path)" % m) in es
                                for m in ("_export_md", "_export_html", "_export_pdf", "_export_docx")))
    check("D6 ui.py < 9900 行", len(ui_src.splitlines()) < 9900, len(ui_src.splitlines()))


def part_inherit():
    print("-- D3 继承 --")
    import ui
    import ui_export_mixin as EX
    check("D3 ChatWindow 继承 ChatExportMixin", EX.ChatExportMixin in ui.ChatWindow.__mro__)
    bad = [m for m in MOVED if getattr(ui.ChatWindow, m, None) is not getattr(EX.ChatExportMixin, m)]
    check("D3 取到的就是 mixin 那一份", not bad, bad)


def _host():
    import ui_export_mixin as EX
    import ui_task_container_mixin as TC

    class _H(TC.TaskContainerMixin, EX.ChatExportMixin):
        AUDIT_WARN_BG = "rgba(255,180,0,0.12)"
        AUDIT_WARN_BORDER = "rgba(255,180,0,0.6)"

        def _current_skill(self):
            return None
    return _H()


def _sess():
    return types.SimpleNamespace(title="会话D", deliverables=[], messages=[
        {"role": "user", "content": "问题 USER_D_MARK"},
        {"role": "tool_log", "name": "write_file", "args": {"path": "a.md"}, "result": "已写入 3 字符"},
        {"role": "audit_warn", "content": "核验 WARN_D_MARK", "warn_severity": "critical"},
        {"role": "assistant", "content": "**回答** ASSIST_D_MARK"}])


def part_behavior():
    print("-- D5 真跑导出 --")
    h = _host()
    d = tempfile.mkdtemp(prefix="exp336_")
    try:
        p = os.path.join(d, "a.md")
        h._export_md(_sess(), p)
        with open(p, encoding="utf-8") as fh:
            md = fh.read()
        check("D5 Markdown", all(k in md for k in ("USER_D_MARK", "ASSIST_D_MARK", "WARN_D_MARK", "write_file")))
        p = os.path.join(d, "a.html")
        h._export_html(_sess(), p)
        with open(p, encoding="utf-8") as fh:
            html = fh.read()
        check("D5 HTML（含样式与加粗）", "<style>" in html and "<b>回答</b>" in html and "ASSIST_D_MARK" in html)
        from docx import Document
        p = os.path.join(d, "a.docx")
        h._export_docx(_sess(), p)
        txt = "\n".join(x.text for x in Document(p).paragraphs)
        check("D5 Word", "USER_D_MARK" in txt and "ASSIST_D_MARK" in txt)
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        p = os.path.join(d, "a.pdf")
        h._export_pdf(_sess(), p)
        check("D5 PDF", os.path.isfile(p) and os.path.getsize(p) > 0)
        del app
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(_finish((part_static, part_inherit, part_behavior)))
