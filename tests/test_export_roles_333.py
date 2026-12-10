# -*- coding: utf-8 -*-
"""v4.333.0 判据·X：导出对话时署名正确（文件恢复 / 补充 / 任务清单不再署名「助手」）。

X1 export_who 对照表；未知角色署名「系统记录」。
X2 真跑 Markdown / HTML / Word 三种导出：只有真正的助手回答署名「助手」。
"""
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

MSGS = [{"role": "user", "content": "帮我写个文件"},
        {"role": "assistant", "content": "写好了"},
        {"role": "file_event", "content": "已把 a.md 恢复成…"},
        {"role": "task_note", "content": "顺便导出 PDF"},
        {"role": "plan_checklist", "content": "任务清单 · 完成 1/2"},
        {"role": "weird_role", "content": "未知"}]


def part_map():
    print("-- X1 对照表 --")
    import ui_task_container_mixin as TC
    got = [TC.export_who(m) for m in MSGS]
    check("X1 各角色署名", got == ["你", "助手", "系统记录", "补充说明", "任务清单", "系统记录"], got)
    check("X1 坏输入不崩", TC.export_who(None) == "系统记录")


def _fake():
    import ui
    import ui_task_container_mixin as TC

    class _F(TC.TaskContainerMixin):
        _md_to_html = ui.ChatWindow._md_to_html

        def _current_skill(self):
            return None
    return ui, _F()


def _sess():
    return types.SimpleNamespace(title="t", messages=[dict(m) for m in MSGS], deliverables=[])


def part_md_html():
    print("-- X2 Markdown / HTML --")
    ui, f = _fake()
    d = tempfile.mkdtemp(prefix="exp333_")
    try:
        p = os.path.join(d, "a.md")
        ui.ChatWindow._export_md(f, _sess(), p)
        with open(p, encoding="utf-8") as fh:
            md = fh.read()
        check("X2 Markdown：只有一条署名助手", md.count("**助手**") == 1, md.count("**助手**"))
        check("X2 Markdown：其它角色署名正确", "**系统记录**" in md and "**补充说明**" in md
              and "**任务清单**" in md, md[:300])
    finally:
        shutil.rmtree(d, ignore_errors=True)
    html = ui.ChatWindow._session_html_body(f, _sess())
    check("X2 HTML：只有一条署名助手", html.count("<div class='role'>助手</div>") == 1,
          html.count("<div class='role'>助手</div>"))
    check("X2 HTML：其它角色署名正确", "<div class='role'>系统记录</div>" in html
          and "<div class='role'>任务清单</div>" in html)


def part_docx():
    print("-- X2 Word --")
    ui, f = _fake()
    from docx import Document
    d = tempfile.mkdtemp(prefix="exp333d_")
    try:
        p = os.path.join(d, "a.docx")
        ui.ChatWindow._export_docx(f, _sess(), p)
        runs = [r.text for para in Document(p).paragraphs for r in para.runs if r.bold]
    finally:
        shutil.rmtree(d, ignore_errors=True)
    check("X2 Word：只有一条署名助手", runs.count("助手：") == 1, runs)
    check("X2 Word：其它角色署名正确", "系统记录：" in runs and "任务清单：" in runs, runs)


if __name__ == "__main__":
    sys.exit(_finish((part_map, part_md_html, part_docx)))
