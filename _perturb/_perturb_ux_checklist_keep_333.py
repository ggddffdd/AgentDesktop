# -*- coding: utf-8 -*-
"""v4.333.0 扰动·K：任务清单留在聊天记录。

逐条改坏源码，tests/test_ux_checklist_keep_333.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
UH = os.path.join(ROOT, "ui_focus_host.py")
TC = os.path.join(ROOT, "ui_task_container_mixin.py")
JUDGE = os.path.join(ROOT, "tests", "test_ux_checklist_keep_333.py")

CASES = [
    ('V1 收尾不存清单', UH,
     '        self._keep_checklist_record(getattr(self, "_plan_items", None))   # v4.333.0\n',
     ''),
    ('V2 空清单也存', UH,
     '            if not text:\n                return None\n            sess = None\n',
     '            sess = None  # 扰动\n'),
    ('V3 写进用户切到的会话', UH,
     '            pick = getattr(self, "_agent_write_session", None)\n',
     '            pick = None  # 扰动\n'),
    ('V4 清单盖任务章', UH,
     '            rec = {"role": "plan_checklist", "content": text,\n',
     '            rec = {"role": "plan_checklist", "content": text, "task_id": "t",  # 扰动\n'),
    ('V5 显示成助手气泡', TC,
     '        if m.get("role") == "plan_checklist":   # v4.333.0：本轮任务清单的最终状态\n',
     '        if False:  # 扰动\n'),
    ('V6 显示不转义', TC,
     '                      + html_mod.escape(str(m.get("content", ""))).replace("\\n", "<br>")\n',
     '                      + str(m.get("content", "")).replace("\\n", "<br>")  # 扰动\n'),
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
    files = [UH, TC]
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
