# -*- coding: utf-8 -*-
"""v4.334.0 扰动·R：P1-14 收尾（自动记忆在核验之后提交）。

逐条改坏源码，tests/test_memory_hold_334.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
AM = os.path.join(ROOT, "agent_memory_mixin.py")
UA = os.path.join(ROOT, "ui_audit_mixin.py")
UI = os.path.join(ROOT, "ui.py")
JUDGE = os.path.join(ROOT, "tests", "test_memory_hold_334.py")

CASES = [
    ('V1 不暂存当场写', AM,
     '        if callable(getattr(mw, "_commit_staged_memory", None)):\n',
     '        if False:  # 扰动\n'),
    ('V2 一律暂存', AM,
     '        if callable(getattr(mw, "_commit_staged_memory", None)):\n',
     '        if True:  # 扰动\n'),
    ('V3 扣留不生效', AM,
     '        if hold_reason:\n            results = [dict(v, decision="pending", reason=hold_reason)\n',
     '        if False:  # 扰动\n            results = [dict(v, decision="pending", reason=hold_reason)\n'),
    ('V4 不看 critical', UA,
     '                    and str(m.get("warn_severity") or "critical") == "critical"):\n',
     '                    ):  # 扰动\n'),
    ('V5 不按轮次截断', UA,
     '            if m.get("role") == "user" and not m.get("_internal"):\n                break\n',
     ''),
    ('V6 出错就正常写', UA,
     '            hold = "核验结果读取失败，自动提取的记忆先放待确认区"\n',
     '            hold = ""  # 扰动\n'),
    ('V7 不清暂存', UA,
     '        w._memory_staged = None\n',
     '        pass  # 扰动\n'),
    # v4.343：记忆提交外移为 finish_audit_memory，锚点同步；删掉它 → R4 i_mem=-1 翻红。
    ('V8 ui.py 不提交', UI,
     '            _audit_warn_count, _ = self.finish_audit_memory(w, _audit_failed)\n',
     ''),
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
    files = [AM, UA, UI]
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
