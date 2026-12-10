# -*- coding: utf-8 -*-
"""v4.328.0 扰动：AgentNode 完成判定精确区分（方案 A）+ 军团原因文案。

逐条改坏源码，tests/test_p1_completion_328.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
UM = os.path.join(ROOT, "ui_msg.py")
TC = os.path.join(ROOT, "tool_contract.py")
ES = os.path.join(ROOT, "execution_settle_309.py")
AN = os.path.join(ROOT, "agent_node.py")
LW = os.path.join(ROOT, "legion_worker.py")
JUDGE = os.path.join(ROOT, "tests", "test_p1_completion_328.py")

CASES = [
    ('Y1 全部失败不判 incomplete', ES,
     '        return _total > 0 and _failed >= _total\n',
     '        return False  # 扰动\n'),
    ('Y2 空正文不判 incomplete', ES,
     '        if not has_text:\n            return True\n        return _total',
     '        return _total'),
    ('Y3 部分失败也判 incomplete', ES,
     '        return _total > 0 and _failed >= _total\n',
     '        return _total > 0 and _failed > 0  # 扰动\n'),
    ('Y4 原因不报全部失败', ES,
     '    if _total > 0 and _failed >= _total:\n        return "%d 次工具调用全部失败，正文没有任何工具结果支撑" % _total\n',
     '    if False:  # 扰动\n        return ""\n'),
    ('Y5 不传 tool_total', AN,
     '                has_text=bool(output.strip()), tool_total=_tc_total):\n',
     '                has_text=bool(output.strip())):  # 扰动\n'),
    ('Y6 不写原因', AN,
     '            state[self.name + "_incomplete_reason"] = _inc_reason or "未形成有效交付"\n',
     '            pass  # 扰动\n'),
    ('Y7 跑满不记原因', AN,
     '                _inc_reason = "跑满 %d 轮未产出正文" % self.max_turns\n',
     '                pass  # 扰动\n'),
    ('Y8 helper 忽略原因', LW,
     '        if why:\n            return str(why)\n',
     '        pass  # 扰动\n'),
    ('Y9 波次扫描不用原因', LW,
     '                _why = _member_incomplete_reason(getattr(_node, "result", None), _tid)\n',
     '                _why = "跑满轮次但未产出正文"  # 扰动\n'),
    ('Y10 任务板不用原因', LW,
     '                        _why = _member_incomplete_reason(r, getattr(agent, "name", ""))\n',
     '                        _why = "跑满轮次但未产出正文"  # 扰动\n'),
    ('Y11 报告退回旧文案', LW,
     '                                + " 未形成有效交付（无有效交付物，原因见括号）")\n',
     '                                + " 跑满轮次未产出正文（无有效交付物）")  # 扰动\n'),
]


def run_judge():
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("PYTHONUTF8", "1")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    p = subprocess.run([PY, JUDGE], capture_output=True, text=True, cwd=ROOT, env=env,
                       encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    files = [ES, AN, LW]
    G.arm(files)
    snaps = {}
    for fp in files:
        with open(fp, "r", encoding="utf-8", newline="") as f:
            snaps[fp] = f.read()
    total = hits = 0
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
            assert src.count(o) == 1, "old 串在 %s 非唯一" % os.path.basename(fp)
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src.replace(o, n, 1))
            rc, out = run_judge()
            if rc != 0 and "FAIL" in out:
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
