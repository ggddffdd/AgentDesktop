# -*- coding: utf-8 -*-
"""v4.329.0 扰动：MCP 结局契约 / 风险分级 / 同名去重 / 敏感路径 / inputSchema 校验。

逐条改坏源码，tests/test_p1_mcp_contract_329.py 必须翻红。零哑弹。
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
MC = os.path.join(ROOT, "mcp_client.py")
TL = os.path.join(ROOT, "tools.py")
RK = os.path.join(ROOT, "risk.py")
CF = os.path.join(ROOT, "config.py")
TC = os.path.join(ROOT, "tool_contract.py")
JUDGE = os.path.join(ROOT, "tests", "test_p1_mcp_contract_329.py")

CASES = [
    ('Z1 isError 不判失败', MC,
     '    if body.get("isError") is True:\n',
     '    if False:  # 扰动\n'),
    ('Z2 空回执判失败', MC,
     '        return ("MCP 工具 [%s] 已执行完成，没有返回内容" % name, True, None)\n',
     '        return ("MCP 工具 [%s] 已执行完成，没有返回内容" % name, False, "X")  # 扰动\n'),
    ('Z3 无响应判成功', MC,
     '                "重试前先核实结果" % name, False, "MCP_NO_RESPONSE")\n',
     '                "重试前先核实结果" % name, True, None)  # 扰动\n'),
    ('Z4 只读不看 openWorld', MC,
     '        return ann.get("readOnlyHint") is True and ann.get("openWorldHint") is not True\n',
     '        return ann.get("readOnlyHint") is True  # 扰动\n'),
    ('Z5 不保留 annotations', MC,
     '            self.tool_annotations[t.get("name", "")] = ann if isinstance(ann, dict) else {}\n',
     '            pass  # 扰动\n'),
    ('Z6 _try_mcp_tool 退回文本', TL,
     '                    if callable(_structured):\n',
     '                    if False:  # 扰动\n'),
    ('Z7 exec_tool 不用结构化结果', TL,
     '    if isinstance(result_str, ToolResult):   # v4.329.0：MCP 结局契约（结构化成败）\n        _tr = result_str\n',
     '    pass  # 扰动\n'),
    ('Z8 不拦敏感路径', TL,
     '                if _blk:\n                    log.warning("MCP 工具 %s 参数指向敏感文件，已阻止：%s", name, _blk)\n',
     '                if False:  # 扰动\n                    log.warning("MCP 工具 %s 参数指向敏感文件，已阻止：%s", name, _blk)\n'),
    ('Z9 敏感判定不看列表', TL,
     '        vals = v if isinstance(v, (list, tuple)) else [v]\n',
     '        vals = [v]  # 扰动\n'),
    ('Z10 classify 不认 MCP 登记', RK,
     '    if name in _MCP_TOOL_RISK:   # v4.329.0：MCP 工具按服务器标注定档，不走前缀兜底\n',
     '    if False:  # 扰动\n'),
    ('Z11 MCP 能改写内置档位', RK,
     '    if not name or RISK_MAP.get(name) is not None:\n        return\n',
     '    if not name:  # 扰动\n        return\n'),
    ('Z12 不登记风险', CF,
     '            _register_mcp_risk(client)   # v4.329.0：按服务器标注给每个工具定风险档\n',
     '            pass  # 扰动\n'),
    ('Z13 同名照样并入', CF,
     '            if _n in _seen:\n',
     '            if False:  # 扰动\n'),
    ('Z14 不走 MCP schema', TC,
     '            der = mcp_derived_schema(name)   # v4.329.0：MCP 工具按 inputSchema 校验\n',
     '            pass  # 扰动\n'),
    ('Z15 MCP schema 覆盖内置', TC,
     '    if not name or name in _TOOL_SCHEMAS or name in _load_derived_schemas():\n',
     '    if not name:  # 扰动\n'),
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
    files = [MC, TL, RK, CF, TC]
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
