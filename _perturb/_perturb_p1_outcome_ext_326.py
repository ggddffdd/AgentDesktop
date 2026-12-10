# -*- coding: utf-8 -*-
"""v4.326.0 扰动：browser_read / db_* / legion_* 结构化成败。

逐条改坏源码，tests/test_p1_outcome_ext_326.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
UM = os.path.join(ROOT, "ui_msg.py")
TC = os.path.join(ROOT, "tool_contract.py")
TL = os.path.join(ROOT, "tools.py")
JUDGE = os.path.join(ROOT, "tests", "test_p1_outcome_ext_326.py")

CASES = [
    ('W1 board 成功退回三元组', TL,
     'return _read_like_result("\\n".join(lines), True, "LEGION_BOARD")',
     'return ("\\n".join(lines), [], None)  # 扰动'),
    ('W2 board 缺参判成功', TL,
     '"或从执行日志里找 project_id。", False, "LEGION_BOARD")',
     '"或从执行日志里找 project_id。", True, "LEGION_BOARD")  # 扰动'),
    ('W3 get_output 成功退回三元组', TL,
     'return _read_like_result("\\n\\n---\\n\\n".join(parts), True, "LEGION_NO_DATA")',
     'return ("\\n\\n---\\n\\n".join(parts), [], None)  # 扰动'),
    ('W4 get_output 没匹配判成功', TL,
     'f"现有成员：{avail}", False, "LEGION_NO_DATA")',
     'f"现有成员：{avail}", True, "LEGION_NO_DATA")  # 扰动'),
    ('W5 read_log 成功退回三元组', TL,
     'return _read_like_result(head + "\\n".join(tail), True, "LEGION_NO_DATA")',
     'return (head + "\\n".join(tail), [], None)  # 扰动'),
    ('W6 report_issue 被拒判成功', TL,
     'return _read_like_result(f"{msg}\\n（可选 kind：{kinds}）", False, "ISSUE_NOT_RECORDED")',
     'return _read_like_result(f"{msg}\\n（可选 kind：{kinds}）", True, "ISSUE_NOT_RECORDED")  # 扰动'),
    ('W7 kind 不合法判成功', TL,
     'for k, v in asset_store.KIND_LABELS.items()), False, "ASSET_QUERY")',
     'for k, v in asset_store.KIND_LABELS.items()), True, "ASSET_QUERY")  # 扰动'),
    ('W8 db 一律判成功', TL,
     '    if isinstance(obj, dict):\n        return obj.get("status") == "success"\n',
     '    if isinstance(obj, dict):\n        return True  # 扰动\n'),
    ('W9 db_query 退回三元组', TL,
     '    return _read_like_result(_msg, _db_outcome(rows), "DB_QUERY_FAILED")\n',
     '    return (_msg, [], None)  # 扰动\n'),
    ('W10 browser_read 覆盖不注册', TL,
     '    TOOL_REGISTRY["browser_read"] = {"handler": _h_browser_read, "dangerous": True}\n',
     '    pass  # 扰动：不覆盖\n'),
    ('W11 browser_read 一律成功', TL,
     '    _ok = isinstance(_msg, str) and _msg.startswith(_BROWSER_READ_OK_HEAD)\n',
     '    _ok = True  # 扰动\n'),
    ('W12 list_outputs 无产出判成功', TL,
     'f"可能本波还没跑完，或成员全部失败 —— 用 legion_read_log 查执行过程。", False, "LEGION_NO_DATA")',
     'f"可能本波还没跑完，或成员全部失败 —— 用 legion_read_log 查执行过程。", True, "LEGION_NO_DATA")  # 扰动'),
]


def run_judge():
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("PYTHONUTF8", "1")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    p = subprocess.run([PY, JUDGE], capture_output=True, text=True, cwd=ROOT, env=env,
                       encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    files = [TL]
    G.arm(files)
    snaps = {}
    for fp in files:
        with open(fp, "r", encoding="utf-8", newline="") as f:
            snaps[fp] = f.read()
    total = hits = 0
    try:
        rc0, out0 = run_judge()
        if rc0 != 0:
            print("基线判据不绿，先修判据/实现再跑扰动：\n" + out0[:1500])
            print("PERTURB PASS=0 FAIL=%d" % len(CASES))
            sys.exit(1)
        for name, fp, old, new in CASES:
            total += 1
            src = snaps[fp]
            crlf = "\r\n" in src
            o = old.replace("\n", "\r\n") if crlf else old
            n = new.replace("\n", "\r\n") if crlf else new
            if o not in src:
                print("SKIP %s: old 串未命中（可能已改）" % name)
                continue
            assert src.count(o) == 1, "old 串在 %s 非唯一" % os.path.basename(fp)
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src.replace(o, n, 1))
            rc, out = run_judge()
            if rc != 0 and "FAIL" in out:
                hits += 1
                print("HIT  %s" % name)
            else:
                print("MISS %s（哑弹！判据未翻红）" % name)
                print("---- judge output ----\n" + out[:1500])
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src)
    finally:
        for fp, src in snaps.items():
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src)
    print("PERTURB PASS=%d FAIL=%d" % (hits, total - hits))
    sys.exit(0 if hits == total else 1)


if __name__ == "__main__":
    main()
