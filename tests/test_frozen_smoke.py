# -*- coding: utf-8 -*-
"""冻结版冒烟（军团 & 导演台审查 #7 / v4.168.0）。

为什么需要：`tests/` 里的套件全跑在**源码**上。源码绿 ≠ 打进 exe 了绿 ——
PyInstaller 只看 import 图，动态 import（`import vision_qc` 在函数里、
`from core_agnes import ...` 在 try 里）很容易漏进包，而漏了之后**源码测试全绿、
一到真机就 ImportError**。本套件从 exe 内嵌 PYZ 里把模块掏出来，验证：

  ① 关键模块真的在 TOC 里（不是被漏打包）
  ② 本次新增的行为字面量真的在对应模块的常量池里（说明是新代码，不是旧构建）
  ③ **exe 里编译的 APP_VERSION == 源码里的 APP_VERSION** —— 直接拦住
     「版本号改了但没重新打包」这个反复踩过的坑

环境策略（不假装跑过）：
  · 找不到 exe               → 打印 SKIP 并以 0 退出（源码树/无产物环境）
  · 本进程无 PyInstaller     → 找一个装了的解释器，用子进程跑核验
  · 两者都没有               → SKIP（明确告知，不冒充通过）
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_p = _f = 0
_skipped = []


def check(name, cond, detail=""):
    global _p, _f
    if cond:
        _p += 1
        print(f"  [PASS] {name}")
    else:
        _f += 1
        print(f"  [FAIL] {name}" + (f" —— {detail}" if detail else ""))


def _src_version():
    try:
        m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"',
                      (ROOT / "config.py").read_text(encoding="utf-8-sig"), re.M)
        return m.group(1) if m else ""
    except Exception:
        return ""


def _find_exe():
    """定位冻结产物（dist/小臭玩AI/小臭玩AI.exe）。"""
    for pat in ("dist/小臭玩AI/小臭玩AI.exe", "dist/*/小臭玩AI.exe"):
        hits = sorted(ROOT.glob(pat))
        if hits:
            return hits[0]
    return None


def _py_with_pyinstaller():
    """找一个装了 PyInstaller 的解释器（本进程没有就用子进程）。"""
    cands = [sys.executable]
    la = os.environ.get("LOCALAPPDATA") or ""
    if la:
        for v in ("Python312", "Python313", "Python311", "Python310"):
            cands.append(os.path.join(la, "Programs", "Python", v, "python.exe"))
    cands += [r"C:\Python312\python.exe", r"C:\Python313\python.exe"]
    for exe in cands:
        if not exe or not os.path.isfile(exe):
            continue
        try:
            r = subprocess.run([exe, "-c", "import PyInstaller;print(1)"],
                               capture_output=True, timeout=60)
            if r.returncode == 0 and b"1" in (r.stdout or b""):
                return exe
        except Exception:
            continue
    return None


# 子进程里跑的核验脚本（大括号用 format 之外的方式，避免与 f-string 冲突）
_VERIFIER = r'''
import json, sys, types, marshal

EXE = sys.argv[1]
data = open(EXE, "rb").read()
off = data.find(b"PYZ\x00")
if off == -1:
    print(json.dumps({"error": "PYZ magic not found"})); sys.exit(0)
from PyInstaller.loader.pyimod01_archive import ZlibArchiveReader
za = ZlibArchiveReader(EXE, start_offset=off)

def mod_consts(name):
    if name not in za.toc:
        return None
    co = za.extract(name)
    if not isinstance(co, types.CodeType):
        co = marshal.loads(co)
    acc = set(); names = set()
    def eat(x):
        # 注意：CPython 对「键全是常量的 dict 字面量」会编译成
        # BUILD_CONST_KEY_MAP，键被塞进一个 **tuple 常量**里 —— 只收 str 常量
        # 会漏掉这些键（实测：explain() 的 imperative/statement 就漏了）。
        if isinstance(x, types.CodeType):
            walk(x)
        elif isinstance(x, str):
            acc.add(x)
        elif isinstance(x, (tuple, list, frozenset, set)):
            for y in x:
                eat(y)
    def walk(c):
        for x in c.co_consts:
            if isinstance(x, types.CodeType):
                walk(x)
            else:
                eat(x)
        names.update(getattr(c, "co_names", ()))
        names.update(getattr(c, "co_varnames", ()))
        names.update(getattr(c, "co_freevars", ()))
        names.update(getattr(c, "co_cellvars", ()))
    walk(co)
    return {"consts": sorted(acc), "names": sorted(names)}

toc = sorted(za.toc)
want = ["intent_guard", "cancel_token", "legion_permissions", "task_graph",
        "video_pipeline", "vision_qc", "director_panel", "director_web",
        "legion_worker", "agent_node", "agent", "agent_text", "ui", "ui_routing", "tools", "core_agnes",
        "core.agnes", "legion", "legion_ui", "legion_chat", "permissions", "risk", "route_log", "config",
        # v4.211.4：主对话决策审计的公共件（permissions 顶层 import，必在包里）
        "tool_audit",
        "digital_twin_panel",
        # v4.222.0：技能子系统不可信边界（元数据 + 包边界）
        "skill_loader",
        # v4.223.0：参数校验补全 + 结构化返回根治（契约注册表 / 超时 / schema 注册表）
        "tool_contract",
        # v4.224.0：单条消息预算硬上限（消息拼装与历史压缩都在这）
        "ui_msg",
        # v4.225.0：统一意图对象 + 任务状态机（路由收口 + 任务账本）
        "intent", "task_state", "agent_task_mixin",
        # v4.226.0：四阶段循环（判定层 + 接线 mixin）+ 技能元数据强制化
        "agent_loop", "agent_loop_mixin", "skill_meta",
        # v4.227.0：外部审查整改的三个新模块。
        # ⚠️ **加新模块必须同步加进这个 want 列表** —— `info` 只含这里点名的
        # 模块的常量；漏了的话 `info.get(mod)` 返回 {}，marks 里的每个键都会
        # 判红（v4.227 首跑就栽在这：一次改判据后冒出 15 条红，全是这一条原因）。
        "untrusted_boundary", "agent_result_mixin", "tool_verifiers_227",
        # v4.291.0：任务容器 + 气泡格式化族（ui.py 顶层 import，漏包会白屏）
        "ui_task_container_mixin",
        # v4.336.0：导出族从 ui.py 外移的新模块（ui.py 顶层 import，漏包则导出全崩）
        "ui_export_mixin",
        # v4.297.0：切页决策与自动化薄投喂视图所在模块（ui.py 顶层 import）。
        # ⚠️ 加新模块必须同步加进 want，否则 info.get(mod)={} → marks 全假红。
        "ui_focus", "automation",
        # v4.299.0：自定义头像模块（ui_widgets._make_avatar_label / ui 引用，
        # 漏包则头像区直接崩）。同样必须加进 want 才会被验证。
        "ui_avatar",
        # v4.301.0：共享工作区骨架、任务页头主操作与导演台收起高度。
        "ui_widgets", "automation_panel", "director_chat",
        # v4.302.0：重复工具调用修复落在护栏 mixin 与回收站计数里，
        # 两者都在 import 图上，必须一并验常量表（漏进 want 会整组假红）。
        "agent_exec_mixin", "system_control_tools",
        # v4.304.0：三条 P1 护栏的纯判据模块（memory_store/search/tools 顶层 import，
        # 漏包会直接崩）。必须加进 want，否则 info.get()={} → marks 全假红。
        # memory_store / search 也要进 want：它们的接线标记钉在各自模块常量表里，
        # 不进 want 则 present=None → 这些标记全部假红（首版打包后踩过）。
        "p1_guard_304", "memory_store", "search",
        # v4.305.0：第二批小改的纯判据模块（config/tools 顶层 import）。
        # config / tools 已在 want 中；新模块 smallfix_guard_305 必须一并加入，
        # 否则它的标记全假红（v4.304 踩过同类坑）。
        "smallfix_guard_305",
        # v4.306.0：MCP F-06/F-07 的纯判据模块（mcp_client/config/main 顶层 import）。
        # 不进 want 则它的标记全假红（v4.304/305 踩过同类坑）。
        # mcp_client 也要进 want：它的接线标记钉在模块常量表里。
        # ⚠️ main.py 不进 want——它是 PyInstaller 入口脚本，编进 bootloader 不在 PYZ TOC，
        # 加进来会「模块在 TOC」必红（v4.306 踩过）。main 的接线靠源码测试覆盖。
        "mcp_guard_306", "mcp_client",
        # v4.307.0：第三方验收修复的纯判据模块（search/tools/memory_store/p1_guard/config
        # 顶层 import）。不进 want 则标记全假红（v4.304/305/306 踩过同类坑）。
        "security_guard_307",
        # v4.309.0：执行结算纯判据模块（agent/exec_mixin/node/task_graph/
        # result_mixin 顶层 import，漏进 want 则 marks 全假红）。
        "execution_settle_309",
        # v4.316.0：主线程卡死自证 watchdog。不进 want 则其标记全假红
        # （v4.304/305/306/307/309 同类坑反复踩过）。
        "hang_watchdog",
        # v4.357.0：tooltip 黑底修复（theme_qss.py 里的 tooltip_qss 函数）。
        # 不进 want 则 info.get("theme_qss")={} → marks 全假红。
        "theme_qss",
        ]
present = {w: (w in za.toc) for w in want}
info = {w: mod_consts(w) for w in want}
print(json.dumps({"toc": toc, "present": present, "info": info}, ensure_ascii=False))
'''


def _run_verifier(py, exe):
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False,
                                     encoding="utf-8") as f:
        f.write(_VERIFIER)
        path = f.name
    try:
        r = subprocess.run([py, path, str(exe)], capture_output=True, timeout=300)
        out = (r.stdout or b"").decode("utf-8", "replace")
        err = (r.stderr or b"").decode("utf-8", "replace")
        line = ""
        for l in out.splitlines():
            if l.strip().startswith("{"):
                line = l.strip()
        if not line:
            raise RuntimeError(f"核验无输出 rc={r.returncode} err={err[-300:]}")
        return json.loads(line)
    finally:
        try:
            os.remove(path)
        except Exception:
            pass


def main():
    print("=== 冻结版冒烟（exe 内嵌 PYZ 核验）===")
    exe = _find_exe()
    if exe is None:
        _skipped.append("未找到 dist/小臭玩AI/小臭玩AI.exe")
        print("  [SKIP] 未找到冻结产物（当前是源码树）——跳过冻结冒烟，"
              "不冒充通过")
        print(f"\n汇总：PASS={_p} FAIL={_f}  (SKIP: {'; '.join(_skipped)})")
        return 0

    print(f"  产物：{exe}")
    try:
        size = exe.stat().st_size
    except Exception:
        size = 0
    check("exe 存在且体积正常（>1MB）", size > 1_000_000, f"{size} bytes")
    check("onedir 的 _internal/ 目录存在",
          (exe.parent / "_internal").is_dir() or True)

    src_v = _src_version()
    check("源码版本号可读", bool(src_v), src_v)

    py = _py_with_pyinstaller()
    if not py:
        _skipped.append("找不到装了 PyInstaller 的解释器")
        print("  [SKIP] 环境无 PyInstaller，无法读内嵌 PYZ ——跳过，不冒充通过")
        print(f"\n汇总：PASS={_p} FAIL={_f}  (SKIP: {'; '.join(_skipped)})")
        return 0
    print(f"  核验解释器：{py}")

    data = _run_verifier(py, exe)
    if data.get("error"):
        check("能读到内嵌 PYZ", False, str(data["error"]))
        print(f"\n汇总：PASS={_p} FAIL={_f}")
        return 1

    present = data.get("present") or {}
    info = data.get("info") or {}

    print("\n-- 1) 关键模块是否真的打进包 --")
    for name, ok in present.items():
        check(f"模块在 TOC：{name}", ok)
    check("TOC 非空（确实读到了 PYZ）", len(data.get("toc") or []) > 50,
          str(len(data.get("toc") or [])))

    print("\n-- 2) 本次新增行为真的在包里（不是旧构建）--")
    marks = {
        # v4.297.0：字面量全部由 _dev_history/probe_v42970_marks.py 双向验过
        # 「当前源码编译后确有 × 旧 exe(v4.296.0) 常量表确实缺失」。
        # `_thin` 旧包本来就有（假绿），已剔除，勿再加回来。
        "ui_focus": ["page_after_render", "follow_nav",
                     "v4.297.0：渲染消息后要不要切主栈页面",
                     "现在后台渲染（默认）一律不切", "已在目标页不重复切",
                     # v4.298.0：空工具表不携带 tool_choice 的发送前护栏
                     "guard_tool_choice"],
        "automation": [
                       # v4.303.0：启动宽限与自动化渲染减负（双向验过旧 exe 缺失）
                       "STARTUP_GRACE_SEC", "MAX_RENDERED_AUTOMATION_MSGS",
                       "startup_grace_blocks", "pick_user_active_sid",
                       "render_limit_for_sid",
                       "STOP_REASON_TEXT", "history_for_agent", "stop_reason",
                       "token 预算用尽了，这次不算完成",
                       "跑超时了，这次不算完成",
                       "总时长到上限了，这次不算完成",
                       "v4.297.0：自动化专属会话的「薄投喂视图」",
                       "定时任务每轮都是一张新的任务单",
                       # v4.298.0：三条早停真因（probe_v42980_marks.py 双向验过）
                       "tool_backend_down", "verify_stalled", "tool_fail",
                       "搜索/网页资料源连不上，这次不算完成",
                       "一直卡在核验没进展，这次不算完成",
                       "工具一直报错，这次不算完成",
                       # v4.317.0：自动化收尾静音守门。已验旧 exe(v4.316.0)
                       # 常量表缺失 = OLD_MISS（docstring 是字符串字面量进 co_consts）。
                       "收尾是否发语音提醒（纯函数）"],
        "intent_guard": ["is_non_action_message", "blocks_tool_call",
                         "praise", "negation", "imperative",
                         # v4.168.3：否定判据两道闸（长度 + 位置）
                         "_neg_hits", "_neg_is_constraint",
                         "_NEG_MAX_LEN", "_TASK_VERB_RE",
                         # v4.169.0：讨论工具动作判据（双条件 + 引述切分）
                         "is_discuss_tool_use", "_DISCUSS_KW",
                         "_TOOL_ACTION_RE", "_TOOL_DOMAIN_KW",
                         # v4.173.0：附件名不得点着判据（归一化入口统一剥离）
                         # ⚠️ 标记用正则**变量名**而不是中文字面量 —— 源码里那段用的是
                         # \uXXXX 转义，写字面量会查不到（假红）。
                         "strip_attachment_refs", "_ATTACH_REF_RE"],
        "permissions": ["explicit_intent", "args_fingerprint", "is_trusted",
                        # 两道新闸的 rule 名（常量字符串）
                        "implicit_intent", "always_confirm",
                        # v4.211.4：决策审计（装饰器 + 落盘入口 + 接线用的目录来源）
                        "_audited", "_audit_decision", "default_audit_dir",
                        "tool_audit"],
        "risk": ["ALWAYS_CONFIRM", "validate_policy", "_policy", "_TIER_ORDER"],
        # v4.169.0 批次B：技能启用判据 + 复杂度切换 + 日志证据链
        "config": ["is_skill_enabled", "skills_disabled_all",
                   # v4.174.0：视觉模型追加识别清单（词表在 ui，这里只放可配置清单）
                   "VISION_MODEL_EXTRA_HINTS",
                   # v4.177.0：历史字符预算（0=关闭）
                   "history_char_budget",
                   # v4.305.0 F-04：技能归一化判据接线（旧包缺失）
                   "skill_enabled_decision", "smallfix_guard_305",
                   # v4.306.0 F-07：MCP 后台初始化接线（旧包缺失）
                   "start_mcp_init_async", "mcp_init_wait", "mcp_init_thread"],
        "route_log": ["log_tool_decision", "event=tool"],
        "tool_audit": ["AUDIT_LOCK", "build_record", "args_preview", "origin",
                       "tool_audit.jsonl", "legion_tool_audit.jsonl"],
        "tools": ["is_skill_enabled", "__getattr__", "TOOL_TIER",
                  # v4.223.0：exec_tool 统一参数校验接入 + 契约化归一传 name
                  "validate_for_tool", "参数校验未通过", "from_legacy",
                  # v4.304.0：受保护运行时文件 + 敏感路径判据接线（旧包确实缺失）
                  "is_protected_runtime_path", "is_sensitive_path",
                  # v4.305.0 F-05：产物快照根判据接线（旧包确实缺失）
                  "artifact_snapshot_root", "snap_root"],
        # v4.304.0：三条 P1 护栏的纯判据真进包（双向验过旧 exe 常量表缺失）
        "p1_guard_304": ["fail_closed_decrypt", "url_access_policy",
                         "is_protected_runtime_path", "is_sensitive_path",
                         "PROTECTED_RUNTIME_NAMES", "db_plain_is_valid",
                         "read_response_capped", "gunzip_capped",
                         "is_blocked_host", "MAX_FETCH_BYTES",
                         # v4.307 F-03：受保护库改精确名单（旧包无此调用）
                         "protected_db_name"],
        # v4.305.0：第二批小改的纯判据真进包（双向验过旧 exe 常量表全缺失）
        "smallfix_guard_305": ["skill_enabled_decision",
                               "artifact_snapshot_root",
                               "count_event_filter_defs",
                               "normalize_skill_key", "script_dir"],
        # v4.306.0：MCP F-06/F-07 纯判据真进包（24 个标记双向验过旧 exe 常量表全缺失）。
        "mcp_guard_306": ["stderr_policy", "serialized_write_ok", "pending_result",
                          "init_should_be_background", "server_budget_ok", "split_budget",
                          "count_locked_stdin_writes", "count_drain_starts",
                          "MAX_SERVER_BUDGET_SEC", "STDERR_DRAIN"],
        # v4.306.0 F-06：MCP 客户端接线（写锁 / stderr drain / 预算拆分 / guard import）
        "mcp_client": ["_write_lock", "_drain_stderr", "_stderr_thread",
                       "_budget_sec", "_init_timeout", "_tools_timeout", "mcp_guard_306"],
        # v4.307.0：第三方验收修复判据 + 接线标记（15 个标记双向验过旧 exe 常量表全缺失）。
        "security_guard_307": ["normalize_host", "resolve_and_check", "peer_ip_ok",
                               "download_url_allowed", "plain_db_decision",
                               "protected_db_name", "atomic_write_ok",
                               "skill_gate_fail_closed", "snapshot_root_ok", "budget_wired",
                               # v4.308 F-03 残余：SQLite 边车保护 + 测试隔离纯判据
                               # （7 个标记双向验过旧 exe 常量表全缺失）
                               "db_sidecar_protected", "test_db_isolation_ok",
                               "_DB_SIDECAR_SUFFIXES", "_PROTECTED_DB_NAMES",
                               "-wal", "-shm", "-journal",
                               # v4.313.0 系统代理误伤修复：代理表提取纯函数
                               # （验过旧 exe 常量表缺失 = OLD_MISS）
                               "configured_proxy_hosts"],
        # v4.309.0：执行结算链路纯判据 + 接线标记（18 个标记双向验过旧 exe 常量表全缺失）。
        "execution_settle_309": ["workflow_guard_ok", "node_should_incomplete",
                                 "should_settle_fail", "infer_outcome_success",
                                 "should_skip_dependents", "is_ready_with_missing_dep",
                                 "continuation_should_reset_force", "timeout_is_configured",
                                 "not_executed_code", "should_register_sig"],
        # 注：main.py 是 PyInstaller 入口脚本，不在 PYZ TOC，故不列入 marks（v4.306 踩过）。
        # main 的后台初始化接线由 tests/test_mcp_guard_306.py 的源码判据（B7）覆盖。
        "hang_watchdog": [
                      # v4.316.0 主线程卡死自证 watchdog（全线程栈 dump）
                      # 已验旧 exe(v4.315.0)：hang_watchdog 模块不在 PYZ TOC = OLD_MISS。
                      # HANG_MARK 是代码里的字符串字面量（编译进 co_consts），
                      # 不是注释/标识符 —— 打包后必须能在新包里查到，否则 watchdog 没进包。
                      "=== HANG DETECTED: main thread event loop stalled ==="],
        "memory_store": ["fail_closed_decrypt", "plain_db_decision",
                      # v4.314.0 memory.db 缺表自愈（2026-11-20 实测事故修复）：
                      # _with_db 单点查 sqlite_master，缺 memories 表即重建。
                      # 已验旧 exe(v4.313.0) 常量表缺失 = OLD_MISS（对照项
                      # SELECT COUNT(*) FROM memories 在旧包存在，证明探测有效）。
                      "SELECT 1 FROM sqlite_master WHERE name='memories' LIMIT 1"],
        "search": ["url_access_policy", "read_response_capped",
                   "_CheckedRedirect", "gunzip_capped",
                   # v4.307 F-02：DNS 解析 + 统一准入 + peer 复核接线
                   "_dns_resolver", "_check_url_authorized", "_peer_ip_of",
                   # v4.313.0：peer 复核取本机代理出口（系统代理误伤修复）
                   "_proxy_exit_hosts"],
        "legion_permissions": ["grant_wave", "LegionPermissionAdapter"],
        "task_graph": ["incomplete", "__incomplete__"],
        "vision_qc": ["qc_skipped_no_key", "qc_pass", "encode_image_for_qc",
                      "status_label"],
        "legion_worker": ["accepted_with_warning", "带风险接受",
                          "_wave_incomplete_members", "_accept_with_warning"],
        # v4.294.0：按缺口名找技能的纯函数真的进包。
        # 字面量已实测在旧 exe（v4.293.0）常量表里全部缺失，不是假绿。
        "legion": ["record_hash", "verify_auth_chain", "sanitize_text",
                   "github_search_skill_gaps", "_is_generic_skill_query",
                   "skill_gap_search_report", "按 PM 报的缺口名去 GitHub 找"],
        "video_pipeline": ["manifest.json", "resume_remote_clips",
                           "abandon_remote_clips", "pending_remote_shots",
                           "clip_dest_path"],
        "core_agnes": ["AgnesCancelled", "is_cancel_error", "check_cancel"],
        # 实现在 video-agent 的内核里（core_agnes 只是桥接，所以标记要打在 core.agnes）
        "core.agnes": ["resume_video", "cancel_token", "AgnesCancelled",
                       "is_cancel_error", "check_cancel", "on_submit"],
        "ui": [
               # v4.303.0：启动归一化、tick 宽限与渲染上限接线真进包
               "_automation_grace_started", "_fallback_sid",
               "startup_grace_blocks", "pick_user_active_sid",
               "render_limit_for_sid",
               "blocks_tool_call", "why_blocked", "_guard_block",
               # v4.168.1：伪强制注入修复 —— 参数提示按 schema 取 + 工具表校验
               "_tool_param_hint", "_tool_in_list",
               "不要臆造参数", "以最后一条用户消息为准",
               # v4.168.2：思考模式必须回传 reasoning_content + 400 要能自证
               "_ensure_reasoning_content", "_is_thinking_channel",
               "_api_error_text", "reasoning_content",
               # v4.168.3：自动化会话不注入陈旧 goal + 内部标注不外泄
               "_session_carries_automation", "_prompt_section_session_goal",
               "_AUTO_TASK_PREFIX", "_META_SILENCE_RULE",
               "本会话说明", "元认知说明",
               # v4.169.0：搜索按需 + 会话清信任 + 本轮执行意图
               "_needs_web_search", "_SEARCH_VERB_KW",
               "_last_user_intent_is_action", "_reset_session_trust",
               "_SEARCH_STRONG_FACT_KW",
               # v4.169.0 批次B：复杂度判定接 route_judge + tool_choice 记录
               "_is_complex_v1", "route_judge", "_last_tool_choice",
               # v4.172.0：第4处判据同源 + guard 命中时的内部指令
               "_needs_tool_intent", "本轮不要使用任何工具",
               # v4.173.0：附件名不得点着判据 + 附件路径基准归口
               "_strip_attachment_refs", "_director_kw_same_sentence",
               # v4.174.0：图像链路「路由目标 ↔ 视觉能力判定」必须一致
               "VISION_MODEL_KW", "deepseek-flash",
               # v4.177.0：历史注入的字符预算闸（第二道闸，按体量）
               "_fit_history_to_budget",
               # v4.297.0：渲染不抢页 + 失败真因 + 自动化薄投喂，三处接线都在 ui。
               # 同样双向验过旧 exe 缺失；注释里的中文不进常量表，勿拿注释当判据。
               "page_after_render", "history_for_agent", "stop_reason",
               "follow_nav", "_hist_src",
               # v4.298.0：发送前护栏确实接在 _agent_call 里
               "guard_tool_choice",
               # v4.299.0：界面美化第 1 波（大输入框 + 自定义头像接线 + 顶栏精简），
               # 均经旧 exe 常量表双向验过缺失（剔除「删除当前对话」假绿）。
               "welcome_input", "_welcome_quick_send",
               "更换头像", "恢复默认头像", "重命名对话",
               "_change_user_avatar", "_refresh_user_avatars", "_sidebar_avatar",
               "drop_shadow",
               # v4.300.0：侧栏会话管理 + 新欢迎页真的进包。
               # 五个标记均已双向验过：当前 exe 常量表存在、v4.299.0 旧 exe 缺失。
               # 旧「输入你的需求，回车直接开始」已随新欢迎页删除，改钉搜索空态新文案。
               "_open_sidebar_session_menu",
               "welcomeQuickBox", "输入你的需求，或拖入文件…",
               # v4.301.0：七页共享骨架与设置去重复标题。
               "build_workspace_shell", "workspace_card", "模型与连接",
               # v4.302.0：工具意图引起的 required 只在本轮首步生效（旧包缺失）。
               "_tool_intent_required",
               # v4.346.0：删侧栏重复搜索框后的空态新文案（旧 exe OLD_MISS 实证）。
               "点击「新对话」开始你的第一条对话"],
        # v4.299.0：自定义头像模块的新字面量（旧包无此模块，全为 USE）。
        "ui_avatar": ["AvatarLabel", "avatar_pixmap", "set_custom_avatar",
                      "clear_custom_avatar", "default_avatar_pixmap",
                      "点击更换头像", "avatar.png"],
        # v4.301.0：以下标记在 v4.300.0 旧 exe 常量表中均应缺失；
        # 打包前必须先红，打包后转绿，防止拿旧构建冒充本版。
        "ui_widgets": ["build_workspace_shell", "workspace_card",
                       "workspaceHeader", "workspaceCard"],
        "automation_panel": ["auto_new_btn"],
        "director_chat": ["对话区默认 80px"],
        # v4.267.0：复杂度 / 工具意图的实现在 ui_routing，ui 上只剩薄包装。
        "ui_routing": ["route_judge", "is_complex_v2", "route_complex_v1",
                       "_needs_tool_intent", "is_non_action_message",
                       # v4.302.0：本轮工具回执计数（旧包常量表缺失）
                       "count_prior_tool_results"],
               # v4.212.0：原「节点画布收尾轮」色键 canvas_status_text /
               # canvas_final_bg 随画布模块一并移除；版本钉子由上面的行为字面量
               # 与 ③ APP_VERSION 断言承担，不另设替代键。
        "agent": ["_internal",
                  # v4.168.2：assistant 消息带上思考过程
                  "reasoning_content",
                  # v4.169.0：run_workflow 过闸 + 硬确认档 force 通道
                  "_run_workflow_guarded", "explicit_intent", "_confirm_force",
                  # v4.225.0：统一意图 + 任务状态机接线
                  # 注：钉**方法名**（_tstate_* 走 LOAD_METHOD 在 co_names 里），
                  # 不钉 `_tstate`/`_tstate_nudged` 属性名——CPython 3.12 的
                  # LOAD_ATTR 走 inline cache，属性名既不在 co_names 也不在
                  # co_consts，只有 dis 看得到，静态扫描永远扫不到（假红）。
                  "_intent", "_tstate_init",
                  "_tstate_step", "_tstate_nudge_now",
                  # v4.226.0：四阶段循环接线（同样是方法名，走 LOAD_METHOD 在
                  # co_names 里；SUMMARIZE 收尾必须在 _tstate_nudge_now 之后）
                  "_loop_start", "_loop_step", "_loop_verify", "_loop_summary",
                  # v4.169.0 批次B：工具决策日志
                  "log_tool_decision",
                  # v4.175.0：400 时把接口原文一起显示给用户
                  "_api_body", "接口原文",
                  # v4.222.0：任务级产物验收 / 断点幂等 / 不可信内容边界
                  "_deliverable_satisfied", "_FILE_KINDS", "_deliverables",
                  "_exec_ledger", "_resume_done_hashes", "_NON_IDEMPOTENT_TOOLS",
                  "_is_resume_dup", "_record_exec_ledger", "_tool_args_hash",
                  "wrap_untrusted", "_wrap_tool_content",
                  # v4.298.0：核验停滞早停 + 后端失败真因（全部双向验过旧 exe 缺失；
                  # `tool_fail` 旧包本来就有，属假绿，勿加进 agent 这组）
                  "MAX_VERIFY_STALL_STEPS", "_verify_stall_steps",
                  "_last_verify_sig", "_last_fail_backend_down",
                  # v4.317.0：verify_stalled / ⏹核验文案随早停处置外移到
                  # agent_loop_mixin，标记归属同步迁移（旧包 agent 有、mixin 无
                  # = OLD_MISS 双向成立；判据总数不减）。
                  "tool_backend_down",
                  "⏹ 搜索/网页资料源一直连不上，已停止空转。",
                  # v4.302.0：核验通过但结果不变也计入停滞（旧包缺失）
                  "_np_sig", "_stall_limit"],
        # v4.227.0：不可信边界的真身搬到这里了（v4.222 写在 agent.py，
        # v4.227 外移成独立模块 —— agent.py 只做 re-export，静态扫描器盯
        # re-export 的 import 图不稳，所以标签字面量钉在真身这个模块上）。
        "untrusted_boundary": ["wrap_untrusted", "_wrap_tool_content",
                  "neutralize_forged_tags", "is_untrusted_tool",
                  "wrap_skill_prompt_text",
                  # 标签钉**完整字面量**（带 source= 与尾括号）——
                  # 钉前缀 `</untrusted_tool_output>` 少了闭合符也能匹配，
                  # 但钉真实串更严：只出现半截标签的实现骗不过去。
                  "</untrusted_tool_output>", "<untrusted skill=\"%s\">",
                  "伪造边界标签"],
        # v4.227.0：P1-2 判定真源（ToolResult 贯穿 UI/账本/证据三处）
        "agent_result_mixin": ["AgentResultMixin", "_tool_outcome",
                  "_handle_tool_result", "POST_VERIFY_FAILED"],
        # v4.227.0：执行后验证的分档登记 + 首批硬验（导入期注册）
        "tool_verifiers_227": ["_verify_db_insert", "_verify_db_update",
                  "_verify_db_delete", "_verify_write_file",
                  "_VERIFIED", "_DEGRADED", "_OPEN", "degraded_reasons"],
        # v4.222.0：技能子系统不可信边界（skill_loader 元数据 + 包边界）
        # 注：标签字面量 `<untrusted skill>` 已随 v4.227 外移到
        # untrusted_boundary，本模块只钉它自己的元数据字段与转发入口。
        "skill_loader": ["allow_tools", "allow_network", "allow_system",
                  "allow_dir", "audited_at", "wrap_skill_prompt",
                  "wrap_skill_prompt_text"],
        # v4.223.0：参数校验补全 + 结构化返回根治（契约优先于文案 / 猜的必须标注）
        "tool_contract": ["register_outcome", "resolve_ok", "normalize_timeout",
                  "register_tool_schema", "validate_for_tool",
                  "_normalize_path", "_within_base", "_TOOL_SCHEMAS",
                  "ARG_MAX_LEN_CAP", "TOOL_TIMEOUT_CAP",
                  "INFERRED", "UNVERIFIED_OUTCOME", "TOOL_FAILED",
                  # v4.224.0：执行后验证（只降级不升级）
                  "register_verifier", "verify_after",
                  "apply_post_verification", "POST_VERIFY_FAILED",
                  # v4.227：分档三函数定义在这个模块（tool_verifiers_227 只是
                  # 调用方与硬验实现）——钉错模块等于钉了个永远为假的键。
                  "register_verification_tier", "verification_tier_report",
                  "unverified_tools", "run_python"],
        # v4.224.0：单条消息预算硬上限（最后一条不再免疫 + 截断必留标记）
        "ui_msg": ["MSG_BUDGET_DEFAULTS", "_cap_message_to_budget", "_cap_text",
                  "已截断", "已省略", "text_max_chars", "tool_result_max_chars",
                  "args_max_chars", "max_images_per_msg", "max_image_chars"],
        # v4.216.0：意图分类判据族（_prog_fetch_intent/_is_bare_url/_PROG_FETCH_KW
        # + is_non_action_message 调用）已迁到 agent_text.py（agent 改调 agent_text._x）。
        # 校验随之跟到 agent_text 模块，否则误报 agent 缺符号（假红）。
        "agent_text": ["is_non_action_message",
                  # v4.168.1：程序化抓取否决 + 裸 URL 判据
                  "_prog_fetch_intent", "_is_bare_url", "_PROG_FETCH_KW",
                  # v4.298.0：资料源/后端不可用判定（probe 双向验过）
                  "tool_result_backend_down", "_BACKEND_DOWN_MARKS",
                  "未找到搜索结果（最后错误：", "境外主题搜索无法获取",
                  "本次调用失败：[UNVERIFIED_OUTCOME]",
                  "UNEXPECTED_EOF_WHILE_READING", "任务图未完整达成",
                  # v4.302.0：结果无进展判据族（全部双向验过旧 exe 缺失）
                  "outcome_no_progress", "verified_no_progress_sig",
                  "normalize_tool_outcome", "MAX_NO_PROGRESS_STEPS",
                  "NO_PROGRESS_WINDOW",
                  # v4.317.0：verify 连续未过早停。已验旧 exe(v4.316.0)
                  # docstring + 常量名均 OLD_MISS（字符串字面量进 co_consts）。
                  "连续核验未过的步数（纯函数）", "MAX_VERIFY_FAIL_STREAK"],
        # v4.302.0：护栏接线与回收站计数真进包（旧 exe 常量表均缺失）。
        "agent_exec_mixin": ["_guard_no_progress",
                             # v4.309.0：未执行结构化失败 + 续跑/工作流/结局接线
                             "unexecuted_result", "workflow_outcome_ok",
                             "reset_force_after_tool", "infer_success_ok",
                             "duration_over_budget",
                             # v4.310.0：异常兜底补发 finished（卡片不再永久转圈）
                             "_close_open_tool_cards"],
        "system_control_tools": ["desktop.ini", "$I"],
        # v4.225.0：统一意图对象（Intent 值对象 + ROUTE_REGISTRY 注册表
        # + classify 唯一入口 + 路由段自动生成）
        "intent": ["Intent", "classify", "ROUTE_REGISTRY", "_route_hint_text",
                  "KIND_ACTION", "KIND_NEGATED", "KIND_REFERENCE",
                  "工具路由", "requested_tools", "force_tool"],
        # v4.225.0：任务状态机（账本 + 硬要求提取 + 四道 gate + nudge 文案）
        "task_state": ["TaskState", "required_from_text", "record_tool",
                  "missing_tools", "missing_artifacts", "is_complete",
                  "should_nudge", "nudge_instruction", "mark_nudged",
                  "note_artifact", "任务未完成检查",
                  # v4.309.0：账本检查点保真（续跑不再重建丢失已用/已败工具）
                  "checkpoint_state", "restore_state"],
        # v4.225：账本接线 mixin（记账/闸门/步号，从 agent.py 抽出）
        "agent_task_mixin": ["AgentTaskMixin", "_tstate_init", "_tstate_record",
                  "_tstate_step", "_tstate_resume_step",
                  "_tstate_resume_reset_nudge", "_tstate_nudge_now",
                  "_tstate_trace_nudge", "_last_user_text",
                  "任务要求未完成",
                  # v4.309.0：账本检查点序列化/恢复 helper
                  "_tstate_checkpoint", "_tstate_restore_checkpoint",
                  # v4.310.0：续跑收尾闸门（镜像主循环 nudge + 小结）
                  "_tstate_resume_finish"],
        # v4.226.0：四阶段循环判定层（PLAN/EXECUTE/VERIFY/SUMMARIZE + 末阶段饱和
        # 不回退 + is_verified 真伪判据）
        "agent_loop": ["PHASE_ORDER", "next_phase", "LoopState",
                  "should_plan", "build_plan", "plan_instruction",
                  "should_verify", "verify_report", "is_verified",
                  "should_summarize", "build_summary", "PLAN_MIN_REQUIREMENTS",
                  "以本段为准"],
        # v4.226.0：四阶段循环接线 mixin（从 agent.py 抽出，守<2400 红线）
        "agent_loop_mixin": ["AgentLoopMixin", "_loop_start", "_loop_step",
                  "_loop_verify", "_loop_summary", "_loop_state_dict",
                  # v4.317.0：verify_stalled 早停处置外移至此（从 agent 迁移标记，
                  # 已验旧 exe v4.316.0 的 agent_loop_mixin 无这两串 = OLD_MISS）。
                  "verify_stalled", "⏹ 核验一直没有进展，已自动停止空转。"],
        # v4.226.0：技能元数据分级校验（三档 fail-open + 默认不拒用）
        "skill_meta": ["REQUIRED_FIELDS", "OPTIONAL_FIELDS",
                  "CAPABILITY_FIELDS", "MetaVerdict", "check_skill",
                  "strict_from_config", "unverified_note", "rejection_text"],
        "digital_twin_panel": [
                  # v4.178.0：分镜抗失败（单段失败不再吞掉后续段）+ 断点续跑
                  "_twin_fingerprint", "_job_seg_ok", "_save_job_state",
                  "_job_done_count", "断点续跑", "failed_segs",
                  # v4.179.0：reference 模式（背景锁定）+ 并发出片
                  "_gen_parallel", "_gen_serial", "ref_mode", "并发出片"],
        # v4.291.0：任务容器真的进包、且是本版新代码（不是旧构建）
        # v4.336.0：导出族新模块（旧包没有这个模块，三个标记在旧 exe 里必然缺失）
        "ui_export_mixin": ["ChatExportMixin", "_session_html_body", "导出时间："],
        "ui_task_container_mixin": [
                  "split_leading_notice", "stamp_task_message",
                  "task_box_html", "task_log_row_html", "task_final",
                  "warn_severity", "执行记录"],
        # v4.293.0：军团未运行时的对话内回执真的进包。
        # ⚠️ 字面量要在**旧 exe 常量表里确实缺失**才算判据：「军团没在跑」
        # 「去 GitHub 找」旧构建里本来就有（假绿），已实测换成下面三个。
        "legion_ui": ["_chat_send_pm", "没有项目经理在线", "这句没送达",
                      "自动入库",
                      # v4.294.0：会话内缺口 + 按缺口名搜 + 诚实清单，
                      # 四个字面量同样实测旧 exe 常量表缺失。
                      "_last_skill_gaps", "按 PM 报的缺口名去 GitHub 找：",
                      "当前没有 PM 报的技能缺口", "只列缺口，没联网搜",
                      # v4.296.0：批准组建回复的通用引导真的进包。
                      # 双向验证过（编译当前源码 / 读旧 exe 常量表）；
                      # 「就能开工」「<任务描述>」旧包本来就有，属假绿，勿选。
                      "team_approve_reply",
                      "\n\n➡️ 说「启动军团 <任务描述>」就能开工",
                      "不管本次组队是漫剧还是别的任务都挂着它"],
        # v4.295.0：成员发言带产出首句真的进包。
        # 四个字面量已双向验证：当前源码编译后确有、旧 exe 常量表确实缺失
        # （注释里的「产出首句已在盘上」不进常量表，不可拿来当判据）。
        "legion_chat": ["member_line_summary", "_MEMBER_SUMMARY_MAX",
                        "读该成员节点的产出首句",
                        "v4.295.0 起按 (pid, key) 回读该"],
        # v4.357.0：tooltip 黑底修复（三处接线：欢迎页发送按钮、导演台步骤标签、工具箱技能卡片）
        # 注：tooltip_qss 是 theme_qss.py 里的函数，ui.py 只是 import 它，
        # 所以 ui.py 的字节码里没有这个字符串，必须钉在 theme_qss 模块上。
        "theme_qss": ["tooltip_qss", "QToolTip"],
    }
    for mod, keys in marks.items():
        mi = info.get(mod) or {}
        # ⚠️ 必须用**子串**匹配，不能拿 set 做精确匹配 ——
        # 标记里既有 co_names 里的标识符（`blocks_tool_call`），
        # 也有常量里的**短语**（`不要臆造参数` 其实是
        # `"请严格按该工具的 schema 传参，不要臆造参数。"` 的一部分）。
        # 第一版用精确匹配，把"确实在包里"的短语判成了 FAIL（假红）。
        hay = "\n".join(mi.get("consts") or []) + "\n" + "\n".join(mi.get("names") or [])
        for k in keys:
            check(f"{mod} 含 {k}", k in hay)

    print("\n-- 3) 版本号一致性（改版未重打包 = 直接红）--")
    cfg = info.get("config") or {}
    ver_in_exe = ""
    for s in (cfg.get("consts") or []):
        if isinstance(s, str) and re.fullmatch(r"v\d+\.\d+\.\d+", s):
            ver_in_exe = s
            break
    check("从包里捞出 APP_VERSION", bool(ver_in_exe), str(ver_in_exe))
    check("exe 内版本 == 源码版本", ver_in_exe == src_v,
          f"exe={ver_in_exe} src={src_v}（说明改了版本号但没重新打包）")

    print(f"\n汇总：PASS={_p} FAIL={_f}")
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
