# -*- coding: utf-8 -*-
"""v4.331.0 扰动：任务清单对用户可见（计划推给界面、逐项打勾、收尾提醒）。

逐条改坏源码，tests/test_ux_checklist_331.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
AG = os.path.join(ROOT, "agent.py")
AL = os.path.join(ROOT, "agent_loop.py")
LM = os.path.join(ROOT, "agent_loop_mixin.py")
TM = os.path.join(ROOT, "agent_task_mixin.py")
EM = os.path.join(ROOT, "agent_exec_mixin.py")
UI = os.path.join(ROOT, "ui.py")
UF = os.path.join(ROOT, "ui_focus.py")
UH = os.path.join(ROOT, "ui_focus_host.py")
JUDGE = os.path.join(ROOT, "tests", "test_ux_checklist_331.py")

CASES = [
    ('V1 删 plan_update 信号', AG,
     '    plan_update = Signal(list)         # v4.331.0：任务清单 [{tool, state}] -> 输入框上方逐项打勾\n',
     ''),
    ('V2 ui.py 不接清单信号', UI,
     '        w.plan_update.connect(lambda items, _w=w: (  # v4.331.0：任务清单\n            self._on_plan_update(items) if _worker_event_is_current(self, _w) else None))\n',
     ''),
    ('V3 注入计划后不推清单', LM,
     '                ts.required_tools if ts is not None else (), dag=dag)\n            self._emit_checklist()\n',
     '                ts.required_tools if ts is not None else (), dag=dag)\n            pass  # 扰动\n'),
    ('V4 产物不在也算完成', AL,
     '            if k in ok and k not in miss:\n',
     '            if k in ok:  # 扰动\n'),
    ('V5 失败显示成未做', AL,
     '            elif k in bad:\n                st = CHECK_FAILED\n',
     '            elif False:  # 扰动\n                st = CHECK_FAILED\n'),
    ('V6 不显示进行中', AL,
     '            elif k in run:\n                st = CHECK_RUNNING\n',
     '            elif False:  # 扰动\n                st = CHECK_RUNNING\n'),
    ('V7 记账后不推', TM,
     '                _ck(name, False)\n',
     '                pass  # 扰动\n'),
    ('V8 工具开始不标进行中', EM,
     '                _ck(name, True)\n',
     '                pass  # 扰动\n'),
    ('V9 不在清单里的工具也推', LM,
     '            if not keys or name not in keys:\n',
     '            if not keys:  # 扰动\n'),
    ('V10 有清单但进度条不显示', UH,
     '        bar.setVisible(bool(cap) or _has_plan)\n',
     '        bar.setVisible(bool(cap))  # 扰动\n'),
    ('V11 收尾不提醒没完成项', UH,
     '        if _left:\n',
     '        if False:  # 扰动\n'),
    ('V12 收尾不清空清单', UH,
     '        self._plan_items = []\n',
     '        pass  # 扰动\n'),
    ('V13 没完成项把完成的也算上', UF,
     '    return [nm.get(t, t) for t, s in _checklist_rows(items) if s != "done"]\n',
     '    return [nm.get(t, t) for t, s in _checklist_rows(items)]  # 扰动\n'),
    ('V14 清单标签按富文本', UH,
     '        lbl.setTextFormat(Qt.PlainText)\n',
     '        pass  # 扰动\n'),
    ('V15 ui 接线去掉身份门控', UI,
     '            self._on_plan_update(items) if _worker_event_is_current(self, _w) else None))\n',
     '            self._on_plan_update(items)))  # 扰动\n'),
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
    files = [AG, AL, LM, TM, EM, UI, UF, UH]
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
