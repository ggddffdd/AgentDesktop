# -*- coding: utf-8 -*-
"""v4.333.0 判据·K：任务清单在任务结束后留在聊天记录里。

K1 收尾时把最终清单存进本轮钉住的会话（不是用户后来切到的会话）；空清单不存；
   没有钉住会话的宿主退回 store.active()；没有会话不崩。
K2 显示成回答下面的一块纯文本（转义、换行），不是助手气泡；全量重建时排在最终答复之后。
K3 不发给模型。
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


class _W(object):
    def __init__(self):
        self.visible = None
        self.text = ""

    def setVisible(self, v):
        self.visible = bool(v)

    def setText(self, t):
        self.text = t


class _Sess(object):
    def __init__(self):
        self.messages = []


ITEMS = [{"tool": "web_search", "state": "done"}, {"tool": "write_file", "state": "failed"}]


def part_keep():
    print("-- K1 收尾存清单 --")
    import ui_focus_host as H

    class _Host(H.FocusChromeMixin):
        _TOOL_NAME_MAP = {"web_search": "联网搜索", "write_file": "写入文件"}

        def __init__(self, bound=True):
            self._tool_prog_state = {}
            self._tool_progress = _W()
            self._plan_label = _W()
            self.a, self.b = _Sess(), _Sess()
            self.store = types.SimpleNamespace(active=lambda: self.b)
            if bound:
                self._agent_write_session = lambda worker=None: self.a

    h = _Host()
    h._plan_items = list(ITEMS)
    with mock.patch.object(H, "toast"):
        h._clear_tool_progress()
    rec = h.a.messages[-1] if h.a.messages else {}
    check("K1 存进本轮钉住的会话", rec.get("role") == "plan_checklist", h.a.messages)
    check("K1 没写进用户切到的会话", h.b.messages == [], h.b.messages)
    check("K1 内容是最终清单", "任务清单 · 完成 1/2" in str(rec.get("content"))
          and "写入文件" in str(rec.get("content")), rec.get("content"))
    check("K1 保留每项状态", rec.get("items") == ITEMS, rec.get("items"))
    check("K1 不盖任务章（不进折叠记录）", "task_id" not in rec)
    with mock.patch.object(H, "toast"):
        h._clear_tool_progress()
    check("K1 空清单不存", len(h.a.messages) == 1, len(h.a.messages))
    h2 = _Host(bound=False)
    h2._plan_items = list(ITEMS)
    with mock.patch.object(H, "toast"):
        h2._clear_tool_progress()
    check("K1 没有钉住会话退回当前会话", h2.b.messages and h2.b.messages[-1].get("role") == "plan_checklist")
    h3 = _Host(bound=False)
    h3.store = None
    h3._plan_items = list(ITEMS)
    with mock.patch.object(H, "toast"):
        h3._clear_tool_progress()
    check("K1 没有会话不崩、清单照样收起", h3._plan_items == [] and h3._plan_label.visible is False)


def part_render():
    print("-- K2 显示 --")
    import ui_task_container_mixin as TC

    class _H(TC.TaskContainerMixin):
        pass

    h = _H()
    rec = {"role": "plan_checklist", "content": "任务清单 · 完成 1/2\n✓ <b>联网搜索</b>\n✗ 写入文件"}
    html = h._fmt_plain_message(rec, 4)
    check("K2 不是助手气泡", "msg-row" not in html and 'id="msg_4"' in html, html[:200])
    check("K2 转义 + 换行", "&lt;b&gt;" in html and "<b>联网" not in html and "<br>" in html, html[:200])
    msgs = [{"role": "user", "content": "搜一下并保存", TC.TASK_KEY: "t1"},
            {"role": "assistant", "content": "最终答复XYZ", TC.TASK_KEY: "t1", TC.FINAL_KEY: True},
            rec]
    full = "".join(h._build_parts(msgs))
    a, c = full.find("XYZ"), full.find("完成 1/2")
    check("K2 全量重建时排在最终答复之后", a >= 0 and c > a, (a, c))


def part_api():
    print("-- K3 不发给模型 --")
    import ui_msg as M
    out = M._build_api_history([{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"},
                                {"role": "plan_checklist", "content": "任务清单 · 完成 1/2"}])
    check("K3 不进 API 历史", [m["role"] for m in out] == ["user", "assistant"]
          and "任务清单" not in json.dumps(out, ensure_ascii=False), out)


if __name__ == "__main__":
    sys.exit(_finish((part_keep, part_render, part_api)))
