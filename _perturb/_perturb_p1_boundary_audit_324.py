# -*- coding: utf-8 -*-
"""v4.324.0 扰动：审计结论回灌 / 默认不可信 / web_fetch 外泄闸。

逐条改坏源码，tests/test_p1_boundary_audit_324.py 必须翻红。零哑弹。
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
UB = os.path.join(ROOT, "untrusted_boundary.py")
RK = os.path.join(ROOT, "risk.py")
PM = os.path.join(ROOT, "permissions.py")
AG = os.path.join(ROOT, "agent.py")
LG = os.path.join(ROOT, "legion_permissions.py")
JUDGE = os.path.join(ROOT, "tests", "test_p1_boundary_audit_324.py")

CASES = [
    ('R1 审计结论不回灌', UM,
     '            if _note and _ai is not None:\n',
     '            if False:  # 扰动：不回灌\n'),
    ('R2 info 也回灌', UM,
     '    if str(m.get("warn_severity") or "critical") != "critical":\n        return ""\n',
     '    pass  # 扰动：info 也回灌\n'),
    ('R3 先挂后裁（结论被削）', UM,
     '    cleaned = _apply_audit_feedback(cleaned, _audit_notes)\n    cleaned = _apply_file_events(',
     '    cleaned = _apply_file_events('),  # v4.333.0：锚点随文件改动记录的插入同步
    ('R4 不限条数', UM,
     '        lines.extend("- " + x for x in notes[:AUDIT_FEEDBACK_MAX])\n',
     '        lines.extend("- " + x for x in notes)  # 扰动：不限条数\n'),
    ('R5 退回默认可信', UB,
     '    return n in _UNTRUSTED_EXACT or not is_trusted_tool(n)\n',
     '    return n in _UNTRUSTED_EXACT  # 扰动：默认可信\n'),
    ('R6 白名单失效（全包）', UB,
     '    return bool(t) and (t in _TRUSTED_EXACT\n',
     '    return False and (t in _TRUSTED_EXACT  # 扰动\n'),
    ('R7 外泄判据不查密钥', RK,
     '    if _EGRESS_SECRET_RE.search(decoded):\n',
     '    if False:  # 扰动：不查密钥\n'),
    ('R8 外泄判据不查编码块', RK,
     '        if _EGRESS_BLOB_RE.search(seg):\n',
     '        if False:  # 扰动：不查编码块\n'),
    ('R9 外泄闸不接进 decide', PM,
     '        _egress = self._egress_payload_decision(name, _a)\n',
     '        _egress = None  # 扰动：不接外泄闸\n'),
    ('R10 外泄闸恒不触发', PM,
     '        if not _why:\n            return None\n',
     '        if True:  # 扰动：外泄闸失效\n            return None\n'),
    ('R11 egress_payload 不进强制确认', AG,
     '    "egress_payload",       # v4.324.0 P1-17：web_fetch 网址夹带数据，「全部信任」也要问\n',
     '    # 扰动：删 egress_payload\n'),
    ('R12 主账本不记 web_fetch', PM,
     '            _audit_egress(self, _name, _args, dec, _intent)  # v4.324.0 P1-17\n',
     '            pass  # 扰动：不记联网读取\n'),
    ('R13 军团账本不记 web_fetch', LG,
     '        if risk != RiskClass.READ or tool in EGRESS_AUDIT_TOOLS:\n',
     '        if risk != RiskClass.READ:  # 扰动\n'),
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
    files = [UM, UB, RK, PM, AG, LG]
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
