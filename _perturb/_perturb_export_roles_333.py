# -*- coding: utf-8 -*-
"""v4.333.0 扰动·X：导出对话的署名。

逐条改坏源码，tests/test_export_roles_333.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
TC = os.path.join(ROOT, "ui_task_container_mixin.py")
UI = os.path.join(ROOT, "ui_export_mixin.py")  # v4.336.0：导出族已从 ui.py 外移
JUDGE = os.path.join(ROOT, "tests", "test_export_roles_333.py")

CASES = [
    ('V1 文件恢复署名助手', TC,
     '"file_event": "系统记录", "plan_checklist": "任务清单"}\n',
     '"file_event": "助手", "plan_checklist": "任务清单"}  # 扰动\n'),
    ('V2 未知角色署名助手', TC,
     '    return EXPORT_WHO.get(role, "系统记录")\n',
     '    return EXPORT_WHO.get(role, "助手")  # 扰动\n'),
    ('V3 HTML 导出退回旧署名', UI,
     '                who = self._export_who(m)   # v4.333.0：不再把非用户消息都署名「助手」\n',
     '                who = "你" if m["role"] == "user" else "助手"  # 扰动\n'),
    ('V4 Markdown 导出退回旧署名', UI,
     '                who = self._export_who(m)   # v4.333.0\n                content = m.get("content", "")\n                if isinstance(content, list):\n                    content = self._extract_text(m)\n                lines.append(',
     '                who = "你" if m["role"] == "user" else "助手"  # 扰动\n                content = m.get("content", "")\n                if isinstance(content, list):\n                    content = self._extract_text(m)\n                lines.append('),
    ('V5 Word 导出退回旧署名', UI,
     '                who = self._export_who(m)   # v4.333.0\n                p = doc.add_paragraph()\n',
     '                who = "你" if m["role"] == "user" else "助手"  # 扰动\n                p = doc.add_paragraph()\n'),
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
    files = [TC, UI]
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
