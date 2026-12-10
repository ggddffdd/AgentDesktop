# -*- coding: utf-8 -*-
"""v4.325.0 扰动：派生参数校验 / 读类工具结构化成败 / 历史参数截断合法 JSON。

逐条改坏源码，tests/test_p1_schema_outcome_325.py 必须翻红。零哑弹。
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
TL = os.path.join(ROOT, "tools.py")
JUDGE = os.path.join(ROOT, "tests", "test_p1_schema_outcome_325.py")

CASES = [
    ('S1 不走派生 schema', TC,
     '        der = derived_tool_schema(name)\n',
     '        der = None  # 扰动：不走派生\n'),
    ('S2 不查必填', TC,
     '            if sp.get("required"):\n                errs.append(f"缺少必填参数「{k}」")\n',
     '            if False:  # 扰动\n                errs.append(f"缺少必填参数「{k}」")\n'),
    ('S3 字符串放行容器', TC,
     '        return not isinstance(v, (dict, list, tuple))\n',
     '        return True  # 扰动\n'),
    ('S4 不查 enum', TC,
     '        if en:\n',
     '        if False:  # 扰动：不查 enum\n'),
    ('S5 别名工具也卡必填', TC,
     '_DERIVE_SKIP_REQUIRED = frozenset({"create_automation", "schedule"})\n',
     '_DERIVE_SKIP_REQUIRED = frozenset()  # 扰动\n'),
    ('S6 派生覆盖显式', TC,
     '    if not name or name in _TOOL_SCHEMAS:\n        return None\n    return _load_derived_schemas().get(name)\n',
     '    if not name:  # 扰动\n        return None\n    return _load_derived_schemas().get(name)\n'),
    ('S7 删失败开头「已阻止」', TC,
     '    "已阻止",            # 敏感文件拦截（read_file / web_fetch）\n',
     '    # 扰动：删\n'),
    ('S8 不用失败模板', TC,
     '    if any(p.match(s) for p in _EXTRA_FAILURE_PATTERNS):\n',
     '    if False:  # 扰动\n'),
    ('S9 read_file 退回文案判', TL,
     '                        offset=args.get("offset", 0), limit=args.get("limit"))\n    # 失败 / 空结果都经 _read_fail 收尾（尾巴是 [RESULT NOT FOUND]）；成功一律不带\n    return _read_like_result(_r, not _read_failed(_r), "READ_FAILED")\n',
     '                        offset=args.get("offset", 0), limit=args.get("limit"))\n    return (_r, [], None)  # 扰动\n'),
    ('S10 web_fetch 退回文案判', TL,
     '    return _read_like_result(_r, _ok, "FETCH_FAILED")\n',
     '    return (_r, [], None)  # 扰动\n'),
    ('S11 web_fetch 成功判失败', TL,
     '    return text[:TOOL_RESULT_LIMIT], True\n',
     '    return text[:TOOL_RESULT_LIMIT], False  # 扰动\n'),
    ('S12 web_search 退回文案判', TL,
     '    return _read_like_result(_r, _ok, "SEARCH_EMPTY")\n',
     '    return (_r, [], None)  # 扰动\n'),
    ('S13 rag_search 退回文案判', TL,
     '    return _read_like_result(r, isinstance(r, str) and r.startswith(_RAG_HIT_HEAD), "RAG_EMPTY")\n',
     '    return (r, [], None)  # 扰动\n'),
    ('S14 search_memory 退回文案判', TL,
     '                             "BAD_QUERY")\n',
     '                             "BAD_QUERY") if False else (_r, [], None)  # 扰动\n'),
    ('S15 MCP 异常不再显式失败', TL,
     '                                 ok=(False if _mcp_exc is not None else None),\n',
     '                                 ok=None,  # 扰动\n'),
    ('S16 历史参数退回半截串', UM,
     '                            fn["arguments"] = _cap_args_json(a, acap)\n',
     '                            fn["arguments"], _ = _cap_text(a, acap)  # 扰动\n'),
    ('S17 兜底不再是 JSON', UM,
     '    s = raw if isinstance(raw, str) else str(raw)\n    keep = max(0, cap - 60)\n',
     '    s = raw if isinstance(raw, str) else str(raw)\n    return s[:cap]  # 扰动\n    keep = max(0, cap - 60)\n'),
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
    files = [UM, TC, TL]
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
