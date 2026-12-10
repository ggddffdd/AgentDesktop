# -*- coding: utf-8 -*-
"""v4.325.0 判据：参数 schema 派生校验 / 读类工具结构化成败 / 历史参数截断仍是合法 JSON。

P1-6  tool_contract.derived_tool_schema：没显式登记的工具按 TOOL_DEFS 派生，只校验不改值；
      缺必填 / 类型明显不对 / 不在 enum 里 → exec_tool 在副作用之前拒绝；
      handler 认别名的 create_automation / schedule 不卡必填；显式登记优先。
P1-10 read_file / read_xlsx_json / web_fetch / web_search / rag_search / search_memory
      的 handler 直接给 ToolResult（结构信号定成败），正文里有「失败 / 错误」不再翻结论；
      MCP 分支抛异常 = 显式失败；_infer_ok 补齐扫描出来的失败开头 / 模板。
P1-11 ui_msg._cap_args_json：超长 tool_calls.arguments 截完仍是合法 JSON 且 ≤ 上限。
"""
import json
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


def part_schema():
    print("-- P1-6 派生 schema --")
    import tool_contract as tc
    v = tc.validate_for_tool
    c, e = v("web_fetch", {})
    check("P1-6 缺必填被拒并点名参数", c is None and "url" in (e or ""), e)
    c, e = v("web_fetch", {"url": ["a"]})
    check("P1-6 字符串参数传 list 被拒", c is None and "url" in (e or ""), e)
    c, e = v("mouse_click", {"button": "side"})
    check("P1-6 不在 enum 里被拒", c is None and "button" in (e or ""), e)
    args = {"button": "LEFT", "clicks": "2"}
    c, e = v("mouse_click", args)
    check("P1-6 合法调用原样放行（不改值、enum 不分大小写）", e is None and c == args, (c, e))
    c, e = v("mouse_move", {"x": "abc", "y": 1})
    check("P1-6 整数参数传非数字被拒", c is None and "x" in (e or ""), e)
    c, e = v("db_insert", {"table": "notes", "data": 5})
    check("P1-6 对象参数传数字被拒", c is None and "data" in (e or ""), e)
    c, e = v("db_insert", {"table": "notes", "data": '{"a": 1}'})
    check("P1-6 对象参数传 JSON 串放行（handler 自己解析）", e is None, e)
    c, e = v("create_automation", {"task_name": "x", "instruction": "y"})
    check("P1-6 create_automation 别名写法不被必填误拒", e is None, e)
    c, e = v("schedule", {"note": "喝水", "delay_seconds": 60})
    check("P1-6 schedule 别名写法不被必填误拒", e is None, e)
    check("P1-6 显式登记优先（read_file 不走派生）", tc.derived_tool_schema("read_file") is None)
    c, e = v("__no_such_tool_325__", {"zz": 1})
    check("P1-6 TOOL_DEFS 里没有的工具原样放行", e is None and c == {"zz": 1}, (c, e))
    import tool_defs
    names = [d["function"]["name"] for d in tool_defs.TOOL_DEFS]
    exp, der, none = tc.schema_coverage(names)
    check("P1-6 TOOL_DEFS 全部工具都有 schema（显式或派生）", not none, none)
    check("P1-6 派生覆盖 > 60 个", len(der) > 60, len(der))


def _swap(mod, attr, val):
    old = getattr(mod, attr)
    setattr(mod, attr, val)
    return old


def part_exec_schema():
    print("-- P1-6 exec_tool 接线 --")
    import tools
    calls = []
    prev = tools.TOOL_REGISTRY.get("web_fetch")
    tools.TOOL_REGISTRY["web_fetch"] = {"handler": lambda cfg, app_dir, args, progress=None:
                                        (calls.append(1) or "页面正文", [], None)}
    try:
        r = tools.exec_tool({}, ROOT, "web_fetch", {}, perm_ctx=_Dec())
        check("P1-6 缺必填在副作用前拦下（handler 没被调用）",
              (not r.ok) and "参数校验未通过" in r.msg and not calls, (r.ok, r.msg[:60], calls))
    finally:
        tools.TOOL_REGISTRY["web_fetch"] = prev


