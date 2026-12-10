# -*- coding: utf-8 -*-
"""v4.323.0 P1 修复判据：坏参数 / 有副作用工具不自动重放 / 压缩器不改写内容 / remember 过准入。

P1-5  ui._agent_call 解析失败的参数换成合法 JSON 哨兵（不再静默 {}）；exec_tool 与
      agent._peel_bad_args 双层拦截不执行；回执含「参数解析失败」计入连续失败；
      SSE 缓冲 1MB 无换行改报错（不当正常结束）；记录 finish_reason。
P1-7  exec_tool 只对 RiskClass.READ 工具自动重放；有副作用的瞬断只跑 1 次并提示先核实。
P1-8  token_compressor.compress：只在真像 HTML 时剥标签；不全局去重（只折叠连续 ≥3 行）；
      保留缩进；省略说明带原文长度，不再谎称「可通过 read_file 查看完整结果」。
P1-12 remember 工具过 memory_gate.admit_remember：本轮用户须明确要求记住，事实须能在
      用户原话里找到依据；否则进待确认区、ok=False；agent 每轮开头登记用户原话。
"""
import ast
import json
import os
import sys
import time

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


def _read(fn):
    with open(os.path.join(ROOT, fn), encoding="utf-8-sig") as f:
        return f.read()


class _Dec(object):
    allowed = True
    needs_user = False
    confirmed = True
    reason = ""
    rule = "judge"


def _func(tree, name):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    return None


def _calls_attr(node, attr):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == attr for n in ast.walk(node))


def part_args():
    print("-- P1-5 参数归一（tool_contract） --")
    import tool_contract as tc
    nz, be = tc.normalize_tool_call_args, tc.bad_args_error
    check("P1-5 空参数仍是 {}", nz("") == "{}" and nz(None) == "{}")
    check("P1-5 合法参数原样", json.loads(nz('{"a": 1}')) == {"a": 1})
    s = nz('{"path": "a.txt", "content": "abc', "length")
    try:
        d = json.loads(s)
    except Exception as e:
        d = {}
        check("P1-5 哨兵本身是合法 JSON（下轮 API 不 400）", False, repr(e))
    check("P1-5 截断参数 → 哨兵且注明被截断",
          tc.BAD_ARGS_KEY in d and "截断" in str(d.get(tc.BAD_ARGS_KEY)), s)
    check("P1-5 哨兵保留原文开头", str(d.get(tc.BAD_ARGS_RAW, "")).startswith('{"path"'))
    check("P1-5 非对象 JSON → 哨兵", tc.BAD_ARGS_KEY in json.loads(nz("[1,2]")))
    check("P1-5 bad_args_error 认 dict 与串",
          bool(be(d)) and bool(be(s)) and be({"x": 1}) is None and be('{"x": 1}') is None)
    check("P1-5 回执含「参数解析失败」", "参数解析失败" in tc.bad_args_receipt("write_file", "x"))


def _probe(tools, key, handler):
    prev = tools.TOOL_REGISTRY.get(key)
    tools.TOOL_REGISTRY[key] = {"handler": handler, "dangerous": False}
    return prev


def _unprobe(tools, key, prev):
    if prev is None:
        tools.TOOL_REGISTRY.pop(key, None)
    else:
        tools.TOOL_REGISTRY[key] = prev


def part_exec_tool():
    print("-- P1-5 exec_tool 拦坏参数 --")
    import tools
    import tool_contract as tc
    calls = []

    def _h(cfg, app_dir, args, progress=None):
        calls.append(dict(args))
        return ("已完成", [], None)
    key = "__p1_probe_args_323"
    prev = _probe(tools, key, _h)
    try:
        bad = json.loads(tc.normalize_tool_call_args('{"a": "x', "length"))
        r = tools.exec_tool({}, ROOT, key, bad, perm_ctx=_Dec())
        check("P1-5 exec_tool 拒绝哨兵参数且不调 handler",
              (not r.ok) and "参数解析失败" in r.msg and not calls, (r.ok, r.msg[:60], calls))
        r2 = tools.exec_tool({}, ROOT, key, {"a": "x"}, perm_ctx=_Dec())
        check("P1-5 正常参数照常执行", r2.ok and calls == [{"a": "x"}], (r2.ok, calls))
    finally:
        _unprobe(tools, key, prev)


