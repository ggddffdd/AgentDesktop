# -*- coding: utf-8 -*-
"""v4.336.0 判据·F：冻结包冒烟测试登记新模块 ui_export_mixin。

F1 test_frozen_smoke 的 want 列表含 ui_export_mixin（不在 want 里，marks 会整组假红）。
F2 marks 里有 ui_export_mixin 一组，且每个标记在 ui_export_mixin.py 源码里真的存在。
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



def part_static():
    src = _read(os.path.join("tests", "test_frozen_smoke.py"))
    tree = ast.parse(src)
    want, marks = None, None
    for n in ast.walk(tree):
        # want 真正生效的那份写在 _VERIFIER 原始字符串里（子进程核验脚本），
        # 不在本文件的 AST 语句里；先取出这段字符串再解析。
        if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "_VERIFIER" for t in n.targets) \
                and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            vtree = ast.parse(n.value.value)
            for v in ast.walk(vtree):
                if isinstance(v, ast.Assign) \
                        and any(getattr(t, "id", "") == "want" for t in v.targets) \
                        and isinstance(v.value, ast.List):
                    want = [getattr(e, "value", None) for e in v.value.elts]
        if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "marks" for t in n.targets) \
                and isinstance(n.value, ast.Dict):
            marks = {getattr(k, "value", None): v for k, v in zip(n.value.keys, n.value.values)}
    print("-- F1 want --")
    check("F1 want 含 ui_export_mixin", want is not None and "ui_export_mixin" in want)
    print("-- F2 marks --")
    node = (marks or {}).get("ui_export_mixin")
    keys = [getattr(e, "value", None) for e in getattr(node, "elts", [])] if node is not None else []
    check("F2 marks 有 ui_export_mixin 一组", bool(keys), keys)
    try:
        mod_src = _read("ui_export_mixin.py")
    except OSError:
        mod_src = ""
    check("F2 每个标记在新模块源码里真的存在", keys and all(k in mod_src for k in keys),
          [k for k in keys if k not in mod_src])


if __name__ == "__main__":
    sys.exit(_finish((part_static,)))
