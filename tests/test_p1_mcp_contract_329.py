# -*- coding: utf-8 -*-
"""v4.329.0 判据：MCP 结局契约 / 风险分级 / 同名去重 / 敏感路径 / inputSchema 校验。

M1 mcp_client.mcp_result_outcome：isError / JSON-RPC error / 无响应 → 失败；
   空 content、非文本、正文含「失败」→ 成功；resource 文本 / structuredContent 取出来。
M2 McpClient 保留 annotations；tool_read_only 只认 readOnlyHint=True 且非 openWorld。
M3 exec_tool 走 MCP：成败取结构；敏感路径在调用前拦下（服务器没被调用）；未知工具失败；
   旧式只有 call_tool 的客户端仍可用。
M4 risk：MCP 只读 → READ、其余 → EXTERNAL；内置工具档位不被 MCP 同名改写。
M5 config.get_all_tools：与内置工具同名的 MCP 工具不并入；_register_mcp_risk 接线。
M6 validate_for_tool：MCP 工具按 inputSchema 卡必填 / 类型；内置工具不受影响。
全部用假客户端，不起 MCP 子进程、不联网。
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


class _Dec(object):
    allowed = True
    needs_user = False
    confirmed = True
    reason = ""
    rule = "judge"


def _tool(name, props=None, required=None):
    p = {"type": "object", "properties": props or {}}
    if required:
        p["required"] = required
    return {"type": "function", "function": {"name": name, "description": "", "parameters": p}}


class _FakeClient(object):
    """有 call_tool_result 的新式假客户端：按脚本返回 JSON-RPC 响应。"""

    def __init__(self, name, tools, responses=None, ann=None):
        self.name = name
        self.tools = tools
        self.tool_annotations = ann or {}
        self.responses = dict(responses or {})
        self.calls = []

    def call_tool_result(self, tool_name, arguments):
        import mcp_client
        self.calls.append((tool_name, arguments))
        return mcp_client.mcp_result_outcome(tool_name, self.responses.get(tool_name))

    def tool_read_only(self, n):
        import mcp_client
        return mcp_client.McpClient.tool_read_only(self, n)


class _LegacyClient(object):
    def __init__(self):
        self.name = "legacy"
        self.tools = [_tool("legacy_echo_329")]

    def call_tool(self, tool_name, arguments):
        return "echo ok"


def part_outcome():
    print("-- M1 结局判定 --")
    import mcp_client as mc
    f = mc.mcp_result_outcome
    r = f("t", {"result": {"content": [{"type": "text", "text": "Error: ENOENT"}], "isError": True}})
    check("M1 isError → 失败且保留原因", r[1] is False and r[2] == "MCP_TOOL_ERROR" and "ENOENT" in r[0], r)
    check("M1 JSON-RPC error → 失败", f("t", {"error": {"code": -32601}})[1] is False)
    r = f("t", None)
    check("M1 无响应 → 失败且提醒可能已执行", r[1] is False and "可能已在服务器端执行" in r[0], r)
    check("M1 空 content → 成功（写类工具正常不回内容）", f("t", {"result": {"content": []}})[1] is True)
    r = f("t", {"result": {"content": [{"type": "text", "text": "第3次构建失败的日志"}]}})
    check("M1 正文含「失败」仍成功且原文不改", r == ("第3次构建失败的日志", True, None), r)
    r = f("t", {"result": {"content": [{"type": "image", "data": "x"}]}})
    check("M1 只有非文本 → 成功并说明", r[1] is True and "非文本" in r[0], r)
    r = f("t", {"result": {"content": [{"type": "resource", "resource": {"text": "文件内容"}}]}})
    check("M1 resource 文本取出", r[0] == "文件内容" and r[1] is True, r)
    r = f("t", {"result": {"content": [], "structuredContent": {"a": 1}}})
    check("M1 structuredContent 取出", '"a": 1' in r[0] and r[1] is True, r)


def part_annotations():
    print("-- M2 annotations --")
    import mcp_client as mc
    c = mc.McpClient("fs", "npx")
    c.tools = c._convert_mcp_tools([
        {"name": "list_directory", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
        {"name": "fetch_url", "inputSchema": {"type": "object"},
         "annotations": {"readOnlyHint": True, "openWorldHint": True}},
        {"name": "write_note", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": False}},
        {"name": "no_hint", "inputSchema": {"type": "object"}}])
    check("M2 只读且不触达外部 → 只读", c.tool_read_only("list_directory") is True)
    check("M2 只读但 openWorld → 不算只读", c.tool_read_only("fetch_url") is False)
    check("M2 写类 → 不算只读", c.tool_read_only("write_note") is False)
    check("M2 没标注 → 不算只读", c.tool_read_only("no_hint") is False)
    check("M2 annotations 不发给模型", all("annotations" not in t["function"] for t in c.tools))


def _with_clients(clients, fn):
    import config
    old = list(config.mcp_clients)
    config.mcp_clients[:] = clients
    try:
        return fn()
    finally:
        config.mcp_clients[:] = old


def part_exec():
    print("-- M3 exec_tool 走 MCP --")
    import tools
    fc = _FakeClient("fs", [_tool("read_text_file_329", {"path": {"type": "string"}}, ["path"]),
                            _tool("create_directory_329", {"path": {"type": "string"}}, ["path"])],
                     responses={
                         "read_text_file_329": {"result": {"content": [{"type": "text", "text": "谈判失败的原因"}]}},
                         "create_directory_329": {"result": {"content": [], "isError": False}}})

    def go():
        out = {}
        out["read"] = tools.exec_tool({}, ROOT, "read_text_file_329", {"path": "notes/a.md"}, perm_ctx=_Dec())
        out["mk"] = tools.exec_tool({}, ROOT, "create_directory_329", {"path": "notes/x"}, perm_ctx=_Dec())
        fc.responses["read_text_file_329"] = {"result": {"content": [{"type": "text", "text": "ENOENT"}],
                                                         "isError": True}}
        out["err"] = tools.exec_tool({}, ROOT, "read_text_file_329", {"path": "notes/b.md"}, perm_ctx=_Dec())
        n_before = len(fc.calls)
        out["sens"] = tools.exec_tool({}, ROOT, "read_text_file_329",
                                      {"path": "小臭玩AI/config.json"}, perm_ctx=_Dec())
        out["sens_called"] = len(fc.calls) != n_before
        out["miss"] = tools.exec_tool({}, ROOT, "read_text_file_329", {}, perm_ctx=_Dec())
        out["miss_called"] = len(fc.calls) != n_before
        return out
    o = _with_clients([fc], go)
    check("M3 正文含「失败」判成功", o["read"].ok is True and "谈判失败" in o["read"].msg, o["read"])
    check("M3 空回执写操作判成功", o["mk"].ok is True, o["mk"])
    check("M3 isError 判失败", o["err"].ok is False and o["err"].error_code == "MCP_TOOL_ERROR", o["err"])
    check("M3 敏感路径被拦、服务器没被调用",
          o["sens"].ok is False and "敏感" in o["sens"].msg and not o["sens_called"], (o["sens"], o["sens_called"]))
    check("M3 inputSchema 必填在调用前拦下", o["miss"].ok is False and "path" in o["miss"].msg
          and not o["miss_called"], o["miss"])
    r = _with_clients([], lambda: tools.exec_tool({}, ROOT, "__mcp_nobody_329__", {}, perm_ctx=_Dec()))
    check("M3 未知工具判失败", r.ok is False, r)
    r = _with_clients([_LegacyClient()],
                      lambda: tools.exec_tool({}, ROOT, "legacy_echo_329", {}, perm_ctx=_Dec()))
    check("M3 只有 call_tool 的旧式客户端仍可用", r.msg == "echo ok" and r.ok is True, r)
    check("M3 敏感判定识别 paths 列表", "config.json" in tools._mcp_sensitive_arg(
        {"paths": ["a.md", "小臭玩AI/config.json"]}))
    check("M3 普通路径不误伤", tools._mcp_sensitive_arg({"path": "notes/a.md", "content": "config.json"}) == "")


def part_risk():
    print("-- M4 / M5 风险分级与去重 --")
    import risk
    import config
    risk.clear_mcp_tool_risk()
    try:
        risk.register_mcp_tool_risk("list_directory_329", True)
        risk.register_mcp_tool_risk("read_text_file_329", False)
        risk.register_mcp_tool_risk("read_file", True)
        check("M4 MCP 只读 → READ", risk.classify("list_directory_329") == risk.RiskClass.READ)
        check("M4 MCP 无只读标注 → EXTERNAL（不吃 read_ 前缀）",
              risk.classify("read_text_file_329") == risk.RiskClass.EXTERNAL)
        check("M4 内置工具档位不被 MCP 改写", risk.classify("read_file") == risk.RiskClass.READ
              and "read_file" not in risk._MCP_TOOL_RISK)
        check("M4 未登记工具仍走原前缀兜底", risk.classify("read_zz_unregistered_329") == risk.RiskClass.READ)
        risk.clear_mcp_tool_risk()
        fc = _FakeClient("fs", [_tool("list_directory_329"), _tool("move_file_329")],
                         ann={"list_directory_329": {"readOnlyHint": True},
                              "move_file_329": {"readOnlyHint": False, "destructiveHint": True}})
        config._register_mcp_risk(fc)
        check("M5 _register_mcp_risk 按标注登记",
              risk.classify("list_directory_329") == risk.RiskClass.READ
              and risk.classify("move_file_329") == risk.RiskClass.EXTERNAL)
        dup = _FakeClient("fs", [_tool("read_file", {"head": {"type": "number"}}), _tool("list_directory_329")])
        tl = _with_clients([dup], lambda: config.get_all_tools({"enabled_tools": []}))
        names = [((t or {}).get("function") or {}).get("name") for t in tl]
        check("M5 同名 MCP 工具不并入（只有一份 read_file）", names.count("read_file") == 1, names.count("read_file"))
        rf = next(t for t in tl if t["function"]["name"] == "read_file")
        check("M5 留下的是内置 read_file 的定义",
              "head" not in (rf["function"].get("parameters") or {}).get("properties", {}))
        check("M5 不同名的 MCP 工具照常并入", "list_directory_329" in names)
    finally:
        risk.clear_mcp_tool_risk()


def part_init():
    """M5b：真跑 init_mcp_clients（桩掉启动），确认它内部调用 _register_mcp_risk。

    这是接线性判据：part_risk 直接调 _register_mcp_risk 本身，若 init_mcp_clients
    里的调用被摘掉（Z12），那条判据仍绿 —— 本段专门钉这条接线。
    """
    print("-- M5b init_mcp_clients 风险登记接线 --")
    import config
    import mcp_client as mc
    import risk

    class _InitStub(object):
        def __init__(self, **kw):
            # init_ 前缀不是只读兜底前缀，未登记时会落 EXTERNAL（避免假绿）
            self.tools = [_tool("init_ro_329"), _tool("init_rw_329")]
            self._ann = {"init_ro_329": {"readOnlyHint": True},
                         "init_rw_329": {"readOnlyHint": False}}

        def start(self, timeout=None):
            return True

        def tool_read_only(self, n):
            return self._ann.get(n, {}).get("readOnlyHint") is True

    saved = (config.mcp_clients, config.mcp_init_attempted, config.mcp_skip_hints,
             mc.McpClient, mc.preflight)
    try:
        mc.McpClient = _InitStub
        mc.preflight = lambda cmd, args: (True, "")
        config.mcp_init_attempted = False
        cfg = {"mcp_servers": [{"enabled": True, "name": "stub", "command": "fake", "args": []}]}
        config.init_mcp_clients(cfg, force=True)
        check("M5b init_mcp_clients 真调用 _register_mcp_risk（只读→READ）",
              risk.classify("init_ro_329") == risk.RiskClass.READ, risk.classify("init_ro_329"))
        check("M5b 写类工具登记为 EXTERNAL",
              risk.classify("init_rw_329") == risk.RiskClass.EXTERNAL, risk.classify("init_rw_329"))
    finally:
        (config.mcp_clients, config.mcp_init_attempted, config.mcp_skip_hints,
         mc.McpClient, mc.preflight) = saved
        risk.clear_mcp_tool_risk()


def part_schema():
    print("-- M6 inputSchema 校验 --")
    import tool_contract as tc
    # 同名 MCP 定义（read_file 是内置工具）：即使服务器给出 inputSchema，也不能覆盖内置口径
    fc = _FakeClient("fs", [_tool("move_file_329", {"source": {"type": "string"},
                                                    "destination": {"type": "string"}},
                                  ["source", "destination"]),
                            _tool("read_file", {"mcp_only": {"type": "string"}}, ["mcp_only"])])

    def go():
        return (tc.validate_for_tool("move_file_329", {"source": "a"}),
                tc.validate_for_tool("move_file_329", {"source": "a", "destination": ["b"]}),
                tc.validate_for_tool("move_file_329", {"source": "a", "destination": "b"}),
                tc.mcp_derived_schema("read_file"))
    a, b, c, d = _with_clients([fc], go)
    check("M6 缺必填被拒", a[0] is None and "destination" in (a[1] or ""), a)
    check("M6 类型不对被拒", b[0] is None and "destination" in (b[1] or ""), b)
    check("M6 合法参数原样放行", c == ({"source": "a", "destination": "b"}, None), c)
    check("M6 内置工具不走 MCP schema", d is None)


def main():
    for part in (part_outcome, part_annotations, part_exec, part_risk, part_init, part_schema):
        try:
            part()
        except Exception as e:
            check("%s 运行" % part.__name__, False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
