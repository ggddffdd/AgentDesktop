# -*- coding: utf-8 -*-
"""v4.335.0 扰动·P：导出「含完整路径」。

逐条改坏源码，tests/test_export_paths_335.py 必须翻红。零哑弹。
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
UI = os.path.join(ROOT, "ui.py")
JUDGE = os.path.join(ROOT, "tests", "test_export_paths_335.py")

CASES = [
    ('V1 含完整路径也全打码', TC,
     '    if keep_paths:\n        # v4.335.0',
     '    if False:  # 扰动\n        # v4.335.0'),
    ('V2 含完整路径不打密钥', TC,
     '            out = _mask_secrets(s)\n            return out if isinstance(out, str) else "（内容未导出：脱敏失败）"\n        except Exception:\n            return "（内容未导出：脱敏失败）"\n    try:\n',
     '            return s  # 扰动\n        except Exception:\n            return "（内容未导出：脱敏失败）"\n    try:\n'),
    ('V3 不读开关', TC,
     '        return export_safe(value, keep_paths=bool(getattr(self, "_export_keep_paths", False)))\n',
     '        return export_safe(value)  # 扰动\n'),
    ('V4 开关默认开', TC,
     'getattr(self, "_export_keep_paths", False)',
     'getattr(self, "_export_keep_paths", True)'),
    ('V5 对话框没有选项', UI,
     '                   "PDF 文档 (*.pdf);;Word 文档 (*.docx);;纯文本 (*.txt);;"\n                   "Markdown（含完整路径）(*.md);;Word（含完整路径）(*.docx)")  # v4.335.0\n',
     '                   "PDF 文档 (*.pdf);;Word 文档 (*.docx);;纯文本 (*.txt)")  # 扰动\n'),
    ('V6 不复位', UI,
     '        finally:\n            self._export_keep_paths = False\n',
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
