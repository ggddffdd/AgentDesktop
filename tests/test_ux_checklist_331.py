# -*- coding: utf-8 -*-
"""v4.331.0 判据：任务清单对用户可见（多步任务开头的计划，执行中逐项打勾）。

C1 agent_loop.checklist_keys / checklist_snapshot：条目与 build_plan 同口径；状态只读账本
   （done 必须 succeeded 且产物文件在；失败 / 进行中 / 产物不在 / 未做 各有状态）。
C2 接线：_loop_start 注入计划时推一次清单；工具开始标「进行中」、记完账推最新状态；
   不在清单里的工具不推；没注入计划不推；宿主没有信号不崩。
C3 ui_focus.checklist_text / checklist_unfinished 纯文本与中文名。
C4 ui_focus_host：收到清单 → 进度条可见并显示清单；收尾时清单收起，有没完成的项就 toast 提醒；
   清单标签按纯文本显示。
C5 静态：AgentWorker 有 plan_update 信号；ui.py 接线带 worker 身份门控；红线。
"""
import os
import sys
import tempfile
import types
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


def _read(fn):
    with open(os.path.join(ROOT, fn), encoding="utf-8-sig") as f:
        return f.read()


def _states(items):
    return [(i.get("tool"), i.get("state")) for i in (items or [])]


class _Sig(object):
    def __init__(self):
        self.got = []

    def emit(self, *a):
        self.got.append(a[0] if len(a) == 1 else a)


def part_pure():
    print("-- C1 清单状态（只读账本）--")
    import agent_loop as AL
    import task_state as TS
    check("C1 硬要求按顺序去重", AL.checklist_keys(["a", "a", " ", "b"]) == ["a", "b"])
    dag = types.SimpleNamespace(nodes=[types.SimpleNamespace(tool="video_gen"),
                                       types.SimpleNamespace(tool="write_file")])
    check("C1 有 DAG 时按节点", AL.checklist_keys(["x"], dag=dag) == ["video_gen", "write_file"])
    t = TS.TaskState("搜一下并保存", ["web_search", "write_file"])
    keys = AL.checklist_keys(t.required_tools)
    check("C1 初始全部未做", _states(AL.checklist_snapshot(keys, t))
          == [("web_search", "todo"), ("write_file", "todo")])
    check("C1 进行中", _states(AL.checklist_snapshot(keys, t, running={"web_search"}))[0]
          == ("web_search", "running"))
    t.record_tool("web_search", {}, "x", ok=False)
    check("C1 失败", _states(AL.checklist_snapshot(keys, t))[0] == ("web_search", "failed"))
    t.record_tool("web_search", {}, "x", ok=True)
    check("C1 先败后成算完成", _states(AL.checklist_snapshot(keys, t))[0] == ("web_search", "done"))
    gone = os.path.join(tempfile.gettempdir(), "ck331_not_exist_%d.md" % os.getpid())
    t.record_tool("write_file", {"path": gone}, "已写入", ok=True)
    check("C1 报成功但文件不在 ≠ 完成", _states(AL.checklist_snapshot(keys, t))[1] == ("write_file", "missing"))
    check("C1 重试中显示进行中", _states(AL.checklist_snapshot(keys, t, running={"write_file"}))[1]
          == ("write_file", "running"))
    t2 = TS.TaskState("x", ["web_search", "write_file"])
    real = tempfile.NamedTemporaryFile(delete=False, suffix=".md")
    real.close()
    t2.record_tool("write_file", {"path": real.name}, "已写入", ok=True)
    check("C1 文件在才算完成", _states(AL.checklist_snapshot(keys, t2))[1] == ("write_file", "done"))
    os.remove(real.name)
    check("C1 空 / None 不崩", AL.checklist_snapshot(None, t) == [] and isinstance(AL.checklist_snapshot(keys, None), list))


def part_wiring():
    print("-- C2 接线 --")
    import agent_loop as AL
    import task_state as TS
    from agent_loop_mixin import AgentLoopMixin
    from agent_task_mixin import AgentTaskMixin

    class _S(AgentLoopMixin, AgentTaskMixin):
        def __init__(self, ts, with_sig=True):
            self.messages = []
            self._tstate = ts
            self._loop = None
            self._force_next = False
            self.stream_commit = _Sig()
            if with_sig:
                self.plan_update = _Sig()

        def _emit_status(self, t):
            pass

    s = _S(TS.TaskState("搜一下并保存", ["web_search", "write_file"]))
    check("C2 注入计划仍返回 True", s._loop_start(AL) is True)
    got = s.plan_update.got
    check("C2 注入计划时推一次清单", len(got) == 1 and _states(got[0])
          == [("web_search", "todo"), ("write_file", "todo")], got)
    s._checklist_running("web_search", True)
    check("C2 工具开始标进行中", got and _states(got[-1])[0] == ("web_search", "running"), got[-1:])
    s._tstate_record(TS, "web_search", {"arguments": "{}"}, "搜索结果", [], lambda n, r: False)
    check("C2 记完账推完成", got and _states(got[-1])[0] == ("web_search", "done"), got[-1:])
    n = len(got)
    s._checklist_running("read_file", True)
    s._tstate_record(TS, "read_file", {"arguments": "{}"}, "内容", [], lambda n, r: False)
    check("C2 不在清单里的工具不推", len(got) == n, len(got) - n)
    s._tstate_record(TS, "write_file", {"arguments": "{}"}, "拒绝：x", [], lambda n, r: True)
    check("C2 失败也推", got and _states(got[-1])[1] == ("write_file", "failed"), got[-1:])
    one = _S(TS.TaskState("只搜", ["web_search"]))
    one._loop_start(AL)
    one._checklist_running("web_search", True)
    check("C2 没注入计划不推", one.plan_update.got == [], one.plan_update.got)
    bare = _S(TS.TaskState("x", ["web_search", "write_file"]), with_sig=False)
    ok = bare._loop_start(AL)
    check("C2 宿主没有信号不崩", ok is True and bare._checklist_running("web_search", True) is False)
    try:
        from agent_exec_mixin import AgentExecMixin

        class _E(AgentExecMixin):
            def __init__(self):
                self.tool_started = _Sig()
                self.calls = []

            def _checklist_running(self, name, running=True):
                self.calls.append((name, running))

        e = _E()
        e._emit_tool_started("web_search", {}, 0, 1)
        check("C2 工具开始信号处调用清单标记", e.calls == [("web_search", True)] and e.tool_started.got, e.calls)
    except Exception as ex:
        check("C2 工具开始信号处调用清单标记", False, repr(ex))