def part_infer():
    print("-- P1-10 失败文案兜底 --")
    import tool_contract as tc
    bad = ["已阻止：目标文件是敏感配置", "命令执行超时（>60s）", "代码执行超时（>60s），已终止",
           "工具执行异常：boom", "RAG 知识库未初始化", "视频产物异常：文件仅 3 字节",
           "搜索关键词为空，请提供查询词。", "邮件未配置：请在 config.json 设置",
           "⛔ 已拒绝：『csrss.exe』是系统关键进程", "请补充任务执行时间（at_time）",
           "页面无可用文本", "技能「a」当前处于**禁用**状态，无法加载。",
           "窗口 'x' 中未找到匹配控件", "控件 'ok' 在 5s 内未出现"]
    miss = [s for s in bad if tc._infer_ok(s)]
    check("P1-10 扫出来的失败文案都判失败", not miss, miss)
    good = ["已保存到 D:/x/y.md（128 字）", "共找到 8 条结果", "随便一句不带成败词的话",
            "剪贴板为空", "当前没有自动化任务。", "已启动 x（窗口未就绪）"]
    over = [s for s in good if not tc._infer_ok(s)]
    check("P1-10 成功 / 中性文案不受影响", not over, over)


def part_structural():
    print("-- P1-10 读类工具结构化成败 --")
    import tools
    H = lambda n: tools.TOOL_REGISTRY[n]["handler"]
    body = "第 3 版构建失败，错误码 E42；回滚成功。" * 3
    o = _swap(tools, "tool_read_file", lambda *a, **k: "[读取纪律] x\n\n" + body + "\n\n[文件共 9 字符]")
    try:
        r = H("read_file")({}, ROOT, {"path": "a.md"})
        check("P1-10 read_file 正文含失败 / 错误仍判成功", getattr(r, "ok", None) is True, r)
        tools.tool_read_file = lambda *a, **k: tools._read_fail("文件不存在：a.md")
        r = H("read_file")({}, ROOT, {"path": "a.md"})
        check("P1-10 read_file 走 _read_fail 判失败", getattr(r, "ok", None) is False, r)
    finally:
        tools.tool_read_file = o
    o = _swap(tools, "tool_read_xlsx_json", lambda *a, **k: '[{"状态": "失败"}]')
    try:
        r = H("read_xlsx_json")({}, ROOT, {"path": "a.xlsx"})
        check("P1-10 read_xlsx_json 数据含「失败」仍判成功", getattr(r, "ok", None) is True, r)
    finally:
        tools.tool_read_xlsx_json = o
    html = "<html><body><article>" + ("<p>谈判失败的原因有三点，错误在于预期过高。</p>" * 20) + "</article></body></html>"
    o1 = _swap(tools.search_mod, "http_get", lambda url, timeout=20: html)
    o2 = _swap(tools, "_is_sensitive_file", lambda u: False)
    try:
        r = H("web_fetch")({}, ROOT, {"url": "https://news.example/a"})
        check("P1-10 web_fetch 正文含失败 / 错误仍判成功", getattr(r, "ok", None) is True, getattr(r, "msg", r)[:60] if hasattr(r, "msg") else r)

        def _boom(url, timeout=20):
            raise TimeoutError("read timed out")
        tools.search_mod.http_get = _boom
        r = H("web_fetch")({}, ROOT, {"url": "https://news.example/a"})
        check("P1-10 web_fetch 抓取异常判失败", getattr(r, "ok", None) is False, r)
        # http_get 仍是 _boom：不会真的联网
        check("P1-10 tool_web_fetch 旧签名仍返回字符串",
              isinstance(tools.tool_web_fetch("https://news.example/a"), str))
    finally:
        tools.search_mod.http_get = o1
        tools._is_sensitive_file = o2
    o = _swap(tools, "tool_web_search", lambda cfg, q, app_dir=None: "1. 谈判失败\n" + tools._SEARCH_DISCIPLINE)
    try:
        r = H("web_search")({}, ROOT, {"query": "x"})
        check("P1-10 web_search 结果含「失败」仍判成功", getattr(r, "ok", None) is True, r)
        tools.tool_web_search = lambda cfg, q, app_dir=None: "x" + tools._SEARCH_PLATFORM_TAIL
        r = H("web_search")({}, ROOT, {"query": "x"})
        check("P1-10 web_search 平台搜索出口判成功", getattr(r, "ok", None) is True, r)
        tools.tool_web_search = lambda cfg, q, app_dir=None: "未找到搜索结果"
        r = H("web_search")({}, ROOT, {"query": "x"})
        check("P1-10 web_search 无结果判失败", getattr(r, "ok", None) is False, r)
    finally:
        tools.tool_web_search = o
    o = _swap(tools, "tool_rag_search", lambda cfg, app_dir, args: ("检索结果:\n上次部署失败", [], []))
    try:
        r = H("rag_search")({}, ROOT, {"query": "x"})
        check("P1-10 rag_search 命中含「失败」仍判成功", getattr(r, "ok", None) is True, r)
        tools.tool_rag_search = lambda cfg, app_dir, args: ("RAG 知识库未初始化", [], [])
        r = H("rag_search")({}, ROOT, {"query": "x"})
        check("P1-10 rag_search 未初始化判失败", getattr(r, "ok", None) is False, r)
    finally:
        tools.tool_rag_search = o
    o = _swap(tools, "tool_search_memory", lambda cfg, app_dir, args: "- 用户说上次面试失败了")
    try:
        r = H("search_memory")({}, ROOT, {"query": "x"})
        check("P1-10 search_memory 记忆含「失败」仍判成功", getattr(r, "ok", None) is True, r)
        tools.tool_search_memory = lambda cfg, app_dir, args: "搜索关键词为空，请提供查询词。"
        r = H("search_memory")({}, ROOT, {"query": "x"})
        check("P1-10 search_memory 空查询判失败", getattr(r, "ok", None) is False, r)
    finally:
        tools.tool_search_memory = o


