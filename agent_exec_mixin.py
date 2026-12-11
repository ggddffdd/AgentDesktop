# -*- coding: utf-8 -*-
"""agent_exec_mixin.py —— v4.289.4 工具执行/结算入口（从 agent.py 外移）

为什么要有这个文件
------------------
v4.289.4 给并发停止补「回收已启动 future + 只给未提交的调用补未执行回执」、
给去重签名补「按执行成功登记、工作流同口径」、给工具批次补异常兜底，
agent.py 因此涨到 **2440 行**，撞了 `tests/test_split_216.py` 的 D2 红线
（`agent.py < 2400 行`）。按项目纪律「处理 = 外移，不抬阈值」，整组搬到本 mixin。

承接五件事（agent.py 里只剩调用点）：
  1. `_run_concurrent`              —— 并发执行 + 停止语义
  2. `_safe_exec_tool_calls`        —— 批次异常兜底（保 done.emit 必达）
  3. `_fill_missing_tool_receipts`  —— 补齐 tool 回执（防下轮 API 400）
  4. `_remember_tool_sig`           —— 只登记「成功」的调用签名
  5. `_tool_sig_of`                 —— 单次调用的规范化签名

依赖宿主类提供：`_emit_status` / `tool_started` / `tool_finished` /
`_next_tool_index` / `_ctx_sid` / `_stop_requested` / `_tool_outcome` /
`_tool_result_looks_failed` / `_handle_tool_result` / `messages`。

零行为变化：方法体逐字搬移，`tools` / `context_manager` 仍是同一模块对象
（测试对 `tools.exec_tool` 的 patch 依旧生效）。
"""
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import context_manager
import tools
# v4.309.0：未执行调用必须构造结构化失败（见 agent._unexecuted_result 同源）
import execution_settle_309 as _es309
from tool_contract import ToolResult as _ToolResult


def unexecuted_result(msg, reason):
    """v4.309.0：构造「没真实执行」的结构化失败（全仓唯一 Helper，agent.py 也 import 它）。"""
    return _ToolResult.fail(msg, error_code=_es309.not_executed_code(reason))


def duration_over_budget(owner, duration_s):
    """v4.309.0 P2-3：超时判定用配置预算（非硬编码 180）。"""
    budget = getattr(owner, "_effective_duration_budget", None)
    if budget is None:
        try:
            import config
            budget = config.get_agent_time_budget(getattr(owner, "cfg", None))[0]
        except Exception:
            budget = 600
    # 经纯判据确认「用了配置预算、非硬编码 180」，fail-closed
    if not _es309.timeout_is_configured(hardcoded_180=False, budget_sec=budget):
        return bool(duration_s)  # 预算异常时按超时保守处理
    return bool(duration_s) and float(duration_s or 0) > float(budget)


def infer_success_ok(owner, tool_calls, deliverables=None, unmet=None):
    """v4.309.0 P2-3：_infer_outcome 的 success 闸门（账本/工作流/产物/真执行）。"""
    _tstate = getattr(owner, "_tstate", None)
    return _es309.infer_outcome_success(
        tstate_complete=(_tstate.is_complete() if _tstate is not None else True),
        wf_incomplete=bool(getattr(owner, "_workflow_incomplete", None)),
        deliverables_ok=(not unmet if deliverables else True),
        tool_called=(int(tool_calls or 0) > 0))


def reset_force_after_tool(owner):
    """v4.309.0 P1-3：续跑每轮执行工具后复位强制标志（判据在 execution_settle_309）。"""
    if _es309.continuation_should_reset_force(True):
        owner._force_next = False
        owner._force_retries = 0


def workflow_outcome_ok(owner):
    """v4.309.0 P1-2：工作流外层统一成败判定（早退/异常/未执行一律 False）。"""
    early = getattr(owner, "_wf_early_reason", None)
    return _es309.workflow_guard_ok(
        incomplete=getattr(owner, "_workflow_incomplete", None),
        executed=(early is None), early_return=(early is not None))


