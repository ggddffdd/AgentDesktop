# -*- coding: utf-8 -*-
"""v4.336.0 判据·B：审计账本补打码不再按大小跳过，且流式处理。

B1 超过 20MB 的账本也补打码（首尾两条密钥都打掉、行数不变）。
B2 没有要改的行：不建临时文件、不调 os.replace。
B3 源码：逐行读，不出现 readlines() / read() 整本读入；SCRUB_MAX_BYTES 已去掉。
"""
import ast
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
# 假密钥在运行时拼出来，源码里没有连续的 sk-+32 位，不触发仓库密钥扫描
GLUED_KEY = "sk-" + "a1b2c3d4" * 4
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


def _read(fn):
    with open(os.path.join(ROOT, fn), encoding="utf-8-sig") as fh:
        return fh.read()



def _rec(url):
    return json.dumps({"tool": "web_fetch", "args_preview": json.dumps({"url": url}), "rule": "read"},
                      ensure_ascii=False)


def part_big():
    print("-- B1 大账本 --")
    import tool_audit as T
    d = tempfile.mkdtemp(prefix="scrub336_")
    try:
        p = os.path.join(d, T.MAIN_AUDIT_NAME)
        filler = _rec("https://docs.python.org/3/" + "x" * 80) + "\n"
        n_fill = (21 * 1024 * 1024) // len(filler.encode("utf-8")) + 1
        with open(p, "w", encoding="utf-8") as f:
            f.write(_rec("https://e.example/?k=" + FAKE_KEY) + "\n")
            for _ in range(n_fill):
                f.write(filler)
            f.write(_rec("https://e.example/?q=" + FAKE_KEY) + "\n")
        check("B1 账本确实超过 20MB", os.path.getsize(p) > 20 * 1024 * 1024, os.path.getsize(p))
        n = T.scrub_ledger(p)
        check("B1 两条密钥都打掉", n == 2, n)
        with open(p, encoding="utf-8") as f:
            first = f.readline()
            cnt = 1 + sum(1 for _ in f)
        check("B1 首行已打码", FAKE_KEY not in first, first[:120])
        with open(p, encoding="utf-8") as f:
            check("B1 全文已无密钥", FAKE_KEY not in f.read())
        check("B1 行数不变", cnt == n_fill + 2, (cnt, n_fill + 2))
        print("-- B2 干净的账本不动 --")
        with mock.patch.object(T.os, "replace", wraps=os.replace) as rp:
            n2 = T.scrub_ledger(p)
        check("B2 再扫返回 0、不调 os.replace", n2 == 0 and rp.call_count == 0, (n2, rp.call_count))
        check("B2 不留临时文件", not os.path.exists(p + ".scrub.tmp"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def part_src():
    print("-- B3 源码 --")
    src = _read("tool_audit.py")
    tree = ast.parse(src)
    segs = [ast.get_source_segment(src, n) for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name in ("scrub_ledger", "_scrub_iter")]
    body = "\n".join(s for s in segs if s)
    check("B3 两个函数都在", len(segs) == 2)
    check("B3 不整本读入", ".readlines(" not in body and ".read()" not in body)
    check("B3 去掉了大小上限", "SCRUB_MAX_BYTES" not in src)


if __name__ == "__main__":
    sys.exit(_finish((part_big, part_src)))