def part_mcp():
    print("-- P1-10 MCP 异常结构化 --")
    import tools

    def _raise(name, args):
        raise RuntimeError("connection reset")
    o = _swap(tools, "_try_mcp_tool", _raise)
    try:
        r = tools.exec_tool({}, ROOT, "__mcp_probe_325__", {}, perm_ctx=_Dec())
        check("P1-10 MCP 抛异常 = 显式失败（verified，不靠文案猜）",
              r.ok is False and r.verified is True, (r.ok, r.verified, r.error_code))
    finally:
        tools._try_mcp_tool = o


def part_args_json():
    print("-- P1-11 历史参数截断仍是合法 JSON --")
    import ui_msg
    cap = 8000
    cases = ['{"content":"' + "z" * (cap + 700) + '"}',
             '{"path": "a.md", "content": "abc' + "x" * 9000,
             "[1,2," + "3," * 5000 + "4]",
             json.dumps({"a": "x" * 9000, "b": "y" * 9000, "n": 5})]
    for raw in cases:
        out = ui_msg._cap_args_json(raw, cap)
        try:
            json.loads(out)
            okj = True
        except Exception:
            okj = False
        check("P1-11 截断后合法 JSON 且 ≤ 上限（原 %d 字）" % len(raw),
              okj and len(out) <= cap and "已截断" in out, (okj, len(out)))
    d = json.loads(ui_msg._cap_args_json(json.dumps({"path": "a.md", "content": "z" * 9000}), cap))
    check("P1-11 能解析时保留键名与短值", d.get("path") == "a.md" and "content" in d, list(d))
    m = {"role": "assistant", "content": "",
         "tool_calls": [{"id": "t1", "type": "function",
                         "function": {"name": "write_file", "arguments": '{"content": "' + "q" * 20000}}]}
    nm, ch = ui_msg._cap_message_to_budget(m, {"args_max_chars": cap})
    a = nm["tool_calls"][0]["function"]["arguments"]
    try:
        json.loads(a)
        okj = True
    except Exception:
        okj = False
    check("P1-11 _cap_message_to_budget 出口参数可解析", ch and okj, a[:60])


def main():
    for part in (part_schema, part_exec_schema, part_infer, part_structural, part_mcp, part_args_json):
        try:
            part()
        except Exception as e:
            check("%s 运行" % part.__name__, False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
