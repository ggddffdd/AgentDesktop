# -*- coding: utf-8 -*-
"""v4.322.0 P0 修复判据：自检劫持 / 伪造误判 / 续跑轮护栏缺失 / 续跑轮数不生效。

P0-1  agent_text.self_check_flags：弱词（检查一下/测试一下/你有什么/需要修复）
      不再把「检查一下这段代码」「你有什么建议」当能力自检；agent.py 改走该判据。
P0-2  _looks_like_fake_tool_call 拆两类：伪调用语法恒判伪造；「✅ 已保存 / 文件已生成」
      只在本轮无对应真实成功执行时判伪造；主循环与续跑都传账本上下文。
P0-3  续跑轮补齐护栏：步内超时 / 复读 / 追问（_resume_pre_guard）、工具后超时 /
      连续失败 / 核验停滞（_resume_post_tool_guard）、伪造检测（_resume_fake_guard）。
      行为级用桩 worker 直调 mixin；接线用 AST 钉「if <调用>: break」结构（防短路变异）。
P0-4  续跑由 if 改 while，for-else 里有配额就 continue，agent_resume_rounds 真生效。
"""
import ast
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


def part_self_check():
    print("-- P0-1 自检判据收紧 --")
    try:
        import agent_text as at
        scf = at.self_check_flags
    except Exception as e:
        check("P0-1 agent_text.self_check_flags 存在", False, repr(e))
        return
    neg = ["帮我检查一下这段代码有没有bug：def f(x): return x+1",
           "检查一下这段代码", "你有什么建议", "这个方案需要修复哪些地方",
           "检查一下搜索结果对不对", "你用工具保存一下这个文件",
           "记住我常用的模型是deepseek",
           "你的能力范围内帮我把这份报告.docx改写成三段并保存到桌面"]
    for t in neg:
        check("P0-1 非自检：%s" % t[:16], scf(t) == (False, False), scf(t))
    pos = {"自检": (True, False), "检查一下工具": (True, False),
           "测试一下搜索": (True, False), "你能做什么": (True, False),
           "系统状态怎么样": (True, False), "记住你的能力": (True, True)}
    for t, want in pos.items():
        check("P0-1 自检仍命中：%s" % t, scf(t) == want, scf(t))
    check("P0-1 非字符串安全", scf(None) == (False, False) and scf([1]) == (False, False))
    src = _read("agent.py")
    check("P0-1 agent.py 改走 agent_text.self_check_flags",
          "agent_text.self_check_flags(last_text)" in src)
    check("P0-1 agent.py 旧关键词表已移除", "_SELF_CHECK_KW" not in src)


def part_fake():
    print("-- P0-2 伪造判据带账本上下文 --")
    try:
        import agent_text as at
        fk = at._looks_like_fake_tool_call
        ctx = at.fake_claim_context
    except Exception as e:
        check("P0-2 fake_claim_context 存在", False, repr(e))
        return
    save = "✅ 已保存到 notes/a.md"
    check("P0-2 默认参数保持旧行为（无上下文仍判伪造）", fk(save) is True)
    check("P0-2 写类工具成功后「已保存」不算伪造", fk(save, *ctx(["write_file"], [])) is False)
    check("P0-2 只跑过搜索就说「已保存」仍算伪造", fk(save, *ctx(["web_search"], [])) is True)
    check("P0-2 有交付物即豁免写声明", fk("文件已生成：a.png", *ctx([], [("a.png", "image", "a.png")])) is False)
    check("P0-2 伪调用语法恒判伪造", fk("run_python(code='1')", True, True) is True)
    check("P0-2 JSON 伪调用恒判伪造", fk('{"function": {"name": "x"}}', True, True) is True)
    check("P0-2 真跑过工具后「已调用工具」不算伪造",
          fk("已调用工具 web_search 查到 3 条", *ctx(["web_search"], [])) is False)
    check("P0-2 没跑过工具说「已调用工具」仍算伪造", fk("已调用工具 web_search", *ctx([], [])) is True)
    src = _read("agent.py")
    check("P0-2 主循环传账本上下文",
          "agent_text._looks_like_fake_tool_call(content, *self._fake_ctx())" in src)


class _Sig(object):
    def __init__(self):
        self.out = []

    def emit(self, x):
        self.out.append(x)


def _stub_cls():
    from agent_loop_mixin import AgentLoopMixin

    class W(AgentLoopMixin):
        _AGENT_FAKE_TOOL_INSTR = "FAKE_INSTR"

        def __init__(self):
            self.stream_commit = _Sig()
            self.messages = []
            self.exits, self.marks = [], []
            self.synced = 0
            self.fail_flag = False
            self._loop = None
            self._tstate = None
            self._deliverables = []

        def _emit_status(self, x):
            pass

        def _note_exit(self, k, n=1):
            self.exits.append(k)

        def _mark_resumable(self, r):
            self.marks.append(r)

        def _stop_toast(self, *a, **k):
            pass

        def _sync_to_session(self, mw):
            self.synced += 1

        def _step_tools_all_failed(self):
            return self.fail_flag

        def _loop_verify(self, m):
            pass
    return W


