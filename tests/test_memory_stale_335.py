# -*- coding: utf-8 -*-
"""v4.335.0 判据·T：超时 / 被新任务取代的那一轮，暂存的自动记忆转待确认，不再丢。

T1 _park_stale_staged_memory：有暂存 → 以「没走完核验」为由提交（全部转待确认）并清空；没有暂存不做事；
   提交出错不崩。
T2 ui.py：_on_agent_done 遇到过期 worker 时先转待确认再返回。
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


ADMIT = {"decision": "admit", "fact": "用户喜欢简洁回答", "topic": "t"}


class _Rec(object):
    def __init__(self, staged=True, boom=False):
        self._memory_staged = [dict(ADMIT)] if staged else None
        self.calls = []
        self.boom = boom

    def _commit_remember(self, results, hold_reason=""):
        if self.boom:
            raise RuntimeError("boom")
        self.calls.append((list(results), hold_reason))


def part_park():
    print("-- T1 过期任务的暂存记忆 --")
    from ui_audit_mixin import ChatAuditMixin

    class H(ChatAuditMixin):
        pass
    h = H()
    w = _Rec()
    ok = h._park_stale_staged_memory(w)
    check("T1 有暂存：提交", ok is True and len(w.calls) == 1, w.calls)
    check("T1 带扣留原因（全部转待确认）", w.calls and "核验" in w.calls[0][1], w.calls)
    check("T1 提交后清空暂存", w._memory_staged is None)
    w2 = _Rec(staged=False)
    check("T1 没有暂存不做事", h._park_stale_staged_memory(w2) is False and w2.calls == [])
    check("T1 worker 为 None 不崩", h._park_stale_staged_memory(None) is False)
    w3 = _Rec(boom=True)
    check("T1 提交出错不崩", h._park_stale_staged_memory(w3) is False)
    from agent_memory_mixin import AgentMemoryMixin
    import memory_store
    pend, wrote = [], []

    class W(AgentMemoryMixin):
        def _emit_status(self, s):
            pass
    real = W()
    real._memory_staged = [dict(ADMIT)]
    with mock.patch.object(memory_store, "append_pending", side_effect=lambda v: pend.append(dict(v))), \
            mock.patch.object(memory_store, "append_memory",
                              side_effect=lambda fact, **kw: wrote.append(fact) or "已写入"):
        h._park_stale_staged_memory(real)
    check("T1 真实提交：不写长期记忆、进待确认区", wrote == [] and pend
          and pend[0].get("decision") == "pending", (wrote, pend))


def part_static():
    print("-- T2 接线 --")
    import ast
    with open(os.path.join(ROOT, "ui.py"), encoding="utf-8-sig") as fh:
        src = fh.read()
    fn = next((n for n in ast.walk(ast.parse(src))
               if isinstance(n, ast.FunctionDef) and n.name == "_on_agent_done"), None)
    first = fn.body[0] if fn else None
    seg = ast.get_source_segment(src, first) if isinstance(first, ast.If) else ""
    check("T2 过期分支先转待确认再返回", "_park_stale_staged_memory" in seg and "(worker)" in seg
          and seg.find("_park_stale_staged_memory") < seg.find("return"), seg)
    check("T2 宿主没有这个方法也不崩（测试替身 / 旧窗口）", 'getattr(self, "_park_stale_staged_memory"' in seg, seg)


if __name__ == "__main__":
    sys.exit(_finish((part_park, part_static)))
