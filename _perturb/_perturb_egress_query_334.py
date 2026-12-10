# -*- coding: utf-8 -*-
"""v4.334.0 扰动·W：P1-17 收尾（搜索词外泄 / 军团外泄确认 / 审计打码）。

逐条改坏源码，tests/test_egress_query_334.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
RK = os.path.join(ROOT, "risk.py")
PM = os.path.join(ROOT, "permissions.py")
LP = os.path.join(ROOT, "legion_permissions.py")
TA = os.path.join(ROOT, "tool_audit.py")
JUDGE = os.path.join(ROOT, "tests", "test_egress_query_334.py")

CASES = [
    ('V1 搜索词不查密钥', RK,
     '        return "搜索词里有疑似密钥 / 令牌"\n',
     '        pass  # 扰动\n'),
    ('V2 搜索词不限长', RK,
     '    if len(s) > EGRESS_SEARCH_MAX:\n',
     '    if False:  # 扰动\n'),
    ('V3 搜索词不查编码块', RK,
     '        return "搜索词里有一大段编码数据"\n',
     '        pass  # 扰动\n'),
    ('V4 统一入口不分派搜索', RK,
     '    if name in EGRESS_QUERY_TOOLS:\n        return egress_query_reason(a.get("query"))\n',
     ''),
    ('V5 主对话不查搜索', PM,
     '            if name not in EGRESS_AUDIT_TOOLS and name not in EGRESS_QUERY_TOOLS:\n',
     '            if name not in EGRESS_AUDIT_TOOLS:  # 扰动\n'),
    ('V6 主账本不记被拦搜索', PM,
     '    if not audit_dir or (name not in EGRESS_AUDIT_TOOLS and not _flagged_query):\n',
     '    if not audit_dir or name not in EGRESS_AUDIT_TOOLS:  # 扰动\n'),
    ('V7 主账本记所有搜索', PM,
     '    _flagged_query = name in EGRESS_QUERY_TOOLS and getattr(dec, "rule", "") == "egress_payload"\n',
     '    _flagged_query = name in EGRESS_QUERY_TOOLS  # 扰动\n'),
    ('V8 军团不查外泄', LP,
     '            if _why and not self._is_reconfirmed(tool, args, wave):\n',
     '            if False:  # 扰动\n'),
    ('V9 军团不认二次确认', LP,
     '            if _why and not self._is_reconfirmed(tool, args, wave):\n',
     '            if _why:  # 扰动\n'),
    ('V10 军团外泄不走二次确认', LP,
     '                    "egress_payload", needs_auth=True, needs_reconfirm=True)\n',
     '                    "egress_payload", needs_auth=True, needs_reconfirm=False)  # 扰动\n'),
    ('V11 军团账本不记被拦搜索', LP,
     '        elif tool in EGRESS_QUERY_TOOLS and egress_reason(tool, args):\n',
     '        elif False:  # 扰动\n'),
    ('V12 审计摘要不打码', TA,
     '                v = _mask_value(v)   # v4.334.0：先打码再截断（截断可能切断密钥让规则失配）\n',
     '                pass  # 扰动\n'),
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
    files = [RK, PM, LP, TA]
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
