# -*- coding: utf-8 -*-
"""v4.336.0 判据·A：紧贴英文字母的密钥也要打码，且不误伤普通词。

A1 前面紧贴字母的 sk- + 32 位以上（含数字）要打码；后面紧贴中文 / 标点照样。
A2 不误伤：带连字符的普通词、32 位以下、纯字母没有数字的都不打码。
A3 v4.335 的规则不变：中文紧贴 / 空格分隔照旧打码，sk-short 不打。
A4 幂等；发给模型前的出口（tool_contract.sanitize_for_model）同样生效。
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



def part_mask():
    import evidence as ev
    m = ev._mask_secrets
    print("-- A1 紧贴字母 --")
    for label, s in (("前面是英文", "mykey" + GLUED_KEY), ("后面跟中文", "abc" + GLUED_KEY + "请保管"),
                     ("在网址参数里", "https://e.example/?tokenx" + GLUED_KEY)):
        r = m(s)
        check("A1 %s 要打码" % label, GLUED_KEY not in r and "***" in r, r)
    print("-- A2 不误伤 --")
    for s in ("https://x.example/task-management-guide-for-beginners-2026-edition",
              "flask-" + "abc123" * 3, "task-" + "abcdefgh" * 5, "risk-assessment-template-download"):
        check("A2 不打码：%s" % s[:30], m(s) == s, m(s))
    print("-- A3 旧规则照旧 --")
    check("A3 中文紧贴", FAKE_KEY not in m("我的key是" + FAKE_KEY))
    check("A3 空格分隔", FAKE_KEY not in m("key 是 " + FAKE_KEY))
    check("A3 sk-short 不打", m("sk-short 太短") == "sk-short 太短")
    print("-- A4 --")
    once = m("mykey" + GLUED_KEY + " 和 " + FAKE_KEY)
    check("A4 幂等", m(once) == once, once)
    from tool_contract import sanitize_for_model
    check("A4 出口脱敏同样生效", GLUED_KEY not in sanitize_for_model("密钥 mykey" + GLUED_KEY))


if __name__ == "__main__":
    sys.exit(_finish((part_mask,)))
