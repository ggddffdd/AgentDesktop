# -*- coding: utf-8 -*-
"""v4.332.0 扰动：文件芯片「恢复上一版」（备份查找 / 恢复边界 / 撤回 / 芯片入口）。

逐条改坏源码，tests/test_ux_restore_332.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
TL = os.path.join(ROOT, "tools.py")
UI = os.path.join(ROOT, "ui.py")
UF = os.path.join(ROOT, "ui_focus.py")
UH = os.path.join(ROOT, "ui_focus_host.py")
TC = os.path.join(ROOT, "ui_task_container_mixin.py")
JUDGE = os.path.join(ROOT, "tests", "test_ux_restore_332.py")

CASES = [
    ('V1 备份名不带路径标记', TL,
     '        dst = os.path.join(bdir, "%s_%s_%s" % (stamp, _backup_tag(p), os.path.basename(p)))\n',
     '        dst = os.path.join(bdir, "%s_%s" % (stamp, os.path.basename(p)))  # 扰动\n'),
    ('V2 查找不按路径标记过滤', TL,
     '        names = sorted(x for x in os.listdir(bdir) if x[:1].isdigit() and tag in x)\n',
     '        names = sorted(x for x in os.listdir(bdir) if x[:1].isdigit())  # 扰动\n'),
    ('V3 恢复前不备份当前内容', TL,
     '            cur_bk, cur_err = _backup_before_overwrite(p)\n',
     '            cur_bk, cur_err = "", ""  # 扰动\n'),
    ('V4 当前内容备份失败也恢复', TL,
     '            if cur_err:\n                os.remove(tmp)\n',
     '            if False:  # 扰动\n                os.remove(tmp)\n'),
    ('V5 不拦受保护文件', TL,
     '        if _g304.is_protected_runtime_path(p, WORKSPACE_DIR) or _is_sensitive_file(p):\n            return False, "拒绝：受保护文件',
     '        if False:  # 扰动\n            return False, "拒绝：受保护文件'),
    ('V6 不拦工作区外', TL,
     '        if _within_roots(p, _tool_roots(APP_DIR)) is None:\n            return False, "拒绝：只能恢复工作区里的文件"\n',
     '        if False:  # 扰动\n            return False, "拒绝：只能恢复工作区里的文件"\n'),
    ('V7 不拦备份目录', TL,
     '        if _in_backup_dir(p):\n            return False, "拒绝：不能恢复备份目录里的文件"\n',
     '        if False:  # 扰动\n            return False, "拒绝：不能恢复备份目录里的文件"\n'),
    ('V8 write_file 能写进备份目录', TL,
     '    if _in_backup_dir(p):   # v4.332.0：备份只能经「恢复上一版」用，不让模型改写\n',
     '    if False:  # 扰动\n'),
    ('V9 清理把别的文件也删了', TL,
     '            olds = sorted(os.path.join(bdir, x) for x in os.listdir(bdir)\n                          if x[:1].isdigit())   # 只清时间戳开头的备份，别的文件不动\n',
     '            olds = sorted(os.path.join(bdir, x) for x in os.listdir(bdir))  # 扰动\n'),
    ('V10 备份路径当产物', UF,
     '            if ".write_backups" in path:   # v4.330 回执里的备份路径不是产物\n                continue\n',
     ''),
    ('V11 芯片总有恢复入口', UF,
     '            _can = bool(restorable(path)) if restorable is not None else False\n',
     '            _can = True  # 扰动\n'),
    ('V12 芯片永远没有恢复入口', UF,
     '        if _can:\n            parts.append(',
     '        if False:  # 扰动\n            parts.append('),
    ('V13 任务进行中也恢复', UH,
     '        if getattr(self, "_busy", False):\n            toast("任务还在进行',
     '        if False:  # 扰动\n            toast("任务还在进行'),
    ('V14 取消也恢复', UH,
     '        if not dlg.result():\n            return False\n        ok, msg = _tools.restore_backup(path)\n',
     '        ok, msg = _tools.restore_backup(path)  # 扰动\n'),
    ('V15 实时芯片不传 restorable', UH,
     '        html = ui_focus.chip_html([key], restorable=self._artifact_restorable)\n',
     '        html = ui_focus.chip_html([key])  # 扰动\n'),
    ('V16 ui.py 不处理 restore:', UI,
     '        if s.startswith("restore:"):  # v4.332.0：文件芯片「恢复上一版」\n            self._restore_artifact(urllib.parse.unquote(s[len("restore:"):]))\n            return\n',
     ''),
    ('V17 历史渲染不传 restorable', TC,
     '                name, m.get("args", ""), result),\n                restorable=getattr(self, "_artifact_restorable", None))\n',
     '                name, m.get("args", ""), result))  # 扰动\n'),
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
    files = [TL, UI, UF, UH, TC]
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
