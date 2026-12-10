# -*- coding: utf-8 -*-
"""v4.333.0 扰动：恢复后让模型知道（file_event 记录 / 挂到回答末尾）+ 执行记录芯片能恢复。

逐条改坏源码，tests/test_ux_file_event_333.py 必须翻红。零哑弹。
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
UH = os.path.join(ROOT, "ui_focus_host.py")
TC = os.path.join(ROOT, "ui_task_container_mixin.py")
JUDGE = os.path.join(ROOT, "tests", "test_ux_file_event_333.py")

CASES = [
    ('V1 历史不认 file_event', UM,
     '        if role == "file_event":\n            # v4.333.0：用户在界面上恢复了文件——挂到它之前那条回答末尾\n',
     '        if False:  # 扰动\n'),
    ('V2 不挂到回答上', UM,
     '            _fi = _last_assistant_index(cleaned)\n',
     '            _fi = None  # 扰动\n'),
    ('V3 不调用挂载', UM,
     '    cleaned = _apply_file_events(cleaned, _file_notes)   # v4.333.0：排在审计结论之后\n',
     ''),
    ('V4 不查事件类型', UM,
     '    if m.get("event") != "restored":\n        return ""\n',
     ''),
    ('V5 没路径也挂', UM,
     '    p = " ".join(str(m.get("path_display") or "").split())\n    if not p:\n        return ""\n',
     '    p = " ".join(str(m.get("path_display") or "").split())  # 扰动\n'),
    ('V6 不限条数', UM,
     '        lines.extend("- " + x for x in notes[-FILE_EVENT_MAX:])\n',
     '        lines.extend("- " + x for x in notes)  # 扰动\n'),
    ('V7 不写先重读', UM,
     'FILE_EVENT_TAIL = ("这些文件现在的内容不是你之前写入的那一版；之后要读或改它们，"\n                   "先用 read_file 重新读取，不要凭记忆。")\n',
     'FILE_EVENT_TAIL = "（以上）"  # 扰动\n'),
    ('V8 恢复后不留记录', UH,
     '            self._note_file_restored(path, msg, _when)\n',
     '            pass  # 扰动\n'),
    ('V9 失败也留记录', UH,
     '        if ok:   # v4.333.0：会话里留一条记录，模型下一轮才知道文件变回去了\n',
     '        if True:  # 扰动\n'),
    ('V10 只存文件名', UH,
     '                    if not rel.startswith("..") and not os.path.isabs(rel):\n                        disp = rel\n',
     '                    pass  # 扰动\n'),
    ('V11 不追加到聊天页', UH,
     '                    if html:\n                        view.append(html)\n',
     '                    pass  # 扰动\n'),
    ('V12 不落盘', UH,
     '            try:\n                store.save()\n            except Exception:\n                pass\n            view = getattr',
     '            view = getattr'),
    ('V13 显示成助手气泡', TC,
     '        if m.get("role") == "file_event":   # v4.333.0：用户在界面上恢复了文件\n',
     '        if False:  # 扰动\n'),
    ('V14 显示不转义', TC,
     '                      + html_mod.escape("↺ " + str(m.get("content", ""))) + "</div></div>")\n',
     '                      + "↺ " + str(m.get("content", "")) + "</div></div>")  # 扰动\n'),
    ('V15 执行记录行不传 restorable', TC,
     '            restorable=restorable)   # v4.333.0：执行记录里的芯片也能「恢复上一版」\n',
     '            )  # 扰动\n'),
    ('V16 增量渲染不传 restorable', TC,
     '                m.get("name", ""), m.get("args", ""), m.get("result", "")),\n                restorable=getattr(self, "_artifact_restorable", None))\n',
     '                m.get("name", ""), m.get("args", ""), m.get("result", "")))  # 扰动\n'),
    ('V17 全量重建不传 restorable', TC,
     '                                  getattr(self, "_TOOL_NAME_MAP", None),\n                                  restorable=getattr(self, "_artifact_restorable", None))\n',
     '                                  getattr(self, "_TOOL_NAME_MAP", None))  # 扰动\n'),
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
    files = [UM, UH, TC]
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
