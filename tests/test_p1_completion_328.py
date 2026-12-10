# -*- coding: utf-8 -*-
"""v4.328.0 判据：AgentNode 完成判定精确区分（大哥定 · 方案 A）。

C1 execution_settle_309.node_should_incomplete 传 tool_total 走精确口径：
   全部失败 + 有正文 → incomplete；部分失败 + 有正文 → 完整（v4.312 本意）；
   任何空正文 → incomplete。不传 tool_total → 与 v4.312 逐字一致（兼容）。
C2 node_incomplete_reason 给出人话原因。
C3 真跑 AgentNode.run：判定、<name>_incomplete_reason、全失败说明三者一致；跑满轮次原因写「跑满」。
C4 legion_worker：任务板 / 日志 / 结项报告用成员的真实原因，不再一律写「跑满轮次未产出正文」。
"""
import ast
import os
import sys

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


def part_pure():
    print("-- C1 / C2 纯判定 --")
    import execution_settle_309 as G
    f = G.node_should_incomplete
    check("C1 全部失败(2/2)+有正文 → incomplete", f(2, True, True, tool_total=2) is True)
    check("C1 部分失败(1/3)+有正文 → 完整", f(1, True, True, tool_total=3) is False)
    check("C1 工具全成功+空正文 → incomplete", f(0, True, False, tool_total=2) is True)
    check("C1 工具全成功+有正文 → 完整", f(0, True, True, tool_total=2) is False)
    check("C1 没调工具+有正文 → 完整", f(0, False, True, tool_total=0) is False)
    check("C1 没调工具+空正文 → incomplete", f(0, False, False, tool_total=0) is True)
    check("C1 模型调用失败 → incomplete", f(0, True, True, True, tool_total=2) is True)
    check("C1 计数坏了 → incomplete（fail-closed）", f("x", True, True, tool_total=2) is True)
    check("C1 兼容：不传 tool_total，失败2+有正文仍完整（v4.312）", f(2, True, True) is False)
    check("C1 兼容：不传 tool_total，工具成功+空正文仍完整（v4.312）", f(0, True, False) is False)
    r = G.node_incomplete_reason
    check("C2 全部失败点明次数", "2 次工具调用全部失败" in r(2, 2, True), r(2, 2, True))
    check("C2 调了工具空正文", "没有交出正文" in r(0, 2, False), r(0, 2, False))
    check("C2 部分失败交了正文 → 空串", r(1, 3, True) == "")
    check("C2 模型调用失败", r(0, 2, True, True) == "模型调用失败")


def _tc(i, name, args="{}"):
    return {"id": "c%d" % i, "type": "function", "function": {"name": name, "arguments": args}}


class _MW(object):
    def __init__(self, script):
        self.cfg = {}
        self.script = list(script)

    def _agent_call(self, messages, tools, model_override=None, thinking=False):
        return self.script.pop(0) if self.script else {"content": "", "tool_calls": [_tc(9, "web_fetch")]}


def _run(script, results, max_turns=4):
    import agent_node as an
    import config
    import tools as T
    q = list(results)

    def _fake_exec(cfg, app_dir, name, args, **kw):
        return q.pop(0) if q else T.ToolResult(ok=True, msg="页面", verified=True)
    o_exec, o_all = T.exec_tool, config.get_all_tools
    T.exec_tool = _fake_exec
    config.get_all_tools = lambda cfg: []
    try:
        node = an.AgentNode("研究员", "你是研究员", {"web_fetch"}, _MW(script), max_turns=max_turns)
        return node.run({"task": "查竞品定价"})
    finally:
        T.exec_tool, config.get_all_tools = o_exec, o_all


