# -*- coding: utf-8 -*-
"""v4.327.0 扰动：军团成员（AgentNode）工具成败 / 不可信边界 / 全失败提示。

逐条改坏源码，tests/test_p1_node_outcome_327.py 必须翻红。零哑弹。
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
AN = os.path.join(ROOT, "agent_node.py")
JUDGE = os.path.join(ROOT, "tests", "test_p1_node_outcome_327.py")

CASES = [
    ('X1 失败不计数', AN,
     '                            if not _ok:\n                                _tc_failed += 1\n                                _this_failed = True\n',
     '                            if False:  # 扰动：失败不计数\n                                _tc_failed += 1\n                                _this_failed = True\n'),
    ('X2 退回解包丢成败', AN,
     '                            result, _ok = _node_tool_outcome(_tr)\n',
     '                            result, _ok = _node_tool_outcome(_tr)[0], True  # 扰动\n'),
    ('X3 不包边界', AN,
     '        return _ub.wrap_tool_content(name, t)\n',
     '        return t  # 扰动：不包边界\n'),
    ('X4 不加失败前缀', AN,
     '    if failed and not t.startswith(_NODE_FAIL_MARK):\n',
     '    if False:  # 扰动\n'),
    ('X5 回执不经 _node_tool_content', AN,
     '                        "content": _node_tool_content(t_name, result, _this_failed),\n',
     '                        "content": result,  # 扰动\n'),
    ('X6 先包后截', AN,
     '                    result = str(result)\n                    if len(result) > 4000:\n                        result = result[:4000] + "…(已截断)"\n',
     '                    result = _node_tool_content(t_name, str(result), False)  # 扰动：先包\n                    if len(result) > 4000:\n                        result = result[:4000] + "…(已截断)"\n'),
    ('X7 系统提示不带规则', AN,
     '        sys_msg = {"role": "system", "content": str(self.role_prompt or "") + _NODE_BOUNDARY_RULE}\n',
     '        sys_msg = {"role": "system", "content": self.role_prompt}  # 扰动\n'),
    ('X8 不追加全失败说明', AN,
     '            output = output + _all_tools_failed_note(self.name, _tc_total, _tc_failed)\n',
     '            pass  # 扰动\n'),
    ('X9 部分失败也追加', AN,
     '    if total > 0 and failed >= total:\n',
     '    if total > 0 and failed > 0:  # 扰动\n'),
    ('X10 全失败改判 incomplete（越权改 v4.312）', AN,
     '            output = output + _all_tools_failed_note(self.name, _tc_total, _tc_failed)\n',
     '            incomplete = incomplete or bool(_all_tools_failed_note(self.name, _tc_total, _tc_failed))  # 扰动\n'),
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
    files = [AN]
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
