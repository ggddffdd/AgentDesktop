# -*- coding: utf-8 -*-
"""v4.333.0 判据·Q：同一工具并发时，清单「进行中」要等最后一次记完账才清掉。

Q1 _loop_start 后进行中记录是计数（dict）。
Q2 同一工具开始两次、第一次失败 → 仍显示进行中；第二次成功 → 完成；进行中记录清空。
Q3 多记一次账不会留下负数（不会一直显示进行中）。
"""
import json
import os
import shutil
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


def _finish(parts):
    for part in parts:
        try:
            part()
        except Exception as e:
            check(part.__name__ + " 运行", False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


class _Sig(object):
    def __init__(self):
        self.got = []

    def emit(self, v):
        self.got.append(v)


def _host():
    import task_state as TS
    from agent_loop_mixin import AgentLoopMixin
    from agent_task_mixin import AgentTaskMixin

    class _S(AgentLoopMixin, AgentTaskMixin):
        def __init__(self):
            self.messages = []
            self._tstate = TS.TaskState("搜两次并保存", ["web_search", "write_file"])
            self._loop = None
            self._force_next = False
            self.stream_commit = _Sig()
            self.plan_update = _Sig()

        def _emit_status(self, t):
            pass
    return TS, _S()


def _state(s, tool):
    last = s.plan_update.got[-1] if s.plan_update.got else []
    return dict((i["tool"], i["state"]) for i in last).get(tool)


def part_count():
    import agent_loop as AL
    TS, s = _host()
    s._loop_start(AL)
    print("-- Q1 --")
    check("Q1 进行中记录是计数", isinstance(getattr(s, "_plan_running", None), dict),
          type(getattr(s, "_plan_running", None)))
    print("-- Q2 --")
    s._checklist_running("web_search", True)
    s._checklist_running("web_search", True)
    s._tstate_record(TS, "web_search", {"arguments": "{}"}, "超时", [], lambda n, r: True)
    check("Q2 第一次失败、另一次还在跑 → 进行中", _state(s, "web_search") == "running",
          _state(s, "web_search"))
    s._tstate_record(TS, "web_search", {"arguments": "{}"}, "结果", [], lambda n, r: False)
    check("Q2 第二次成功 → 完成", _state(s, "web_search") == "done", _state(s, "web_search"))
    check("Q2 进行中记录清空", not s._plan_running, s._plan_running)
    print("-- Q3 --")
    s._tstate_record(TS, "write_file", {"arguments": "{}"}, "拒绝：x", [], lambda n, r: True)
    s._checklist_running("write_file", False)
    check("Q3 多记一次账不留负数", "write_file" not in s._plan_running, s._plan_running)
    check("Q3 失败项不会一直显示进行中", _state(s, "write_file") == "failed", _state(s, "write_file"))


if __name__ == "__main__":
    sys.exit(_finish((part_count,)))
