# -*- coding: utf-8 -*-
"""v4.334.0 判据·S：导出对话时，工具记录的参数与结果脱敏。

S1 export_safe：本机绝对路径、sk- 密钥打码；非字符串不崩；脱敏出错时不导出原文。
S2 真跑 Markdown / HTML / Word 三种导出：工具记录里看不到本机路径和密钥，工具名照常；
   用户与助手正文不受影响（只管工具记录）。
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
# 假密钥用 18 位：够触发检测（16+），又低于仓库密钥扫描阈值（20+）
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

SECRET_PATH = "C:\\Users\\xcuser334\\Documents\\小臭玩AI\\notes\\a.md"


def part_fn():
    print("-- S1 export_safe --")
    import ui_task_container_mixin as TC
    s = TC.export_safe("写到 %s，key=%s" % (SECRET_PATH, FAKE_KEY))
    check("S1 本机路径打码", "xcuser334" not in s and "C:\\Users" not in s, s)
    check("S1 密钥打码", FAKE_KEY not in s, s)
    check("S1 非字符串不崩", isinstance(TC.export_safe({"path": SECRET_PATH}), str)
          and "xcuser334" not in TC.export_safe({"path": SECRET_PATH}))
    check("S1 空值返回空串", TC.export_safe(None) == "" and TC.export_safe("") == "")
    with mock.patch("tool_contract.sanitize_for_model", side_effect=RuntimeError("boom")):
        bad = TC.export_safe(SECRET_PATH)
    check("S1 脱敏出错不导出原文", "xcuser334" not in bad and "未导出" in bad, bad)


MSGS = [{"role": "user", "content": "帮我写 USER_BODY_MARK"},
        {"role": "tool_log", "name": "write_file", "args": {"path": SECRET_PATH, "content": FAKE_KEY},
         "result": "已写入 3 字符到 " + SECRET_PATH},
        {"role": "assistant", "content": "写好了 ASSIST_BODY_MARK"}]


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


def _clean(name, text):
    check("S2 %s：没有本机路径" % name, "xcuser334" not in text, text[:300])
    check("S2 %s：没有密钥" % name, FAKE_KEY not in text)
    check("S2 %s：工具名与正文照常" % name, "write_file" in text and "USER_BODY_MARK" in text
          and "ASSIST_BODY_MARK" in text)


def part_exports():
    print("-- S2 三种导出 --")
    ui, f = _fake()
    d = tempfile.mkdtemp(prefix="exp334_")
    try:
        p = os.path.join(d, "a.md")
        ui.ChatWindow._export_md(f, _sess(), p)
        with open(p, encoding="utf-8") as fh:
            _clean("Markdown", fh.read())
        _clean("HTML", ui.ChatWindow._session_html_body(f, _sess()))
        from docx import Document
        p2 = os.path.join(d, "a.docx")
        ui.ChatWindow._export_docx(f, _sess(), p2)
        _clean("Word", "\n".join(x.text for x in Document(p2).paragraphs))
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(_finish((part_fn, part_exports)))
