# -*- coding: utf-8 -*-
"""v4.333.0 判据：「恢复上一版」之后让模型知道文件变回去了 + 执行记录里的芯片也能恢复。

E1 ui_msg._build_api_history：role=file_event 挂到它之前那条回答末尾（不新增消息）；
   带路径与备份时间；没有前一条回答 / 不是 restored / 没路径 一律不挂；最多 5 条取最近；
   与审计结论共存；tool_calls 配对不受影响；file_event 本身不进 API。
E2 ui_focus_host._restore_artifact：恢复成功才在当前会话追加 file_event（工作区相对路径、
   备份时间、回执文本），落盘并追加到聊天页；取消 / 恢复失败不追加；没有会话不崩。
E3 TaskContainerMixin._fmt_plain_message：file_event 显示成一行说明（转义），不是助手气泡。
E4 任务执行记录里的工具芯片带「恢复上一版」（v4.332 只接了正式气泡层，执行记录漏了）。
全部在临时目录里跑（替换 tools.WORKSPACE_DIR），不碰真实工作区。
"""
import os
import shutil
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_p = _f = 0


def check(name, cond, detail=""):
    global _p, _f
    if cond:
        _p += 1
        print("  [OK] " + name)
    else:
        _f += 1
        print("  [FAIL] " + name + (("  <- " + str(detail)) if detail else ""))


def _ev(path, when="12-10 23:38:14", event="restored"):
    return {"role": "file_event", "event": event, "path_display": path,
            "backup_time": when, "content": "已把 a.md 恢复成…"}


BASE = [{"role": "user", "content": "写个文件"}, {"role": "assistant", "content": "写好了"}]


def part_history():
    print("-- E1 发给模型的历史 --")
    import ui_msg as M
    BH = M._build_api_history
    out = BH(BASE + [_ev("notes/a.md"), {"role": "user", "content": "接着改"}])
    check("E1 不新增消息", [m["role"] for m in out] == ["user", "assistant", "user"],
          [m["role"] for m in out])
    c = out[1]["content"] if len(out) > 1 else ""
    check("E1 挂在前一条回答末尾", c.startswith("写好了") and "notes/a.md" in c
          and "12-10 23:38:14" in c, c)
    check("E1 写明不是用户发言、要先重读", "非用户发言" in c and "read_file" in c, c)
    check("E1 file_event 本身不进 API", all(m.get("role") != "file_event" for m in out))
    check("E1 没有前一条回答不挂", BH([_ev("a.md")] + BASE)[1]["content"] == "写好了")
    check("E1 不是 restored 不挂", BH(BASE + [_ev("a.md", event="x")])[1]["content"] == "写好了")
    check("E1 没路径不挂", BH(BASE + [_ev("")])[1]["content"] == "写好了")
    c7 = BH(BASE + [_ev("f%d.md" % i) for i in range(7)])[1]["content"]
    check("E1 最多 5 条且取最近", c7.count("- 把") == 5 and "f6.md" in c7 and "f1.md" not in c7,
          c7.count("- 把"))
    aw = {"role": "audit_warn", "content": "疑似编造X", "warn_severity": "critical"}
    ca = BH(BASE + [aw, _ev("a.md")])[1]["content"]
    check("E1 与审计结论共存", "疑似编造X" in ca and "a.md" in ca, ca)
    check("E1 没有备份时间也说得通", "更早的版本" in BH(BASE + [_ev("a.md", when="")])[1]["content"])
    tc = [{"role": "user", "content": "x"},
          {"role": "assistant", "content": "",
           "tool_calls": [{"id": "c1", "type": "function",
                           "function": {"name": "write_file", "arguments": "{}"}}]},
          {"role": "tool", "tool_call_id": "c1", "content": "ok"},
          {"role": "assistant", "content": "done"}, _ev("a.md")]
    ot = BH(tc)
    check("E1 tool_calls 配对不受影响", [m["role"] for m in ot] == ["user", "assistant", "tool", "assistant"]
          and ot[1].get("tool_calls") and "a.md" in ot[3]["content"] and "a.md" not in ot[1]["content"],
          [(m["role"], m.get("content", "")[-12:]) for m in ot])


class _Dlg(object):
    answer = True

    def __init__(self, parent=None):
        pass

    def set_batch(self, title, items):
        pass

    def exec(self):
        return 0

    def result(self):
        return _Dlg.answer


class _Sess(object):
    def __init__(self):
        self.messages = list(BASE)


class _Store(object):
    def __init__(self):
        self.sess = _Sess()
        self.saved = 0

    def active(self):
        return self.sess

    def save(self):
        self.saved += 1