def workflow_early_exit(owner, reason, msg=None):
    """v4.309.0 P1-2：工作流 guard 早退——设置未完整标志 + 早退原因。

    若传 msg 则原样返回它（供 `return workflow_early_exit(self, ...)` 单行用法）；
    外层据此用 workflow_guard_ok(early_return=True) 判 ok=False。
    """
    try:
        owner._wf_early_reason = reason
        owner._workflow_incomplete = {
            "early_exit": reason,
            "error_code": _es309.not_executed_code(reason),
        }
    except Exception:
        pass
    return msg


# 向后兼容本模块内的旧引用名
_unexecuted_result = unexecuted_result


log = logging.getLogger("dsdesktop")


class AgentExecMixin(object):
    """工具执行与结算入口（并发、回执补齐、签名登记、异常兜底）。"""

    def _fill_missing_tool_receipts(self, tool_calls, content):
        """给还没有 tool 回执的调用补占位消息。

        assistant 消息里的 tool_calls 已落库，缺对应 tool 回执会让下一轮 API 400
        （会话带毒）。停止、异常兜底、工作流接管共用这一份补齐逻辑。
        """
        try:
            _done_ids = {m.get("tool_call_id") for m in self.messages
                         if isinstance(m, dict) and m.get("role") == "tool"}
            for tc in (tool_calls or ()):
                if not isinstance(tc, dict):
                    continue
                _id = tc.get("id")
                if not _id or _id in _done_ids:
                    continue
                self.messages.append({
                    "role": "tool",
                    "tool_call_id": _id,
                    "content": content,
                })
                _done_ids.add(_id)
        except Exception as e:
            log.warning("补占位回执失败（已忽略）: %s", e)

    def _safe_exec_tool_calls(self, tool_calls, mw, APP_DIR):
        """`_exec_tool_calls` 的异常兜底版本。

        v4.289.4（2026-10-27 核实修复）：工具批次里的意外异常（如并发停止时
        补占位段的 AttributeError）会直接穿出 `_run_inner` 主循环 —— 跳过收尾段
        → `done.emit()` 不发 → UI busy 不复位、断点不写、会话缺 tool 回执。
        这里兜住并补齐回执，保证收尾一定跑得到。
        """
        try:
            self._exec_tool_calls(tool_calls, mw, APP_DIR)
        except Exception as e:
            log.error("工具批次执行异常（已兜底，防会话带毒）: %s", e)
            self._fill_missing_tool_receipts(
                tool_calls, "（系统提示：该工具调用执行异常，未取得结果。）")
            # v4.310.0 P3-2：补回执只解决「下轮 API 400」，不解决 UI 卡片转圈 ——
            # 已 started 未 finished 的卡片必须补发失败收尾，否则永久 running。
            self._close_open_tool_cards(
                "（系统提示：该工具调用执行异常，未取得结果。）")

    def _remember_tool_sig(self, name, args):
        """登记「已成功执行」的调用签名，供死循环护栏判定。

        v4.289.4：原实现把签名登记放在执行**之前**，失败的调用也留表 →
        下一轮同参重试被当死循环直接拦掉。改为只记成功（`_handle_tool_result`
        与 run_workflow 分支在确认成功后才调本方法），护栏语义收敛为
        「同参数重复**成功**调用」才算空转；签名统一 `sort_keys`，与批内去重同口径。
        """
        try:
            if not isinstance(getattr(self, "_recent_tool_sigs", None), list):
                self._recent_tool_sigs = []
            _args = args if isinstance(args, dict) else {}
            sig = (str(name), json.dumps(_args, sort_keys=True, ensure_ascii=False))
            if sig not in self._recent_tool_sigs:
                self._recent_tool_sigs.append(sig)
            self._recent_tool_sigs = self._recent_tool_sigs[-12:]
        except Exception:
            pass

    def _guard_no_progress(self, tool_calls, idempotent_read):
        """v4.302.0：连续多次执行同一工具且回执一字未变 → 整批拦截，逼模型收尾。

        旧的「同参数全等」护栏只看工具名+参数，模型改个变量名就绕过去；
        本护栏只看「最近 N 条真实回执有没有推进」。白名单由 agent.py 传入
        （`_IDEMPOTENT_READ` 单一真源），不在本文件另抄一份判定，避免漂移。
        返回 True 表示已拦截、调用方应直接 return。
        """
        import agent_text
        names = {tc.get("function", {}).get("name", "")
                 for tc in (tool_calls or ()) if isinstance(tc, dict)}
        if (not names or (names & idempotent_read)
                or not agent_text.outcome_no_progress(self.messages)):
            return False
        self.tool_log.emit({
            "name": "护栏", "args": "",
            "result": "连续多次执行同一工具且结果一字未变，已拦截空转，请直接给出正文回答。",
        })
        self._fill_missing_tool_receipts(
            tool_calls,
            "（系统提示：该工具连续多次返回相同结果、任务没有进展，"
            "已拦截本批调用，请直接基于已有信息给出正文回答。）")
        self._guard_blocked = True
        return True

    def _tool_sig_of(self, tool_call):
        """取单个 tool_call 的执行签名（与批内去重、死循环护栏同口径）。"""
        try:
            fn = tool_call.get("function", {}) if isinstance(tool_call, dict) else {}
            name = str(fn.get("name", "") or "")
            try:
                args = json.loads(fn.get("arguments", "{}") or "{}")
            except Exception:
                args = {}
            if not isinstance(args, dict):
                args = {}
            return (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
        except Exception:
            return ("", "{}")

    def _invoke_tool(self, mw, app_dir, name, args, dec):
        """执行一次工具调用并把异常归一为四元组（**唯一** exec_tool 调用点）。

        v4.289.5（2026-10-27）：收敛执行入口。此前 `_run_serial` 里
        「确认后执行」与「免确认执行」是两份逐字重复的 try/except，并发路径
        又自己写第三份 —— 三处兜底文案与返回值形状迟早漂移。
        本方法只管「跑一次 + 归一」，权限决策与人工确认留在调用方。

        返回 `(result_str, deliverables, schedule, tool_result)`；
        异常时 `tool_result=None`（下游 `_tool_outcome` 退回文案判据）。
        """
        try:
            _tr = tools.exec_tool(
                mw.cfg, app_dir, name, args,
                should_stop=lambda: self._stop_requested,
                perm_ctx=dec)
            result_str, deliverables, schedule = _tr
            return result_str, deliverables, schedule, _tr
        except Exception as e:
            log.warning("工具执行崩溃 %s: %s", name, e)
            # v4.309.0 P1-1：崩溃 = 未执行，结构化失败（原返回 None 会被误记成功）
            _msg = f"工具执行崩溃：{e}"
            return _msg, [], None, _unexecuted_result(_msg, "crash")

    def _emit_tool_started(self, name, args, idx, total):
        """发射「工具开始」信号（三条路径共用的唯一发射点）。"""
        try:
            # v4.310.0 P3-2：维护「已开始未结束」卡片序号集，供异常兜底补发 finished
            # （串行 decide 抛异常时卡片停在 running，_fill_missing_tool_receipts 只补
            # 回执不补 finished → 永久转圈；此处登记，_close_open_tool_cards 收尾）。
            _open = getattr(self, "_tool_open_cards", None)
            if _open is None:
                _open = {}
                self._tool_open_cards = _open
            # v4.311.0：记 {idx: 原名}——收尾补发时必须用原名，UI 侧
            # _on_tool_finished 按 rec["name"]==name 才原位替换；用假名会新建卡、
            # 原卡照旧 running（v4.310.0 用 "（工具异常）" 踩过此坑）。
            _open[idx] = name
            _ck = getattr(self, "_checklist_running", None)   # v4.331.0：清单项标「进行中」
            if _ck is not None:
                _ck(name, True)
            self.tool_started.emit({
                "name": name, "args": args, "index": idx, "total": total,
            })
        except Exception:
            pass

    def _emit_tool_finished(self, name, result_str, idx, duration_ms, ok):
        """发射「工具完成」信号（三条路径共用的唯一发射点）。

        成败取 `_tool_outcome` 的结论（ToolResult.ok 优先），不看文案前缀。
        """
        try:
            _tracer = getattr(self, "_active_tracer", None)
            if _tracer is not None:
                _tracer.trace(
                    idx, "tool_result", tool_name=str(name or ""),
                    success=bool(ok), duration_ms=int(duration_ms or 0),
                    result_chars=len(str(result_str or "")),
                )
        except Exception:
            pass
        try:
            _open = getattr(self, "_tool_open_cards", None)
            if _open is not None:
                _open.pop(idx, None)
            self.tool_finished.emit({
                "name": name,
                "result_preview": str(result_str)[:200],
                "index": idx,
                "success": bool(ok),
                "duration_ms": int(duration_ms),
            })
        except Exception:
            pass

    def _close_open_tool_cards(self, result_str):
        """v4.310.0 P3-2：给还没收到 finished 的卡片补发失败收尾。

        异常兜底时调用：started 已发、finished 未发的卡片若一直不补，
        UI 卡片停在 running 永久转圈。逐张按失败结算（ok=False）。
        """
        try:
            _open = getattr(self, "_tool_open_cards", None)
            if not _open:
                return
            # v4.311.0：按登记的**原名**补发，UI 才能原位替换（v4.310.0 用
            # "（工具异常）" 作 name，rec["name"]==name 不匹配 → 新建卡、原卡转圈）。
            for _idx, _nm in list(_open.items()):
                self._emit_tool_finished(_nm, result_str, _idx, 0, False)
        except Exception as e:
            log.warning("补发工具 finished 失败（已忽略）: %s", e)

    def _peel_bad_args(self, tool_calls):
        """v4.323.0 P1-5：参数 JSON 坏掉的调用不执行，补一条失败回执让模型重发。

        ui._agent_call 已把解析失败的参数换成带 BAD_ARGS_KEY 的合法 JSON
        （历史里保得住、下轮 API 不 400）。这里在权限决策 / 确认弹窗**之前**拦下：
        不会拿空参数弹一个看不懂的确认框，更不会用 {} 真去执行。返回其余调用。
        """
        from tool_contract import bad_args_error, bad_args_receipt
        kept = []
        for tc in tool_calls or []:
            fn = tc.get("function", {}) if isinstance(tc, dict) else {}
            fn = fn if isinstance(fn, dict) else {}
            err = bad_args_error(fn.get("arguments"))
            if not err:
                kept.append(tc)
                continue
            name = fn.get("name", "")
            msg = bad_args_receipt(name, err)
            log.warning("工具参数解析失败，未执行 %s：%s", name, err)
            self._handle_tool_result(tc, name, fn, msg, [], None,
                                     tool_result=unexecuted_result(msg, "bad_args"))
        return kept

    def _run_concurrent(self, tool_calls, mw, APP_DIR):
        """并发执行工具调用（`tool_calls` 是 `[(tool_call, decision), ...]`）。

        v4.289.4（2026-10-27 核实修复）停止语义对齐串行路径：
          ① 停止后不再提交新工具；
          ② 已提交的 future **全部回收**，走 `_handle_tool_result` 记真实结果
             （工具已执行完、副作用可能已发生，结果不能丢）；
          ③ 只有确实没提交的调用才补「未执行」回执。
        原实现在 `as_completed` 里 `if stop: continue` 跳过回收，收尾又对
        `(tc, dec)` 元组调 `.get()` → 停止并发批次必抛 AttributeError，
        已执行工具的账本/ledger/交付物全丢。
        """
        # v4.245.0（审查报告 T-3）：空批次直接返回，防 max_workers=0 抛 ValueError。
        if not tool_calls:
            return
        max_workers = min(len(tool_calls), 5)
        total = len(tool_calls)
        self._emit_status(f"并发执行 {total} 个工具（{max_workers} 线程）…")
        # 收尾补占位要用纯 tool_call 列表（入参是 (tc, dec) 元组）
        _all_tc = [(_x[0] if isinstance(_x, (tuple, list)) else _x)
                   for _x in tool_calls]

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {}
            _seen_sigs = set()  # v4.120：批内完全重复调用去重（同 _run_serial）
            for _seq_idx, (tc, _dec) in enumerate(tool_calls):
                fn = tc.get("function", {})
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments", "{}") or "{}")
                except Exception:
                    args = {}
                _sig = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
                if _sig in _seen_sigs:
                    log.info("批内重复调用已去重: %s", name)
                    # v4.309.0 P2-1：并发去重占位不得记成功洗掉前次真实失败
                    _dup_msg = "（与本次批内上一调用完全重复，已自动去重）"
                    self._handle_tool_result(
                        tc, name, fn, _dup_msg, [], None,
                        tool_result=_unexecuted_result(_dup_msg, "duplicate"))
                    continue
                _seen_sigs.add(_sig)
                # v4.108 M-25：卡片 id 用全局单调序号（并发批内各工具唯一）
                idx = self._next_tool_index()
                if self._stop_requested:
                    self._emit_status("⏹ 已停止（用户请求）")
                    break  # v4.289.4：未提交的调用留给下方统一补「未执行」回执
                # 发射工具开始信号（唯一发射点）
                self._emit_tool_started(name, args, idx, total)
                t0 = time.time()
                # 审计修复 E1：线程池工作线程是全新线程，不继承 thread-local——
                # 在任务函数内先注入默认 sid，并发执行的 context 工具同样命中当前会话。
                _ctx_sid = self._ctx_sid
                # v4.244.0（审查报告 T-2）：_dec 由 _exec_tool_calls 批次级 decide 统一传入
                # （已含 task_risk + needs_user 校验），worker 内不再二次 decide——那处重算
                # 既漏 task_risk 又不校验 needs_user，且只带来风险不带来信息。
                # v4.289.5：执行统一走 `_invoke_tool`（全仓唯一 exec_tool 调用点）。
                def _exec_with_ctx(_name=name, _args=args, _sid=_ctx_sid,
                                  _dec_ctx=_dec):
                    if self._stop_requested:
                        _msg = "⏹ 用户已停止，工具尚未开始执行。"
                        return (_msg, [], None,
                                _unexecuted_result(_msg, "stopped"))
                    context_manager.set_default_sid(_sid)
                    return self._invoke_tool(mw, APP_DIR, _name, _args, _dec_ctx)
                futures[pool.submit(_exec_with_ctx)] = (tc, t0, idx)

            for future in as_completed(futures):
                # v4.289.4：不再因停止而跳过——future 已提交且必然执行完（with 会 join），
                # 跳过回收等于把真实结果、账本记录和交付物一并丢掉。
                tc, t0, idx = futures[future]
                fn = tc.get("function", {})
                name = fn.get("name", "")
                try:
                    result_str, deliverables, schedule, _tr = future.result()
                except Exception as e:
                    result_str = f"工具执行异常：{e}"
                    deliverables = []
                    schedule = None
                    # v4.310.0 P3-1：此前 _tr=None，_tool_outcome 退回文案判据，
                    # 而 _TOOL_FAIL_MARKS 无「异常」→ 判成功 → 连带登记成功签名。
                    # 改结构化失败（CRASH），与串行/崩溃分支同口径。
                    _tr = _unexecuted_result(str(e), "crash")

                dt = int((time.time() - t0) * 1000)
                _okc = self._tool_outcome(
                    _tr, name, result_str,
                    self._tool_result_looks_failed)[0]
                # 每个 started 都必须有 finished。停止请求只阻止尚未提交的调用；
                # 已提交工具按真实结果结算，保持 UI 与任务账本一致。
                _final_ok = _okc
                self._emit_tool_finished(name, result_str, idx, dt, _final_ok)
                self._handle_tool_result(
                    tc, name, fn, result_str, deliverables, schedule,
                    tool_result=_tr)

        # v4.108 H-03 / v4.289.4：为所有未拿到回执的调用补占位（防下轮 API 400）。
        # 已执行的走上面的结算入口；落到这里的只有「停止后未提交」的调用。
        self._fill_missing_tool_receipts(
            _all_tc, "（系统提示：用户已停止任务，该工具调用未执行。）")