def part_node():
    print("-- C3 AgentNode.run --")
    from tool_contract import ToolResult
    from task_graph import INCOMPLETE_FLAG
    fail = ToolResult.fail("抓取失败：timeout", error_code="FETCH_FAILED")
    ok = ToolResult(ok=True, msg="竞品 A 定价 99 元", verified=True)
    two = [_tc(1, "web_fetch"), _tc(2, "web_fetch", '{"url": "b"}')]
    st = _run([{"content": "", "tool_calls": two}, {"content": "竞品 A 定价 99 元", "tool_calls": []}],
              [fail, fail])
    why = str(st.get("研究员_incomplete_reason") or "")
    check("C3 全部失败+有正文 → incomplete", st.get(INCOMPLETE_FLAG) is True and st.get("研究员_incomplete") is True)
    check("C3 原因写明全部失败", "全部失败" in why, why)
    out = st.get("研究员_output", "")
    check("C3 正文保留 + 全失败说明保留（PM 照样看得到稿子）",
          out.startswith("竞品 A 定价 99 元") and "全部失败" in out, out[-60:])
    st = _run([{"content": "", "tool_calls": two}, {"content": "竞品 A 定价 99 元", "tool_calls": []}],
              [fail, ok])
    check("C3 部分失败+有正文 → 完整、不写原因",
          not st.get(INCOMPLETE_FLAG) and "研究员_incomplete_reason" not in st,
          {k: v for k, v in st.items() if "incomplete" in k})
    st = _run([{"content": "", "tool_calls": [_tc(1, "web_fetch")]}, {"content": "", "tool_calls": []}], [ok])
    check("C3 工具成功+空正文 → incomplete 且原因是没交正文",
          st.get(INCOMPLETE_FLAG) is True and "没有交出正文" in str(st.get("研究员_incomplete_reason")),
          {k: v for k, v in st.items() if "incomplete" in k})
    st = _run([], [], max_turns=2)
    check("C3 跑满轮次 → 原因写「跑满」",
          st.get(INCOMPLETE_FLAG) is True and "跑满" in str(st.get("研究员_incomplete_reason")),
          st.get("研究员_incomplete_reason"))
    st = _run([{"content": "直接回答", "tool_calls": []}], [])
    check("C3 没调工具+有正文 → 完整", not st.get(INCOMPLETE_FLAG))


def _lw():
    with open(os.path.join(ROOT, "legion_worker.py"), encoding="utf-8-sig") as f:
        return f.read()


def _calls_name(node, name):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name
               for n in ast.walk(node))


def part_legion():
    print("-- C4 legion_worker 原因文案 --")
    s = _lw()
    tree = ast.parse(s)
    helper = next((n for n in tree.body if isinstance(n, ast.FunctionDef)
                   and n.name == "_member_incomplete_reason"), None)
    check("C4 定义 _member_incomplete_reason", helper is not None)
    if helper is not None:
        ns = {}
        exec(ast.get_source_segment(s, helper), ns)
        h = ns["_member_incomplete_reason"]
        check("C4 取成员写的原因", h({"w0_m0_incomplete_reason": "2 次工具调用全部失败"}, "w0_m0")
              == "2 次工具调用全部失败")
        check("C4 没原因时退回旧说法", "跑满" in h({}, "w0_m0") and "跑满" in h(None, "x"))
    wrap = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_wrap"), None)
    check("C4 _wrap 用真实原因写任务板 / 日志", wrap is not None and _calls_name(wrap, "_member_incomplete_reason"))
    scan = None
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef):
            seg = ast.get_source_segment(s, n) or ""
            if "_wave_incomplete_members.setdefault" in seg and n.name != "_member_incomplete_reason":
                if scan is None or len(seg) < len(ast.get_source_segment(s, scan) or ""):
                    scan = n
    check("C4 波次扫描登记原因", scan is not None and _calls_name(scan, "_member_incomplete_reason"))
    i = s.find("_make_final_report")
    seg2 = s[i:i + 8000]
    check("C4 结项报告不再一律写「跑满轮次未产出正文」",
          "跑满轮次未产出正文（无有效交付物）" not in seg2 and "原因见括号" in seg2)


def main():
    for part in (part_pure, part_node, part_legion):
        try:
            part()
        except Exception as e:
            check("%s 运行" % part.__name__, False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
