# -*- coding: utf-8 -*-
"""v4.330.0 扰动：写文件确认预览 / 覆盖前备份 / 确认框纯文本滚动。

逐条改坏源码，tests/test_ux_write_preview_330.py 必须翻红。零哑弹。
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
AG = os.path.join(ROOT, "agent.py")
TL = os.path.join(ROOT, "tools.py")
UW = os.path.join(ROOT, "ui_widgets.py")
JUDGE = os.path.join(ROOT, "tests", "test_ux_write_preview_330.py")

CASES = [
    ('V1 确认退回旧文案', AG,
     '            return "确认写入文件", tools.write_file_preview(\n                args.get("path", ""), args.get("content", ""))\n',
     '            return "确认写入文件", "路径：%s\\n内容长度：%d 字符" % (  # 扰动\n                args.get("path", ""), len(args.get("content", "")))\n'),
    ('V2 不查受保护文件', TL,
     '        if _is_sensitive_file(p):\n            out.append("⚠️ 这是本程序的受保护文件',
     '        if False:  # 扰动\n            out.append("⚠️ 这是本程序的受保护文件'),
    ('V3 不认内容相同', TL,
     '        if old == content:\n',
     '        if False:  # 扰动\n'),
    ('V4 不警告清空', TL,
     '        if not content.strip():\n            out.append("⚠️ 新内容是空的',
     '        if False:  # 扰动\n            out.append("⚠️ 新内容是空的'),
    ('V5 不警告缩短', TL,
     '        elif len(old_lines) >= 20 and len(new_lines) * 2 < len(old_lines):\n',
     '        elif False:  # 扰动\n'),
    ('V6 差异不截断', TL,
     '        out.extend("  " + _wp_clip(x) for x in diff[:WRITE_PREVIEW_MAX_LINES])\n',
     '        out.extend("  " + _wp_clip(x) for x in diff)  # 扰动\n'),
    ('V7 不备份', TL,
     '            _bk, _bk_err = _backup_before_overwrite(p)   # v4.330.0：覆盖前备份\n',
     '            _bk, _bk_err = "", ""  # 扰动\n'),
    ('V8 写完才备份', TL,
     '            _bk, _bk_err = _backup_before_overwrite(p)   # v4.330.0：覆盖前备份\n            os.replace(tmp, p)\n',
     '            os.replace(tmp, p)\n            _bk, _bk_err = _backup_before_overwrite(p)  # 扰动\n'),
    ('V9 不清旧备份', TL,
     '            for x in olds[:-WRITE_BACKUP_KEEP]:\n',
     '            for x in []:  # 扰动\n'),
    ('V10 确认框按富文本', UW,
     '        self._list.setTextFormat(Qt.PlainText)\n',
     '        pass  # 扰动\n'),
    ('V11 不限高', UW,
     '        self._list_box.setMaximumHeight(380)\n',
     '        pass  # 扰动\n'),
    ('V12 新建不给开头', TL,
     '            out.append("新建文件：%d 字符，%d 行" % (len(content), len(new_lines)))\n            out.extend(_wp_head(new_lines, len(new_lines)))\n',
     '            out.append("新建文件：%d 字符，%d 行" % (len(content), len(new_lines)))  # 扰动\n'),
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
    files = [AG, TL, UW]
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