def part_peel():
    print("-- P1-5 agent 层 _peel_bad_args --")
    import agent_exec_mixin as aem
    import tool_contract as tc

    class W(aem.AgentExecMixin):
        def __init__(self):
            self.got = []

        def _handle_tool_result(self, tc_, name, fn, msg, d, sch, tool_result=None):
            self.got.append((name, msg, tool_result))
    w = W()
    good = {"id": "1", "function": {"name": "read_file", "arguments": '{"path": "a"}'}}
    bad = {"id": "2", "function": {"name": "write_file",
                                   "arguments": tc.normalize_tool_call_args('{"path": "a', "length")}}
    kept = w._peel_bad_args([good, bad])
    check("P1-5 peel 只留好调用", kept == [good], kept)
    ok = (len(w.got) == 1 and w.got[0][0] == "write_file" and w.got[0][2] is not None
          and w.got[0][2].ok is False and "参数解析失败" in w.got[0][1])
    check("P1-5 peel 给坏调用补结构化失败回执", ok, w.got)


def part_wiring_args():
    print("-- P1-5 接线 --")
    ag = ast.parse(_read("agent.py"))
    fn = _func(ag, "_exec_tool_calls")
    check("P1-5 _exec_tool_calls 调 _peel_bad_args", fn is not None and _calls_attr(fn, "_peel_bad_args"))
    try:
        from agent import AgentWorker
        check("P1-5 _FAIL_MARKERS 含「参数解析失败」", "参数解析失败" in AgentWorker._FAIL_MARKERS)
    except Exception as e:
        check("P1-5 agent 可导入", False, repr(e))
    ui_src = _read("ui.py")
    fn = _func(ast.parse(ui_src), "_agent_call")
    if fn is None:
        check("P1-5 找到 ui._agent_call", False)
        return
    check("P1-5 tool_calls 参数走 _norm_args",
          any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_norm_args"
              for n in ast.walk(fn)))
    raise_ok = False
    for n in ast.walk(fn):
        if (isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
                and isinstance(n.test.left, ast.Call) and getattr(n.test.left.func, "id", "") == "len"
                and any(isinstance(c, ast.Constant) and c.value == 1000000 for c in n.test.comparators)):
            raise_ok = bool(n.body) and isinstance(n.body[0], ast.Raise)
    check("P1-5 SSE 缓冲 1MB 无换行 → raise（不再 break 当正常结束）", raise_ok)
    meta_ok = any(isinstance(n, ast.Assign) and any(
        isinstance(t, ast.Subscript) and getattr(t.value, "id", "") == "_stream_meta"
        for t in n.targets) for n in ast.walk(fn))
    check("P1-5 记录 finish_reason 到 _stream_meta", meta_ok)
    check("P1-5 文本被长度截断时追加提示",
          '_stream_meta.get("finish_reason") == "length" and not tool_calls' in ui_src)


def part_retry():
    print("-- P1-7 有副作用工具不自动重放 --")
    import tools
    check("P1-7 只读工具可重放", tools._retry_safe("web_search") and tools._retry_safe("read_file"))
    for n in ("send_email", "image_gen", "video_gen", "write_file", "run_command", "__unknown_zz"):
        check("P1-7 %s 不自动重放" % n, tools._retry_safe(n) is False)
    calls = [0]

    def _boom(cfg, app_dir, args, progress=None):
        calls[0] += 1
        raise TimeoutError("read timed out")
    key = "__p1_probe_retry_323"
    prev = _probe(tools, key, _boom)
    o_sleep = time.sleep
    time.sleep = lambda *_a, **_k: None
    try:
        r = tools.exec_tool({}, ROOT, key, {}, perm_ctx=_Dec())
        check("P1-7 有副作用工具读超时只执行 1 次", calls[0] == 1 and not r.ok, calls[0])
        check("P1-7 回执提醒先核实再重试", "没有自动重试" in r.msg, r.msg[:80])
        calls[0] = 0
        o_rs = tools._retry_safe
        tools._retry_safe = lambda _n: True
        try:
            tools.exec_tool({}, ROOT, key, {}, perm_ctx=_Dec())
        finally:
            tools._retry_safe = o_rs
        check("P1-7 可重放工具仍重试到 3 次", calls[0] == 3, calls[0])
    finally:
        time.sleep = o_sleep
        _unprobe(tools, key, prev)


def part_compress():
    print("-- P1-8 压缩器不改写内容 --")
    from token_compressor import compress
    code = "if a<b and c>d:\n    return 1\nelse:\n    return 2\n" * 200
    r = compress(code, 6000)
    check("P1-8 不再全局去重（重复代码行保留）", r.count("    return 1") >= 50, r.count("    return 1"))
    check("P1-8 非 HTML 不剥 <...>", "a<b and c>d" in r)
    check("P1-8 保留缩进", "\n    return 2" in r)
    check("P1-8 结果不超上限", len(r) <= 6000, len(r))
    check("P1-8 省略说明带原文长度", ("原文共 %d 字符" % len(code)) in r)
    check("P1-8 不再谎称可 read_file 查看完整结果", "可通过 read_file 查看" not in r)
    r2 = compress("x\n" * 5000 + "end", 500)
    check("P1-8 连续重复折叠并注明次数", "重复了" in r2 and len(r2) <= 500, r2[:80])
    h = "<html><body>" + "<div><p>Hello &amp; world</p></div>" * 400 + "</body></html>"
    r3 = compress(h, 3000)
    check("P1-8 HTML 仍剥标签并反转义",
          "<div" not in r3 and "&amp;" not in r3 and "Hello & world" in r3, r3[:80])
    check("P1-8 极小上限不越界", len(compress("y" * 1000, 100)) <= 100)
    check("P1-8 短文本原样返回", compress("abc", 10) == "abc")


