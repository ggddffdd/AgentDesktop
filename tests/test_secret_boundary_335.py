# -*- coding: utf-8 -*-
"""v4.335.0 判据·K：密钥规则的边界（中文紧贴不漏、task-… 不误拦）。

K1 evidence._mask_secrets：sk- / Bearer / JWT 紧贴中文也要打码；task-… 这类普通词不打码；幂等。
K2 risk._EGRESS_SECRET_RE（外泄判定）：普通网址 / 搜索词里的 task-… 不再被当成密钥要确认；
   真密钥（含中文紧贴）照样拦。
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

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N"


def part_mask():
    print("-- K1 证据 / 出口打码 --")
    import evidence as ev
    m = ev._mask_secrets
    for label, s, secret in (("sk- 紧贴中文", "我的key是" + FAKE_KEY, FAKE_KEY),
                             ("Bearer 紧贴中文", "令牌是Bearer abcdef1234567890abcd", "abcdef1234567890abcd"),
                             ("JWT 前后都是中文", "令牌" + JWT + "请保管", JWT)):
        r = m(s)
        check("K1 %s 要打码" % label, secret not in r and "***" in r, r)
    for s in ("https://x.example/task-management-guide-for-beginners",
              "python async task-scheduling-best-practices", "risk-assessment-template-download"):
        check("K1 普通词不打码：%s" % s[:28], m(s) == s, m(s))
    check("K1 空格分隔照旧打码", FAKE_KEY not in m("key 是 " + FAKE_KEY))
    once = m("我的key是" + FAKE_KEY + "，令牌是Bearer abcdef1234567890abcd")
    check("K1 幂等", m(once) == once, once)


def part_egress():
    print("-- K2 外泄判定 --")
    import risk
    for url in ("https://www.example.com/blog/task-management-guide-for-beginners",
                "https://docs.example.com/desk-booking-system-overview-2026"):
        check("K2 普通网址不拦：%s" % url[-30:], risk.egress_payload_reason(url) == "",
              risk.egress_payload_reason(url))
    q = "python async task-scheduling-best-practices"
    check("K2 普通搜索词不拦", risk.egress_query_reason(q) == "", risk.egress_query_reason(q))
    check("K2 网址里的真密钥照样拦", bool(risk.egress_payload_reason("https://e.example/x?k=" + FAKE_KEY)))
    check("K2 中文紧贴的密钥照样拦", bool(risk.egress_query_reason("我的key是" + FAKE_KEY)))


if __name__ == "__main__":
    sys.exit(_finish((part_mask, part_egress)))
