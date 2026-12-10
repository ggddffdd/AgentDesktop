# -*- coding: utf-8 -*-
"""v4.323.0 扰动：P1 四项（坏参数 / 有副作用不重放 / 压缩器 / remember 准入）。

逐条改坏源码，tests/test_p1_tool_safety_323.py 必须翻红。零哑弹。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
AG = os.path.join(ROOT, "agent.py")
UI = os.path.join(ROOT, "ui.py")
TL = os.path.join(ROOT, "tools.py")
TC = os.path.join(ROOT, "tool_contract.py")
EX = os.path.join(ROOT, "agent_exec_mixin.py")
TK = os.path.join(ROOT, "token_compressor.py")
MG = os.path.join(ROOT, "memory_gate.py")
TM = os.path.join(ROOT, "agent_task_mixin.py")
JUDGE = os.path.join(ROOT, "tests", "test_p1_tool_safety_323.py")

CASES = [
    ('Q1 坏参数退回 {}', TC,
     '    return _json.dumps({BAD_ARGS_KEY: why, BAD_ARGS_RAW: s[:300]}, ensure_ascii=False)\n',
     '    return "{}"  # 扰动：坏参数退回 {}\n'),
    ('Q2 exec_tool 不拦坏参数', TL,
     '    _bad = _bad_args_error(args)\n    if _bad:\n',
     '    _bad = _bad_args_error(args)\n    if False:  # 扰动：不拦坏参数\n'),
    ('Q3 peel 不拦', EX,
     '            if not err:\n                kept.append(tc)\n',
     '            if True:  # 扰动：peel 不拦\n                kept.append(tc)\n'),
    ('Q4 agent 不接 peel', AG,
     '        tool_calls = self._peel_bad_args(tool_calls)  # v4.323.0 P1-5：坏参数不执行，回执让模型重发\n',
     '        tool_calls = tool_calls  # 扰动：不接 peel\n'),
    ('Q5 失败标记删掉', AG,
     '        "参数解析失败",  # v4.323.0 P1-5：坏参数回执也算失败步（防模型反复发坏参数空转）\n',
     '        # 扰动：删失败标记\n'),
    ('Q6 ui 不走 _norm_args', UI,
     '                    "arguments": _norm_args(t["function"]["arguments"],\n',
     '                    "arguments": (lambda *_a: "{}")(t["function"]["arguments"],  # 扰动\n'),
    ('Q7 1MB 退回 break', UI,
     '                        raise RuntimeError("流式响应异常：1MB 内没有换行，已中止（不当作正常结束）")\n',
     '                        break  # 扰动：退回当正常结束\n'),
    ('Q8 不记 finish_reason', UI,
     '                            _stream_meta["finish_reason"] = choice.get("finish_reason")\n',
     '                            pass  # 扰动：不记 finish_reason\n'),
    ('Q9 一律可重放', TL,
     '        return classify(name) == RiskClass.READ\n',
     '        return True  # 扰动：一律重放\n'),
    ('Q10 exec_tool 固定重试 3 次', TL,
     '                max_attempts=(3 if _retry_safe(name) else 1))\n',
     '                max_attempts=3)  # 扰动：固定重试\n'),
    ('Q11 不提示先核实', TL,
     '                elif _is_transient_error(_exec_err) and not _retry_safe(name):\n',
     '                elif False:  # 扰动：不提示\n'),
    ('Q12 一律当 HTML 剥标签', TK,
     '    n = 0\n    for _ in _HTML_TAG_RE.finditer(text[:200000]):\n',
     '    return True  # 扰动：一律当 HTML\n    n = 0\n    for _ in _HTML_TAG_RE.finditer(text[:200000]):\n'),
    ('Q13 又吃缩进', TK,
     "    text = re.sub(r'[ \\t]+\\n', '\\n', text)\n",
     "    text = re.sub(r'[ \\t]+', ' ', text)  # 扰动：又吃缩进\n"),
    ('Q14 不折叠重复行', TK,
     '        if run >= min_run and lines[i].strip():\n',
     '        if False:  # 扰动：不折叠\n'),
    ('Q15 不查是否要求记住', MG,
     '        if not asks_to_remember(u):\n',
     '        if False:  # 扰动：不查要求\n'),
    ('Q16 不查依据', MG,
     '        ok, why = grounded_in_user(fact, u)\n',
     '        ok, why = True, ""  # 扰动：不查依据\n'),
    ('Q17 remember 绕过准入', TL,
     '    if v.get("decision") == "admit":\n',
     '    if True:  # 扰动：绕过准入\n'),
    ('Q18 remember 一律 ok', TL,
     '    return ToolResult(ok=_ok, msg=_msg, verified=True,\n',
     '    return ToolResult(ok=True, msg=_msg, verified=True,  # 扰动\n'),
    ('Q19 不登记用户原话', TM,
     '                _mg.note_user_turn(_t)\n',
     '                pass  # 扰动：不登记\n'),
]


def run_judge():
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("PYTHONUTF8", "1")
    p = subprocess.run([PY, JUDGE], capture_output=True, text=True, cwd=ROOT, env=env)
    return p.returncode, p.stdout + p.stderr


def main():
    files = [AG, UI, TL, TC, EX, TK, MG, TM]
    G.arm(files)
    snaps = {}
    for fp in files:
        with open(fp, "r", encoding="utf-8", newline="") as f:
            snaps[fp] = f.read()
    total = 0
    hits = 0
    try:
        rc0, out0 = run_judge()
        if rc0 != 0:
            print("基线判据不绿，先修判据/实现再跑扰动：\n" + out0[:1500])
            print("PERTURB PASS=0 FAIL=%d" % len(CASES))
            sys.exit(1)
        for name, fp, old, new in CASES:
            total += 1
            src = snaps[fp]
            crlf = "\r\n" in src
            o = old.replace("\n", "\r\n") if crlf else old
            n = new.replace("\n", "\r\n") if crlf else new
            if o not in src:
                print("SKIP %s: old 串未命中（可能已改）" % name)
                continue
            cnt = src.count(o)
            assert cnt == 1, "old 串在 %s 出现 %d 次，非唯一" % (os.path.basename(fp), cnt)
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src.replace(o, n, 1))
            rc, out = run_judge()
            if (rc != 0) and ("FAIL" in out):
                hits += 1
                print("HIT  %s" % name)
            else:
                print("MISS %s（哑弹！判据未翻红）" % name)
                print("---- judge output ----\n" + out[:1500])
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src)
    finally:
        for fp, src in snaps.items():
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src)
    print("PERTURB PASS=%d FAIL=%d" % (hits, total - hits))
    sys.exit(0 if hits == total else 1)


if __name__ == "__main__":
    main()