def part_memory_gate():
    print("-- P1-12 memory_gate.admit_remember --")
    import memory_gate as mg
    ar = mg.admit_remember
    v = ar("用户抖音笔名屋檐下的一缕灰", "记住，我的抖音笔名是屋檐下的一缕灰")
    check("P1-12 明确要求 + 有依据 → 入库", v["decision"] == mg.ADMIT, v)
    check("P1-12 入库来源记为 user", v.get("source") == mg.SOURCE_USER, v.get("source"))
    check("P1-12 允许转述", ar("用户厌恶拉踩竞品", "记住我不喜欢拉踩竞品")["decision"] == mg.ADMIT)
    check("P1-12 没要求记住 → 待确认",
          ar("用户喜欢看新闻", "帮我搜一下今天的新闻")["decision"] == mg.PENDING)
    check("P1-12 数字在原话里没有 → 待确认",
          ar("用户的银行卡号是 6222 0000", "记住我不喜欢拉踩竞品")["decision"] == mg.PENDING)
    check("P1-12 内容毫不相干 → 待确认",
          ar("用户喜欢看新闻", "记住我叫小臭")["decision"] == mg.PENDING)
    check("P1-12 空内容不入库", ar("", "记住")["decision"] != mg.ADMIT)
    mg.note_user_turn("记住我叫小臭", now=1000.0)
    check("P1-12 登记的原话可取回", mg.turn_user_text(now=1500.0) == "记住我叫小臭")
    check("P1-12 过期原话不再作数", mg.turn_user_text(now=1000.0 + mg.TURN_MAX_AGE + 1) == "")
    mg.note_user_turn("")


def part_remember_tool():
    print("-- P1-12 remember 工具走准入 --")
    import tools
    import memory_store
    import memory_gate as mg
    wrote, pend = [], []
    o_am, o_ap = tools.append_memory, memory_store.append_pending
    tools.append_memory = lambda fact, **kw: (wrote.append((fact, kw)) or "已写入长期记忆：%s" % fact)
    memory_store.append_pending = lambda v: pend.append(v)
    h = tools.TOOL_REGISTRY["remember"]["handler"]
    try:
        mg.note_user_turn("帮我搜一下今天的新闻")
        r = h({}, ROOT, {"fact": "用户喜欢看新闻"})
        check("P1-12 未经要求不落库、进待确认区", not wrote and len(pend) == 1, (wrote, pend))
        check("P1-12 未入库 ok=False 且明说未写入",
              isinstance(r, tools.ToolResult) and r.ok is False and "未写入" in r.msg, r)
        mg.note_user_turn("记住，我的抖音笔名是屋檐下的一缕灰")
        r = h({}, ROOT, {"fact": "用户抖音笔名屋檐下的一缕灰"})
        check("P1-12 明确要求后落库且来源 user",
              len(wrote) == 1 and wrote[0][1].get("source") == "user"
              and isinstance(r, tools.ToolResult) and r.ok is True, (wrote, r))
    finally:
        tools.append_memory, memory_store.append_pending = o_am, o_ap
        mg.note_user_turn("")


def part_turn_wiring():
    print("-- P1-12 每轮登记用户原话 --")
    import agent_task_mixin as atm
    import task_state
    import memory_gate as mg

    class _M(atm.AgentTaskMixin):
        def __init__(self, msgs):
            self.messages = msgs
    mg.note_user_turn("", now=0)
    try:
        _M([{"role": "user", "content": "记住我叫小臭"}])._tstate_init(task_state)
    except Exception as e:
        check("P1-12 _tstate_init 可调用", False, repr(e))
    check("P1-12 _tstate_init 登记本轮用户原话", mg.turn_user_text() == "记住我叫小臭",
          repr(mg.turn_user_text()))
    mg.note_user_turn("")


def main():
    for part in (part_args, part_exec_tool, part_peel, part_wiring_args, part_retry,
                 part_compress, part_memory_gate, part_remember_tool, part_turn_wiring):
        try:
            part()
        except Exception as e:
            check("%s 运行" % part.__name__, False, repr(e))
    check("agent.py 守住 < 2400 行红线", len(_read("agent.py").splitlines()) < 2400)
    check("ui.py 守住 < 10000 行红线", len(_read("ui.py").splitlines()) < 10000)
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