class _View(object):
    def __init__(self):
        self.html = []

    def append(self, h):
        self.html.append(h)


class _Lbl(object):
    def setText(self, t):
        self.text = t


def part_host(T, ws):
    print("-- E2 恢复后在会话里留记录 --")
    import ui_focus_host as H
    sub = os.path.join(ws, "sub")
    os.makedirs(sub, exist_ok=True)
    T.tool_write_file(ws, os.path.join("sub", "h.md"), "原样")
    T.tool_write_file(ws, os.path.join("sub", "h.md"), "改坏了")
    target = os.path.join(sub, "h.md")

    class _Host(H.FocusChromeMixin):
        def __init__(self, with_store=True):
            self._busy = False
            self.status_label = _Lbl()
            self.chat_view = _View()
            if with_store:
                self.store = _Store()

        def _artifact_roots(self):
            return [ws]

        def _fmt_single_message(self, m, idx=None):
            return "<row %s>" % m.get("role")

    h = _Host()
    with mock.patch("ui_widgets.ConfirmDialog", _Dlg), mock.patch.object(H, "toast"):
        _Dlg.answer = False
        h._restore_artifact(target)
        check("E2 取消不留记录", len(h.store.sess.messages) == len(BASE))
        _Dlg.answer = True
        ok = h._restore_artifact(target)
        msgs = h.store.sess.messages
        rec = msgs[-1] if msgs else {}
        check("E2 恢复成功追加 file_event", ok and rec.get("role") == "file_event"
              and rec.get("event") == "restored", rec)
        check("E2 存工作区相对路径", rec.get("path_display") == os.path.join("sub", "h.md"),
              rec.get("path_display"))
        check("E2 带备份时间与回执", bool(rec.get("backup_time")) and "恢复" in str(rec.get("content")), rec)
        check("E2 落盘并追加到聊天页", h.store.saved >= 1 and h.chat_view.html[-1:] == ["<row file_event>"],
              (h.store.saved, h.chat_view.html[-1:]))
        n = len(msgs)
        with mock.patch.object(H.ui_focus, "resolve_artifact", return_value=target), \
                mock.patch("tools.restore_backup", return_value=(False, "恢复失败：模拟")):
            h._restore_artifact(target)
        check("E2 恢复失败不留记录", len(h.store.sess.messages) == n)
        bare = _Host(with_store=False)
        ok2 = bare._restore_artifact(target)
        check("E2 没有会话也能恢复、不崩", ok2 is True)


def part_render():
    print("-- E3 / E4 显示 --")
    import ui_task_container_mixin as TC

    class _H(TC.TaskContainerMixin):
        _TOOL_NAME_MAP = {"write_file": "写入文件"}

        def _artifact_restorable(self, p):
            return True

    h = _H()
    html = h._fmt_plain_message({"role": "file_event", "content": "已把 <b>a.md</b> 恢复"}, 5)
    check("E3 显示成一行说明", "已把" in html and "msg-row" not in html and 'id="msg_5"' in html, html[:160])
    check("E3 内容转义", "&lt;b&gt;" in html and "<b>a.md" not in html, html[:160])
    tl = {"role": "tool_log", "name": "write_file", "args": {"path": "notes/a.md"},
          "result": "已写入 3 字符到 notes/a.md", TC.TASK_KEY: "t1"}
    row = TC.task_log_row_html(tl, 3, "t1", "{}", restorable=lambda p: True)
    check("E4 执行记录行能带恢复入口", "app://restore/" in row, row[:200])
    check("E4 默认不带", "app://restore/" not in TC.task_log_row_html(tl, 3, "t1", "{}"))
    one = h._fmt_single_message(tl, 3)
    check("E4 增量渲染的执行记录带恢复入口", "app://restore/" in one, one[:200])
    full = h._build_parts([{"role": "user", "content": "写", TC.TASK_KEY: "t1"}, tl])
    full = "".join(full) if isinstance(full, (list, tuple)) else str(full)
    check("E4 全量重建的执行记录带恢复入口", "app://restore/" in full, full[:200])


def main():
    import tools as T
    ws = tempfile.mkdtemp(prefix="fe333_")
    old = T.WORKSPACE_DIR
    T.WORKSPACE_DIR = ws
    try:
        for part in (part_history, lambda: part_host(T, ws), part_render):
            try:
                part()
            except Exception as e:
                check("运行", False, repr(e))
    finally:
        T.WORKSPACE_DIR = old
        shutil.rmtree(ws, ignore_errors=True)
    with open(os.path.join(ROOT, "ui.py"), encoding="utf-8-sig") as f:
        check("ui.py < 10000 行", len(f.read().splitlines()) < 10000)
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
