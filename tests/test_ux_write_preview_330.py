# -*- coding: utf-8 -*-
"""v4.330.0 判据：写文件确认框预览 + 覆盖前自动备份 + 确认框按纯文本 / 可滚动显示。

W1 tools.write_file_preview：新建给开头几行；覆盖给差异与 +/- 行数；内容相同 / 清空 /
   大幅缩短 / 目标是文件夹 / 原文件不是文本 各有说明；差异截到上限；受保护文件不读原内容。
W2 AgentWorker._build_confirm_detail("write_file", …) 用预览，且仍不带「影响范围」（IS2 不破）。
W3 tools.tool_write_file 覆盖前备份原内容（不是新内容），回执写明备份位置；新建不备份；
   只保留最近 WRITE_BACKUP_KEEP 份。
W4 ui_widgets.ConfirmDialog：条目按纯文本显示、放在限高滚动区里。
全部在临时目录里跑（替换 tools.WORKSPACE_DIR），不碰真实工作区。
"""
import ast
import os
import shutil
import sys
import tempfile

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


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _r(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


OLD30 = "\n".join("line %d" % i for i in range(30))


def part_preview(T, ws):
    print("-- W1 预览 --")
    wp = T.write_file_preview
    r = wp("new.md", "# 标题\n" + "\n".join("x%d" % i for i in range(20)))
    check("W1 新建：写明新建并给开头", "新建文件" in r and "# 标题" in r and "只显示前" in r, r[:120])
    _w(os.path.join(ws, "a.md"), OLD30)
    r = wp("a.md", OLD30.replace("line 5", "LINE FIVE"))
    check("W1 覆盖：写明覆盖与行数", "覆盖已有文件" in r and "+1 行" in r and "−1 行" in r, r[:160])
    check("W1 覆盖：给出差异行", "-line 5" in r and "+LINE FIVE" in r, r)
    check("W1 内容相同有说明", "完全相同" in wp("a.md", OLD30))
    check("W1 清空有警告", "清空" in wp("a.md", ""))
    check("W1 大幅缩短有警告", "少了一半" in wp("a.md", "只剩一段"))
    r = wp("a.md", "\n".join("new %d" % i for i in range(200)))
    check("W1 差异截到上限并说明还有", "还有" in r and r.count("\n") <= T.WRITE_PREVIEW_MAX_LINES + 12, r.count("\n"))
    os.makedirs(os.path.join(ws, "d"), exist_ok=True)
    check("W1 目标是文件夹有说明", "文件夹" in wp("d", "x"))
    with open(os.path.join(ws, "b.bin"), "wb") as f:
        f.write(b"\x00\x01\x02")
    check("W1 原文件不是文本有说明", "无法比较" in wp("b.bin", "x"))
    # 合成假样本：带 fake 标记走 release_check.SYNTHETIC_MARKERS 官方豁免通道，
    # 既验证「受保护文件不展示原内容」语义，又不触发 pre-commit 密钥误报。
    _w(os.path.join(ws, "config.json"), '{"api_key": "sk-fake-SECRET-PREVIEW-330"}')
    r = wp("config.json", "x")
    check("W1 受保护文件不展示原内容", "受保护" in r and "sk-fake-SECRET" not in r, r)
    check("W1 非字符串内容不崩", isinstance(wp("a.md", None), str))


def part_confirm():
    print("-- W2 确认文案接线 --")
    from agent import AgentWorker
    title, detail = AgentWorker._build_confirm_detail("write_file", {"path": "a.md", "content": "y"})
    check("W2 确认文案用预览（覆盖 + 差异）", "覆盖已有文件" in detail and "改动" in detail, detail[:160])
    check("W2 仍不带「影响范围」（test_impact_scope_220 IS2）", "影响范围" not in detail)
    check("W2 标题不变", title == "确认写入文件", title)


def part_backup(T, ws):
    print("-- W3 覆盖前备份 --")
    p = os.path.join(ws, "keep.md")
    r = T.tool_write_file(ws, "keep.md", "第一版")
    check("W3 新建不备份", r.startswith("已写入") and "备份" not in r, r)
    r = T.tool_write_file(ws, "keep.md", "第二版")
    bdir = os.path.join(ws, T.WRITE_BACKUP_DIRNAME)
    baks = sorted(os.listdir(bdir)) if os.path.isdir(bdir) else []
    check("W3 覆盖后回执写明备份", r.startswith("已写入") and "已备份到" in r, r)
    check("W3 备份的是原内容（不是新内容）", baks and _r(os.path.join(bdir, baks[-1])) == "第一版",
          baks and _r(os.path.join(bdir, baks[-1])))
    check("W3 新内容已写入", _r(p) == "第二版")
    for i in range(T.WRITE_BACKUP_KEEP + 5):
        T.tool_write_file(ws, "keep.md", "v%d" % i)
    n = len(os.listdir(bdir))
    check("W3 只保留最近 %d 份" % T.WRITE_BACKUP_KEEP, n <= T.WRITE_BACKUP_KEEP, n)


def part_dialog():
    print("-- W4 确认框 --")
    with open(os.path.join(ROOT, "ui_widgets.py"), encoding="utf-8-sig") as f:
        s = f.read()
    tree = ast.parse(s)
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ConfirmDialog"), None)
    build = next((n for n in (cls.body if cls else []) if isinstance(n, ast.FunctionDef) and n.name == "_build"), None)
    batch = next((n for n in (cls.body if cls else []) if isinstance(n, ast.FunctionDef) and n.name == "set_batch"), None)

    def calls(fn, obj, meth, arg=None):
        for n in ast.walk(fn or ast.Module(body=[], type_ignores=[])):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == meth
                    and isinstance(n.func.value, ast.Attribute) and n.func.value.attr == obj):
                if arg is None:
                    return True
                if n.args and isinstance(n.args[0], ast.Attribute) and n.args[0].attr == arg:
                    return True
        return False
    check("W4 条目按纯文本显示", calls(build, "_list", "setTextFormat", "PlainText"))
    check("W4 说明按纯文本显示", calls(build, "_detail", "setTextFormat", "PlainText"))
    check("W4 条目放进限高滚动区", calls(build, "_list_box", "setMaximumHeight")
          and calls(build, "_list_box", "setWidget"))
    check("W4 set_batch 控制滚动区显隐", calls(batch, "_list_box", "setVisible"))


def main():
    import tools as T
    ws = tempfile.mkdtemp(prefix="wp330_")
    old = T.WORKSPACE_DIR
    T.WORKSPACE_DIR = ws
    try:
        for part in (lambda: part_preview(T, ws), part_confirm, lambda: part_backup(T, ws)):
            try:
                part()
            except Exception as e:
                check("运行", False, repr(e))
    finally:
        T.WORKSPACE_DIR = old
        shutil.rmtree(ws, ignore_errors=True)
    try:
        part_dialog()
    except Exception as e:
        check("part_dialog 运行", False, repr(e))
    with open(os.path.join(ROOT, "agent.py"), encoding="utf-8-sig") as f:
        check("agent.py 守住 < 2400 行红线", len(f.read().splitlines()) < 2400)
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
