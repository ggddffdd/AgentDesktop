# -*- coding: utf-8 -*-
"""v4.334.0 判据·R：P1-14 收尾——自动记忆在回答核验之后才提交。

R1 _auto_remember：宿主能在核验后提交（有 _commit_staged_memory）→ 只暂存、不写库；
   宿主没有这个能力 → 照旧当场写。
R2 _commit_remember：hold_reason 为空正常写；非空 → 原本 admit 的也只进待确认区、注明原因。
R3 ChatAuditMixin._commit_staged_memory：本轮有 critical 警示 → 转待确认；只有 info 级 / 警示在上一轮 → 正常写；
   没有暂存 → 不做事；读核验结果出错 → 转待确认（fail-closed）；提交后清空暂存。
R4 ui.py：_on_agent_done 在全部审计之后、清进度之前提交。
全程替换 memory_store / memory_gate，不碰真实记忆库。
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


FACTS = json.dumps([{"topic": "t", "category": "用户偏好与约定", "source": "user",
                     "confidence": 0.9, "content": "用户喜欢简洁回答"}], ensure_ascii=False)
ADMIT = {"decision": "admit", "fact": "用户喜欢简洁回答", "topic": "t", "source": "user",
         "confidence": 0.9, "expires_at": None, "evidence_id": None, "category": "用户偏好与约定"}


class _W(object):
    def __init__(self):
        self.messages = [{"role": "tool", "content": "x", "_seq": 1}]
        self._isolated = False
        self.status = []

    def _emit_status(self, s):
        self.status.append(s)


def _mixin_worker():
    from agent_memory_mixin import AgentMemoryMixin

    class W(AgentMemoryMixin, _W):
        pass
    return W()


class _MW(object):
    def _agent_call(self, msgs, tools, on_delta=None):
        return {"content": FACTS}


class _MWUi(_MW):
    def _commit_staged_memory(self, worker=None):
        return None


def _patches():
    import memory_store
    import memory_gate
    wrote, pend = [], []
    ps = [mock.patch.object(memory_store, "append_memory",
                            side_effect=lambda fact, **kw: wrote.append(fact) or "已写入长期记忆"),
          mock.patch.object(memory_store, "append_pending", side_effect=lambda v: pend.append(dict(v))),
          mock.patch.object(memory_store, "search_memory", return_value=[]),
          mock.patch.object(memory_gate, "admit", return_value=dict(ADMIT)),
          mock.patch.object(memory_gate, "summarize", return_value="记忆：ok")]
    return ps, wrote, pend


def _run(fn):
    ps, wrote, pend = _patches()
    for p in ps:
        p.start()
    try:
        out = fn()
    finally:
        for p in reversed(ps):
            p.stop()
    return out, wrote, pend


def part_stage():
    print("-- R1 暂存 --")
    w = _mixin_worker()
    _o, wrote, pend = _run(lambda: w._auto_remember(_MWUi()))
    staged = getattr(w, "_memory_staged", None)
    check("R1 能事后提交的宿主：只暂存", staged and staged[0].get("decision") == "admit", staged)
    check("R1 暂存时不写库、不进待确认", wrote == [] and pend == [], (wrote, pend))
    w2 = _mixin_worker()
    _o, wrote2, _p2 = _run(lambda: w2._auto_remember(_MW()))
    check("R1 没有事后提交能力：照旧当场写", wrote2 == ["用户喜欢简洁回答"]
          and not getattr(w2, "_memory_staged", None), wrote2)


def part_commit():
    print("-- R2 提交 --")
    w = _mixin_worker()
    _o, wrote, pend = _run(lambda: w._commit_remember([dict(ADMIT)]))
    check("R2 不扣留：正常写", wrote == ["用户喜欢简洁回答"] and pend == [], (wrote, pend))
    _o, wrote, pend = _run(lambda: w._commit_remember([dict(ADMIT)], hold_reason="核验没过"))
    check("R2 扣留：不写库", wrote == [], wrote)
    check("R2 扣留：进待确认区并注明原因", pend and pend[0].get("decision") == "pending"
          and pend[0].get("reason") == "核验没过", pend)


class _Store(object):
    def __init__(self, msgs):
        self.msgs = msgs

    def active(self):
        return types.SimpleNamespace(messages=self.msgs)


class _Rec(object):
    def __init__(self):
        self._memory_staged = [dict(ADMIT)]
        self.calls = []

    def _commit_remember(self, results, hold_reason=""):
        self.calls.append((list(results), hold_reason))


def part_host():
    print("-- R3 界面提交 --")
    from ui_audit_mixin import ChatAuditMixin

    class H(ChatAuditMixin):
        def __init__(self, msgs):
            self.store = _Store(msgs)
    u = {"role": "user", "content": "q"}
    a = {"role": "assistant", "content": "a"}
    crit = {"role": "audit_warn", "content": "疑似编造", "warn_severity": "critical"}
    info = {"role": "audit_warn", "content": "语气偏满", "warn_severity": "info"}
    w = _Rec()
    hold = H([u, a, crit])._commit_staged_memory(w)
    check("R3 本轮有 critical → 转待确认", w.calls and w.calls[0][1] and "1 处" in w.calls[0][1], w.calls)
    check("R3 提交后清空暂存", w._memory_staged is None and bool(hold))
    w = _Rec()
    H([u, a, info])._commit_staged_memory(w)
    check("R3 只有 info 级 → 正常写", w.calls and w.calls[0][1] == "", w.calls)
    w = _Rec()
    H([u, a, crit, {"role": "user", "content": "下一问"}, a])._commit_staged_memory(w)
    check("R3 上一轮的警示不算", w.calls and w.calls[0][1] == "", w.calls)
    w = _Rec()
    w._memory_staged = None
    check("R3 没有暂存 → 不做事", H([u, a])._commit_staged_memory(w) is None and w.calls == [])
    w = _Rec()
    h = H([u, a])
    h._round_critical_warns = lambda: 1 / 0
    h._commit_staged_memory(w)
    check("R3 读核验结果出错 → 转待确认", w.calls and w.calls[0][1], w.calls)


def part_static():
    print("-- R4 接线 --")
    import ast
    with open(os.path.join(ROOT, "ui.py"), encoding="utf-8-sig") as f:
        src = f.read()
    tree = ast.parse(src)
    fn = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_on_agent_done"), None)
    body = ast.get_source_segment(src, fn) if fn else ""
    # v4.343：核验链改为循环 + getattr、记忆提交外移为 finish_audit_memory；
    # 锚点语义不变——核验名字符串在前，提交记忆在后，清进度在最后。
    i_tone = body.find('"_audit_tone_evidence"')
    i_cit = body.find('"_audit_reply_citations"')
    i_mem = body.find("self.finish_audit_memory(")
    i_clr = body.find("self._clear_tool_progress()")
    check("R4 _on_agent_done 提交暂存记忆", i_mem >= 0)
    check("R4 在全部审计之后", i_mem > i_tone >= 0 and i_mem > i_cit >= 0, (i_cit, i_tone, i_mem))
    check("R4 在清进度之前", 0 <= i_mem < i_clr, (i_mem, i_clr))
    check("R4 ui.py < 10000 行", len(src.splitlines()) < 10000)


if __name__ == "__main__":
    sys.exit(_finish((part_stage, part_commit, part_host, part_static)))
