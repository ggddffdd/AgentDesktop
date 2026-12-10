# -*- coding: utf-8 -*-
"""v4.326.0 判据：browser_read / db_* / legion_* 的成败由工具按分支显式给出。

旧口径 _infer_ok「正文不含失败 / 错误就算成功」在这几类工具上两个方向都错：
  · legion_board 每次都附「error 失败」状态说明 → 每一次成功读任务板都判失败；
  · 成员产出 / 执行日志 / 数据库记录里写着「失败」→ 判失败；
  · db_* 返回 {"status": "error", "message": "未知表…"} → 判成功；
  · legion_report_issue 被 legion 拒绝（去重等）、legion_find_asset 的 kind 不合法 → 判成功。
本判据直接调注册表里的 handler（外部依赖全部打桩），断言 ToolResult.ok。
"""
import os
import sys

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


def _ok(r):
    return getattr(r, "ok", None)


class _Patch(object):
    """with _Patch(mod, name=val, ...): 临时替换模块属性，退出还原。"""

    def __init__(self, mod, **kw):
        self.mod, self.kw, self.old = mod, kw, {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(self.mod, k, None)
            setattr(self.mod, k, v)
        return self

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(self.mod, k, v)


FAIL_TEXT = "第 3 版构建失败，错误码 E42；回滚成功。"
RUN = {"run_id": "r1", "project": "测试项目", "task": "竞品调研", "status": "done",
       "outputs": [{"wave": 1, "attempt": 1, "role": "研究员", "chars": 30,
                    "text": "竞品 A 的定价策略错误在于……" + FAIL_TEXT}],
       "log": ["[10:01] 研究员 web_fetch 失败，重试", "[10:02] 重试成功"]}


def part_legion():
    print("-- legion_* --")
    import tools
    import legion
    H = lambda n: tools.TOOL_REGISTRY[n]["handler"]
    with _Patch(tools, _legion_run_safe=lambda run_id=None: RUN):
        check("list_outputs 摘要含失败仍判成功", _ok(H("legion_list_outputs")({}, ROOT, {})) is True)
        check("get_output 正文含错误仍判成功", _ok(H("legion_get_output")({}, ROOT, {})) is True)
        check("get_output 没匹配判失败", _ok(H("legion_get_output")({}, ROOT, {"role": "不存在的人"})) is False)
        check("read_log 日志含失败仍判成功", _ok(H("legion_read_log")({}, ROOT, {})) is True)
        with _Patch(legion, sources_block=lambda run_id, wave=None, limit=30: ""):
            check("get_sources 如实查到「没有抓取记录」判成功",
                  _ok(H("legion_get_sources")({}, ROOT, {})) is True)
        with _Patch(legion, sources_block=lambda run_id, wave=None, limit=30: "web_fetch 失败 1 次\nhttps://a"):
            check("get_sources 留痕含失败仍判成功", _ok(H("legion_get_sources")({}, ROOT, {})) is True)
    empty = dict(RUN, outputs=[], log=[])
    with _Patch(tools, _legion_run_safe=lambda run_id=None: empty):
        check("list_outputs 无产出判失败", _ok(H("legion_list_outputs")({}, ROOT, {})) is False)
        check("read_log 无日志判失败", _ok(H("legion_read_log")({}, ROOT, {})) is False)
    with _Patch(tools, _legion_run_safe=lambda run_id=None: None):
        for n in ("legion_list_outputs", "legion_get_output", "legion_read_log", "legion_get_sources"):
            check("%s 没在跑判失败" % n, _ok(H(n)({}, ROOT, {})) is False)
    board = {"project_name": "P", "nodes": {"n1": {"status": "error", "role": "研究员", "wave": 1,
                                                   "summary": "抓取失败两次"}},
             "events": [{"time": "10:00:00", "node": "n1", "status": "error"}]}
    with _Patch(legion, board_get=lambda pid: board):
        r = H("legion_board")({}, ROOT, {"project_id": "p1"})
        check("board 正常读取判成功（状态说明里有「error 失败」）", _ok(r) is True, getattr(r, "msg", "")[-60:])
    with _Patch(legion, board_get=lambda pid: {"nodes": {}}):
        check("board 为空如实判成功", _ok(H("legion_board")({}, ROOT, {"project_id": "p1"})) is True)
    check("board 缺 project_id 判失败", _ok(H("legion_board")({}, ROOT, {})) is False)
    with _Patch(legion, report_issue=lambda k, t, u: (False, "同一条质疑已上报过，跳过")):
        check("report_issue 被拒判失败", _ok(H("legion_report_issue")({}, ROOT, {"text": "x"})) is False)
    with _Patch(legion, report_issue=lambda k, t, u: (True, "已记录质疑（失败的数据来源）")):
        check("report_issue 记录成功判成功", _ok(H("legion_report_issue")({}, ROOT, {"text": "x"})) is True)
    check("report_issue 空 text 判失败", _ok(H("legion_report_issue")({}, ROOT, {})) is False)
    check("find_asset kind 不合法判失败",
          _ok(H("legion_find_asset")({}, ROOT, {"kind": "__no_such_kind__"})) is False)


class _FakeDB(object):
    def __init__(self, q=None, w=None):
        self.q, self.w = q, w

    def query(self, **kw):
        return self.q

    def insert(self, **kw):
        return self.w

    update = delete = insert


def part_db():
    print("-- db_* --")
    import tools
    H = lambda n: tools.TOOL_REGISTRY[n]["handler"]
    with _Patch(tools, db_tools=_FakeDB(q=[{"id": 1, "content": "第三次面试失败了"}])):
        check("db_query 记录含失败仍判成功", _ok(H("db_query")({}, ROOT, {"table": "notes"})) is True)
    with _Patch(tools, db_tools=_FakeDB(q=[])):
        r = H("db_query")({}, ROOT, {"table": "notes"})
        check("db_query 无匹配如实判成功且文案不变", _ok(r) is True and r.msg == "（无匹配记录）", r)
    err = {"status": "error", "message": "未知表: foo（仅支持 notes/todos/assets）"}
    with _Patch(tools, db_tools=_FakeDB(q=err, w=err)):
        check("db_query 出错判失败", _ok(H("db_query")({}, ROOT, {"table": "foo"})) is False)
        for n in ("db_insert", "db_update", "db_delete"):
            check("%s 出错判失败" % n, _ok(H(n)({}, ROOT, {"table": "foo"})) is False)
    with _Patch(tools, db_tools=_FakeDB(w={"status": "success", "id": 7})):
        r = H("db_insert")({}, ROOT, {"table": "notes", "data": {"content": "x"}})
        check("db_insert 成功判成功且回执文案不变",
              _ok(r) is True and r.msg == '{"status": "success", "id": 7}', getattr(r, "msg", r))
    with _Patch(tools, db_tools=_FakeDB(w={"status": "not_found", "affected": 0})):
        check("db_delete 目标不存在判失败", _ok(H("db_delete")({}, ROOT, {"record_id": 9})) is False)
    with _Patch(tools, db_tools=_FakeDB(w={"status": "no_change", "affected": 0})):
        check("db_update 目标不存在判失败", _ok(H("db_update")({}, ROOT, {"record_id": 9})) is False)


def part_browser():
    print("-- browser_read --")
    import tools
    import browser_control_tools as bct
    H = tools.TOOL_REGISTRY["browser_read"]["handler"]
    with _Patch(bct, _run_runner=lambda *a, **k: {"ok": True, "text": "登录失败请重试。" * 20}):
        r = H({}, ROOT, {"url": "https://a.example"})
        check("browser_read 正文含失败仍判成功", _ok(r) is True, getattr(r, "msg", r))
    with _Patch(bct, _run_runner=lambda *a, **k: {"ok": False, "error": "超时"}):
        check("browser_read 抓取失败判失败", _ok(H({}, ROOT, {"url": "https://a.example"})) is False)
    check("browser_read 缺 url 判失败", _ok(H({}, ROOT, {})) is False)
    r = bct.tool_browser_read({}, "d", {})
    check("tool_browser_read 仍返回三元组（test_browser_control E4 不受影响）",
          isinstance(r, tuple) and len(r) == 3, type(r))
    check("browser_read 注册项仍标 dangerous", tools.TOOL_REGISTRY["browser_read"].get("dangerous") is True)


def main():
    for part in (part_legion, part_db, part_browser):
        try:
            part()
        except Exception as e:
            check("%s 运行" % part.__name__, False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
