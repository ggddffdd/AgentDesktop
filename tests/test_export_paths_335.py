# -*- coding: utf-8 -*-
"""v4.335.0 判据·P：导出「含完整路径」选项。

P1 export_safe(keep_paths=True)：本机路径原样，密钥仍打码；默认仍全部脱敏。
P2 TaskContainerMixin._export_safe 按 _export_keep_paths 选择；真跑 Markdown 导出两种模式。
P3 ui.py：保存对话框有「含完整路径」选项；选它才开；导出结束（含失败）一定复位。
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

SECRET_PATH = "C:\\Users\\xcuser335\\Documents\\小臭玩AI\\notes\\a.md"


def part_fn():
    print("-- P1 export_safe --")
    import ui_task_container_mixin as TC
    s = "写到 %s，key=%s" % (SECRET_PATH, FAKE_KEY)
    full = TC.export_safe(s, keep_paths=True)
    check("P1 含完整路径：路径原样", SECRET_PATH in full, full)
    check("P1 含完整路径：密钥仍打码", FAKE_KEY not in full, full)
    d = TC.export_safe(s)
    check("P1 默认：路径和密钥都打码", "xcuser335" not in d and FAKE_KEY not in d, d)
    with mock.patch("evidence._mask_secrets", side_effect=RuntimeError("boom")):
        bad = TC.export_safe(s, keep_paths=True)
    check("P1 含完整路径打码出错不导出原文", FAKE_KEY not in bad and "未导出" in bad, bad)


def part_export():
    print("-- P2 真跑导出 --")
    import ui
    import ui_task_container_mixin as TC

    class _F(TC.TaskContainerMixin):
        _md_to_html = ui.ChatWindow._md_to_html

        def _current_skill(self):
            return None
    msgs = [{"role": "user", "content": "写文件"},
            {"role": "tool_log", "name": "write_file", "args": {"path": SECRET_PATH, "content": FAKE_KEY},
             "result": "已写入 3 字符到 " + SECRET_PATH},
            {"role": "assistant", "content": "好了"}]
    sess = types.SimpleNamespace(title="t", messages=msgs, deliverables=[])
    d = tempfile.mkdtemp(prefix="exp335_")
    try:
        f = _F()
        for keep in (False, True):
            f._export_keep_paths = keep
            p = os.path.join(d, "a%d.md" % keep)
            ui.ChatWindow._export_md(f, sess, p)
            with open(p, encoding="utf-8") as fh:
                txt = fh.read()
            if keep:
                check("P2 含完整路径：导出里有完整路径、没有密钥", "xcuser335" in txt and FAKE_KEY not in txt)
            else:
                check("P2 默认：导出里没有路径和密钥", "xcuser335" not in txt and FAKE_KEY not in txt)
        f2 = _F()
        check("P2 没设开关时默认打码", "xcuser335" not in f2._export_safe(SECRET_PATH))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def part_static():
    print("-- P3 对话框接线 --")
    import ast
    with open(os.path.join(ROOT, "ui.py"), encoding="utf-8-sig") as fh:
        src = fh.read()
    fn = next((n for n in ast.walk(ast.parse(src))
               if isinstance(n, ast.FunctionDef) and n.name == "export_session"), None)
    body = ast.get_source_segment(src, fn) if fn else ""
    check("P3 保存对话框有「含完整路径」选项", "（含完整路径）" in body)
    check("P3 按所选类型打开", '"含完整路径" in (sel or "")' in body)
    tr = next((n for n in ast.walk(fn) if isinstance(n, ast.Try)), None) if fn else None
    fin = ast.get_source_segment(src, tr.finalbody[0]) if (tr and tr.finalbody) else ""
    check("P3 导出结束一定复位（finally）", "_export_keep_paths = False" in fin, fin)
    check("P3 ui.py < 10000 行", len(src.splitlines()) < 10000)


if __name__ == "__main__":
    sys.exit(_finish((part_fn, part_export, part_static)))