def part_text():
    print("-- C3 显示文本 --")
    import ui_focus as F
    nm = {"web_search": "联网搜索", "write_file": "写入文件"}
    items = [{"tool": "web_search", "state": "done"}, {"tool": "write_file", "state": "missing"},
             {"tool": "video_gen", "state": "failed"}, {"tool": "image_gen", "state": "running"}]
    txt = F.checklist_text(items, nm)
    check("C3 标题带完成数", txt.startswith("任务清单 · 完成 1/4"), txt)
    check("C3 用中文名", "联网搜索" in txt and "写入文件" in txt, txt)
    check("C3 各状态有说明", "文件不在" in txt and "失败" in txt and "进行中" in txt, txt)
    check("C3 空清单返回空串", F.checklist_text([], nm) == "" and F.checklist_text(None) == "")
    check("C3 没完成的项", F.checklist_unfinished(items, nm) == ["写入文件", "video_gen", "image_gen"],
          F.checklist_unfinished(items, nm))
    check("C3 坏条目跳过", F.checklist_text([{"x": 1}, "s"]) == "")


class _W(object):
    def __init__(self):
        self.visible = None
        self.text = ""

    def setVisible(self, v):
        self.visible = bool(v)

    def isVisible(self):
        return bool(self.visible)

    def setText(self, t):
        self.text = t


def part_host():
    print("-- C4 输入框上方清单 --")
    import ui_focus_host as H

    class _Host(H.FocusChromeMixin):
        _TOOL_NAME_MAP = {"web_search": "联网搜索", "write_file": "写入文件"}

        def __init__(self):
            self._tool_prog_state = {"total": 0, "done": 0, "running": "", "log": []}
            self._tool_progress = _W()
            self._tool_progress_label = _W()
            self._tool_progress_detail = _W()
            self.fake_label = _W()

        def _ensure_plan_label(self):
            self._plan_label = self.fake_label
            return self.fake_label

    h = _Host()
    h._on_plan_update([{"tool": "web_search", "state": "done"},
                       {"tool": "write_file", "state": "todo"}])
    check("C4 收到清单后进度条可见", h._tool_progress.visible is True)
    check("C4 显示清单", "任务清单 · 完成 1/2" in h.fake_label.text and "写入文件" in h.fake_label.text,
          h.fake_label.text)
    with mock.patch.object(H, "toast") as t:
        h._clear_tool_progress()
        called = t.call_args[0][0] if t.call_args else ""
    check("C4 收尾有没完成项会提醒", "没完成" in called and "写入文件" in called, called)
    check("C4 收尾后清单收起", h.fake_label.visible is False and not getattr(h, "_plan_items", None))
    with mock.patch.object(H, "toast") as t:
        h._clear_tool_progress()
        check("C4 已清空不重复提醒", not t.called)
    h._on_plan_update([{"tool": "web_search", "state": "done"}])
    with mock.patch.object(H, "toast") as t:
        h._clear_tool_progress()
        check("C4 全部完成不提醒", not t.called)
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QFrame, QVBoxLayout
        app = QApplication.instance() or QApplication([])

        class _Real(H.FocusChromeMixin):
            pass
        r = _Real()
        r._tool_progress = QFrame()
        QVBoxLayout(r._tool_progress)
        lbl = r._ensure_plan_label()
        check("C4 清单标签插在进度条最上面", r._tool_progress.layout().indexOf(lbl) == 0)
        check("C4 清单标签按纯文本显示", lbl.textFormat() == Qt.PlainText)
        check("C4 标签只建一次", r._ensure_plan_label() is lbl)
        del app
    except Exception as ex:
        check("C4 真实控件", False, repr(ex))


def part_static():
    print("-- C5 静态 --")
    ag = _read("agent.py")
    check("C5 AgentWorker 有 plan_update 信号", "    plan_update = Signal(list)" in ag)
    ui = _read("ui.py")
    i = ui.find("w.plan_update.connect(")
    seg = ui[i:i + 260] if i >= 0 else ""
    check("C5 ui.py 接上清单信号", "_on_plan_update" in seg, seg[:80])
    check("C5 接线带 worker 身份门控", "_worker_event_is_current(self, _w)" in seg)
    check("C5 agent.py < 2400 行", len(ag.splitlines()) < 2400, len(ag.splitlines()))
    check("C5 ui.py < 10000 行", len(ui.splitlines()) < 10000, len(ui.splitlines()))


def main():
    for part in (part_pure, part_wiring, part_text, part_host, part_static):
        try:
            part()
        except Exception as e:
            check(part.__name__ + " 运行", False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