def part_resume_guards():
    print("-- P0-3 续跑轮护栏（行为级） --")
    try:
        W = _stub_cls()
        W()._resume_pre_guard
    except Exception as e:
        check("P0-3 mixin 续跑护栏方法存在", False, repr(e))
        return
    now = time.time()
    w = W()
    r = [w._resume_pre_guard({"content": "同样的话", "tool_calls": []}, now, 600) for _ in range(3)]
    check("P0-3 复读第 3 次收敛", r == [False, False, True] and w.exits == ["repeat_converged"], (r, w.exits))
    w = W()
    r = [w._resume_pre_guard({"content": "你需要告诉我什么信息%d？" % i}, now, 600) for i in range(3)]
    check("P0-3 连续追问第 3 次停", r == [False, False, True] and "question_stopped" in w.exits, (r, w.exits))
    w = W()
    check("P0-3 步内超时停并标可续", w._resume_pre_guard({"content": "x"}, now - 1000, 600) is True
          and w.marks == ["timeout"], w.marks)
    w = W()
    w.fail_flag = True
    r = [w._resume_post_tool_guard(None, now, 600, None) for _ in range(3)]
    check("P0-3 连续 3 步工具全失败早停", r == [False, False, True] and w.marks == ["tool_fail"], (r, w.marks))
    w = W()
    r = [w._resume_post_tool_guard(None, now, 600, None) for _ in range(3)]
    check("P0-3 工具未失败不误停", r == [False, False, False], r)
    w = W()
    check("P0-3 工具后超时停", w._resume_post_tool_guard(None, now - 1000, 600, None) is True
          and w.marks == ["tool_timeout"], w.marks)
    w = W()
    r = [w._resume_fake_guard("run_python(x=1)") for _ in range(3)]
    check("P0-3 伪造 retry×2 后 stop", r == ["retry", "retry", "stop"], r)
    check("P0-3 伪造纠正指令标 _internal",
          all(m.get("_internal") and m.get("content") == "FAKE_INSTR" for m in w.messages)
          and len(w.messages) == 2, w.messages)

    class _TS(object):
        succeeded_tools = ["write_file"]
    w = W()
    w._tstate = _TS()
    check("P0-3 续跑真写过文件后「✅ 已保存」不判伪造",
          w._resume_fake_guard("✅ 已保存到 notes/a.md") == "", "")


def _run_inner_node():
    tree = ast.parse(_read("agent.py"))
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == "_run_inner":
            return n
    return None


def _call_name(node):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def part_wiring():
    print("-- P0-3 / P0-4 接线（AST） --")
    try:
        fn = _run_inner_node()
    except SyntaxError as e:
        check("agent.py 可解析", False, repr(e))
        return
    if fn is None:
        check("找到 _run_inner", False)
        return
    rfor = None
    for n in ast.walk(fn):
        if (isinstance(n, ast.For) and isinstance(n.target, ast.Name)
                and n.target.id == "rstep"):
            rfor = n
    check("找到续跑 for rstep 循环", rfor is not None)
    if rfor is None:
        return

    def guarded_break(name):
        for n in ast.walk(rfor):
            if (isinstance(n, ast.If) and _call_name(n.test) == name
                    and n.body and isinstance(n.body[0], ast.Break)):
                return True
        return False
    check("P0-3 续跑轮 if self._resume_pre_guard(...): break", guarded_break("_resume_pre_guard"))
    check("P0-3 续跑轮 if self._resume_post_tool_guard(...): break",
          guarded_break("_resume_post_tool_guard"))
    fake_ok = False
    for n in ast.walk(rfor):
        if (isinstance(n, ast.Assign) and _call_name(n.value) == "_resume_fake_guard"):
            fake_ok = True
    check("P0-3 续跑纯文本分支先过 _resume_fake_guard", fake_ok)
    # P0-4：for rstep 的外层是 while self._resume_budget > 0，for-else 里有 continue
    parent_while = None
    for n in ast.walk(fn):
        if isinstance(n, ast.While) and rfor in n.body:
            parent_while = n
    ok_test = False
    if parent_while is not None:
        t = parent_while.test
        ok_test = (isinstance(t, ast.Compare) and isinstance(t.left, ast.Attribute)
                   and t.left.attr == "_resume_budget")
    check("P0-4 续跑外层是 while self._resume_budget > 0", ok_test)
    check("P0-4 续跑轮耗尽且有配额 → continue 开下一轮",
          any(isinstance(x, ast.If) and any(isinstance(y, ast.Continue) for y in x.body)
              for x in rfor.orelse))
    if parent_while is not None:
        idx = parent_while.body.index(rfor)
        nxt = parent_while.body[idx + 1] if idx + 1 < len(parent_while.body) else None
        check("P0-4 for/else 之后 break 退出续跑（防无限续）", isinstance(nxt, ast.Break))
    else:
        check("P0-4 for/else 之后 break 退出续跑（防无限续）", False)


def main():
    for part in (part_self_check, part_fake, part_resume_guards, part_wiring):
        try:
            part()
        except Exception as e:
            check("%s 运行" % part.__name__, False, repr(e))
    lines = len(_read("agent.py").splitlines())
    check("agent.py 守住 < 2400 行红线", lines < 2400, lines)
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
