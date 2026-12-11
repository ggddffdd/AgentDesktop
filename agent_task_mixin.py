# -*- coding: utf-8 -*-
"""agent_task_mixin.py —— v4.225 Agent 任务账本接线（从 agent.py 抽出）

为什么要有这个文件
------------------
v4.225 给 agent.py 接任务状态机时净增了 121 行，把文件推到 **2468 行**，
撞了 v4.216 拆分时立的**拆分红线**（`tests/test_split_216.py` 的
`D2 agent.py < 2400 行` —— 那条判据的作用正是「防慢慢回弹」，把
ChatWindow / 判据族一点点搬出主类的成果又堆回来）。

处理方式沿用 v4.216 拆 `ChatAuditMixin` 的同一思路：**接线代码搬出
agent.py，主类只留调用点**。判据 `D2` 的阈值**不动**（那是红线，不是
可以商量的参数）—— 抬阈值等于把红线挪到自己脚下，测不出真回弹。

本Mixin 承接四件事（都在 agent.py 里只有一行调用点）：
  1. `_tstate_init(...)`     —— run() 开头建账本
  2. `_tstate_record(...)`   —— _handle_tool_result 里记一次工具调用
  3. `_tstate_step(...)`     —— 每步同步步号（含续跑轮不归零）
  4. `_sync_to_session(...)` —— v4.284.0（P0）外移：agent 回写会话历史
     （assistant.tool_calls + tool 结果）。当时 P0 修复给 agent.py 净增
     ~105 行撞拆分红线（2418 > 2400），按 v4.216/v4.225 既定模式搬出。
     它依赖宿主类的 `self.messages` / `self._seq_ctr` /
     `self._is_sync_writable` / `self._bound_sid` / `self._isolated`。

`task_state.should_nudge` / `nudge_instruction` 的**判定逻辑仍在
task_state.py**（那里才是账本本体，且已被判据 126 项覆盖）。本文件
只做「取账本 → 调判定 → 返回要不要 continue」的接线，不重复实现任何
判定 —— 避免两处判据漂移。

零行为变化保证：所有 try/except 都在，异常时返回「不介入」，主循环完全
按旧路径走（与v4.224 引入时的 fail-open 口径一致）。
"""
import json
import logging
import automation  # v4.284.0：_sync_to_session 回写主会话
import tool_contract  # v4.258.0（P1-6）：成败判定归一到单一真源（整模块导入）

log = logging.getLogger("dsdesktop")

VERSION = "v4.345.0"


class AgentTaskMixin(object):
    """AgentWorker 的任务账本接线（mixin，无 self 状态假设之外的东西）。

    被 mixin 的类必须能拿到：
      self._last_user_text()   —— 取最近一条 user 原话
      self._tstate             —— 账本（由本 mixin 建立）
      self._tstate_nudged      —— 本轮是否已注入过补做提示
      self.messages / self._seq_ctr / self._is_sync_writable /
      self._bound_sid / self._isolated   —— _sync_to_session 回写会话用
    """

    # --------------------------------------------------------
    # 0) 取最近一条 user 原话
    # --------------------------------------------------------
    def _last_user_text(self):
        """取最近一条 user 消息原文（给 intent.classify / 建账本用）。

        没有 user 消息（极端边界：system-only 上下文）时返回空串 ——
        classify 对空串返回 KIND_UNKNOWN，required_from_text 返回空，
        两者都不抛异常、不阻断。
        """
        try:
            for m in reversed(getattr(self, "messages", None) or []):
                if isinstance(m, dict) and m.get("role") == "user":
                    c = m.get("content")
                    if isinstance(c, str):
                        return c
                    if isinstance(c, list):
                        # 多模态：把 text part 拼起来给判据看（图片不参与路由）
                        return "".join(
                            str(p.get("text") or "")
                            for p in c if isinstance(p, dict)
                            and p.get("type") == "text")
        except Exception:
            pass
        return ""

    # --------------------------------------------------------
    # 0) 账本检查点序列化/恢复（v4.309.0 P2-2，从 agent.py 外移守拆分红线）
    # --------------------------------------------------------
    def _tstate_checkpoint(self):
        """返回可写进检查点的账本快照（无账本返回 None）。"""
        _t = getattr(self, "_tstate", None)
        return _t.checkpoint_state() if _t is not None else None

    def _tstate_restore_checkpoint(self, cp):
        """从检查点恢复账本，替代 run() 开头的重建。恢复失败保留重建结果。"""
        try:
            import task_state as _tsmod
            _ts = _tsmod.TaskState.restore_state(
                cp.get("tstate") if isinstance(cp, dict) else None)
            if _ts is not None:
                self._tstate = _ts
        except Exception:
            pass

    # --------------------------------------------------------
    # 1) 建账本
    # --------------------------------------------------------
    def _tstate_init(self, task_state):
        """run() 开头调一次：建账本 + 复位 nudge 标记。

        硬要求只认「用户**字面点名**了工具」，不认关键词命中 ——
        否则「帮我写一段口播文案」会因命中「口播」被逼去调 video_gen。
        """
        try:
            _t = self._last_user_text()
            try:  # v4.323.0 P1-12：remember 准入要比对本轮用户原话
                import memory_gate as _mg
                _mg.note_user_turn(_t)
            except Exception:
                pass
            self._tstate = task_state.TaskState(
                _t, [n for n, _w in task_state.required_from_text(_t)],
                # v4.289.5：第二类硬要求——用户显式要求产出文件（不点名工具）。
                # 口径见 task_state.SAVE_REQUIREMENT_POLICY（宁可漏，不可错）。
                expect_save=task_state.expect_save_from_text(_t))
        except Exception as e:
            log.warning("任务账本建立失败（已忽略，退化为不介入）: %s", e)
            try:
                self._tstate = task_state.TaskState()
            except Exception:
                self._tstate = None
        self._tstate_nudged = False

    # --------------------------------------------------------
    # 2) 记账
    # --------------------------------------------------------
    def _tstate_record(self, task_state, name, fn, result_str,
                       deliverables, failed_checker, tool_result=None):
        """_handle_tool_result 里调：记一次工具调用。

        `failed_checker(name, result_str) -> bool` 由调用方注入（本项目用
        既有 `_tool_result_looks_failed`）—— **不重新判定失败**，避免与
        主类里那份判据漂移；注入方报错则按成功记（fail-open：宁可少提示，
        不可误报未完成）。

        v4.226：`tool_result` 是 `tools.exec_tool()` 的原对象（ToolResult）。
        传了就**以它的 `.ok` 为准** —— 执行后验证失败（`error_code=
        POST_VERIFY_FAILED`）的信号追加在 msg 尾部、且不在任何字符串判据
        里，只看文案会把「验证失败」记成「成功」。判定真源仍是
        `agent_result_mixin._tool_outcome`，本方法不重复实现。
        """
        try:
            _ts = getattr(self, "_tstate", None)
            if _ts is None:
                return
            if tool_result is not None and hasattr(tool_result, "ok"):
                _ok = bool(tool_result.ok)
            else:
                try:
                    _ok = not failed_checker(name, result_str)
                except Exception:
                    _ok = True
            _args = fn.get("arguments") if isinstance(fn, dict) else None
            if isinstance(_args, str):
                try:
                    _args = json.loads(_args)
                except Exception:
                    _args = None
            _ts.record_tool(name, _args, result_str, ok=_ok,
                            step=_ts.current_step)
            # 工具自己报的产物也登记（覆盖「参数是相对路径、实际落在别处」）
            for _d in (deliverables or []):
                if isinstance(_d, (tuple, list)) and _d and _d[0]:
                    _ts.note_artifact(str(_d[0]), name)
            # v4.331.0：记完账把任务清单推给界面（清单只读账本，不自己判成败）
            _ck = getattr(self, "_checklist_running", None)
            if _ck is not None:
                _ck(name, False)
        except Exception as e:
            log.warning("任务状态机记账失败（已忽略）: %s", e)

    # --------------------------------------------------------
    # 3) 步号同步
    # --------------------------------------------------------
    def _tstate_step(self, step):
        """主循环每步开头调：同步步号到账本。"""
        try:
            _ts = getattr(self, "_tstate", None)
            if _ts is not None:
                _ts.current_step = int(step)
        except Exception:
            pass

    def _append_auto_resume_hint(self, max_steps, goal_hint):
        """Keep one current auto-resume instruction instead of stacking system prompts."""
        prefix = "【自动续跑提示】"
        self.messages = [
            m for m in self.messages
            if not (isinstance(m, dict) and m.get("role") == "system"
                    and str(m.get("content", "")).startswith(prefix))
        ]
        self.messages.append({
            "role": "system",
            "content": (f"{prefix}上一轮 Agent 已在 {max_steps} 步内执行了部分操作"
                        f"（请先阅读历史中的工具调用与结果）。任务尚未完成，请继续推进原始目标"
                        f"（{goal_hint}），直接从断点接着干，禁止再说「我来搜索/我开始」之类"
                        f"的空话，必须调用真实工具推进。"),
        })

    def _tstate_resume_step(self, base_steps, rstep):
        """续跑轮调：步号**延续**（base + 本轮），不归零。"""
        try:
            _ts = getattr(self, "_tstate", None)
            if _ts is not None:
                _ts.current_step = int(base_steps) + int(rstep)
        except Exception:
            pass

    def _tstate_resume_reset_nudge(self):
        """续跑轮调：放开 nudge 闸（主轮那次已注入过）。

        放开后仍受 `should_nudge` 的「本轮注入过」闸约束 → 续跑轮最多补
        一轮，不会变成无限补做循环。
        """
        self._tstate_nudged = False

    def _tstate_resume_finish(self, step, max_steps, tracer, agent_loop_mod):
        """v4.310.0 P2-2：续跑轮收尾闸门（镜像主循环 1471/1479 两道）。

        续跑「模型说做完了」的 break 此前**只有** break，没有：
          · 收尾闸门 `_tstate_nudge_now` —— 账本（子目标/产物）没达标就不再补轮；
          · 账本小结 `_loop_summary` —— 没有按事实出小结，结局失真修的是主循环。
        而续跑入口已调 `_tstate_resume_reset_nudge` 放开 nudge 闸，本闸门正好
        接上（一轮最多补一次，`should_nudge` 兜底防死循环）。

        返回 True = 已注入补做指令，调用方应 continue（再给模型一轮）；
        返回 False = 不介入，调用方按旧路径 break。
        """
        try:
            # v4.311.0：传账本对象而非模块形参（_tstate_nudge_now 内部用 self._tstate，
            # 但首参应给账本对象，避免以后有人用该形参时踩空）。
            if self._tstate_nudge_now(self._tstate, step, max_steps):
                self._tstate_trace_nudge(step, tracer)
                return True
            self._loop_summary(agent_loop_mod)
        except Exception as e:
            log.warning("续跑轮收尾闸门异常（已忽略）: %s", e)
        return False

    # --------------------------------------------------------
    # 4) 收尾闸门
    # --------------------------------------------------------
    def _tstate_nudge_now(self, task_state, step, max_steps):
        """收尾 `break` 前调：该不该补做？该则注入 messages 并返回 True。

        返回 True = 已注入指令，调用方应 `continue`（再给模型一轮）；
        返回 False = 不介入，调用方按旧路径 break（零行为变化）。

        四道 gate 全部在 `task_state.should_nudge` 里判定（该处有 126 项
        判据覆盖），本函数只负责执行副作用。
        """
        try:
            _ts = getattr(self, "_tstate", None)
            if _ts is None:
                return False
            if not _ts.should_nudge(step, max_steps,
                                    already_injected=self._tstate_nudged):
                return False
            _instr = _ts.nudge_instruction()
            if not _instr:
                return False
            _ts.mark_nudged()
            self._tstate_nudged = True
            self._force_next = True
            self._idle_steps = 0
            self._emit_status("⚠ 任务要求未完成，正在补做…")
            self.messages.append({"role": "user", "content": _instr,
                                  "_internal": True})
            log.info("任务状态机补做：%s", _ts.summary())
            return True
        except Exception as e:
            log.warning("任务状态机收尾闸门异常（已忽略）: %s", e)
            return False

    def _dag_precond_miss_now(self, task_state, step, max_steps):
        """相C：收尾 break 前调：dag 前置校验未满足 → 注入定向 nudge 再给一轮。

        返回 True = 已注入指令（调用方 continue 再给一轮）；
        返回 False = 不介入，调用方走旧路径 break。

        gate：复用 task_state 收尾闸门的「本轮注入过」标记 `_tstate_nudged` 作一轮闸，
        确保与 `_tstate_nudge_now` 不会在同一轮叠加成死循环；且 steps 须有余量。
        fail-open：任何异常 → 返回 False（退回原行为，绝不阻断主循环）。
        """
        try:
            dag = getattr(self, "_intent_dag", None)
            if dag is None:
                return False
            _ts = getattr(self, "_tstate", None)
            if _ts is None:
                return False
            # 一轮闸：本模块与 task_state 收尾闸门共用 _tstate_nudged，
            # 本轮已注入过任意一类 nudge 则不再注入，避免叠加成死循环。
            if getattr(self, "_tstate_nudged", False):
                return False
            if max_steps and int(step) >= int(max_steps):
                return False
            missing = _ts.precond_check(dag)
            if not missing:
                return False
            _instr = _ts.dag_nudge_instruction(missing)
            if not _instr:
                return False
            _ts.mark_nudged()
            self._tstate_nudged = True
            self._force_next = True
            self._idle_steps = 0
            self._emit_status("⚠ 检测到前置步骤未完成，正在补做…")
            self.messages.append({"role": "user", "content": _instr,
                                  "_internal": True})
            log.info("dag 前置校验补做：%s", _ts.summary())
            return True
        except Exception as e:
            log.warning("dag 前置校验异常（已忽略）: %s", e)
            return False

    def _tstate_trace_nudge(self, step, tracer):
        """收尾闸门放行后调：往步级追踪记一笔（tracer 可为 None）。"""
        try:
            if tracer is None:
                return
            _ts = getattr(self, "_tstate", None)
            tracer.trace(step, "nudge",
                         reason="任务状态机：子目标/产物未达标",
                         pending=(_ts.pending()[:4] if _ts else []))
        except Exception:
            pass

    # --------------------------------------------------------
    # 5) 结构化工具结果判定（v4.226）
    # --------------------------------------------------------
    def _tool_outcome(self, tool_result, name, result_str, failed_checker):
        """判定一次工具调用**实质**成功与否 —— 返回 (ok, err_head)。

        v4.226 存在的理由：`tools.exec_tool()` 自v4.223 起返回的是
        `ToolResult`，带 `ok` / `verified` / `error_code` / `retryable`
        这些**机器可读**字段；但调用方（agent.py 的串行与并发两条路径）
        立刻 `result_str, deliverables, schedule = ...` 解包成三元组，
        字段全丢。后续三处判断便退化成**看文案**：

          · `tool_finished` 的 UI 绿勾/红叉 → `result_str[:20]` 前缀匹配
          · 任务账本记账               → `_TOOL_FAIL_MARKS` 头 400 字匹配
          · 证据登记 + 幂等账本        → 同上

        而执行后验证（v4.224）把失败信号**追加在 msg 尾部**：

            '已写入 5 字符到 x\\n[执行后验证未通过] 同名进程仍残留3个'

        `error_code=POST_VERIFY_FAILED` 不在任何字符串判据里，标记又在尾部
        —— 工具正文一旦超过 400 字，`_TOOL_FAIL_MARKS` 连头 400 字都扫不到，
        于是**验证失败被记成成功**（实测：UI 绿勾 + 账本 ok=True）。
        这不是理论风险，是已复现的数据丢失。

        口径（优先级从高到低）：
          1. `tool_result` 是 `ToolResult`（有 `.ok`）→ **以它为准**。
             字符串一律不再参与判定，纯展示。
          2. 不是 `ToolResult`（占位/ 去重 / 用户取消 / 异常兜底这些
             根本没走 exec_tool 的分支）→ 退回注入的 `failed_checker`
             旧口径，不改变它们原有的成败结论。

        零行为变化：非 `ToolResult` 时与v4.225 完全一致。

        返回的 `err_head` 供证据登记用（截到 300 字，与旧口径同长度）。
        """
        # v4.258.0（P1-6）：**删掉本文件那份内联判定**，改委托到单一真源。
        #
        # 原状：本文件与 agent_result_mixin 各有一份实现，且已漂移 ——
        #   · 本份 `getattr(tr,"msg")` 没有 try 保护 → msg 是抛异常的 property
        #     时直接崩；result_mixin 那份返回 (False, '')。
        #   · AgentWorker 的 MRO 里 AgentTaskMixin 在 AgentResultMixin 之前，
        #     所以**运行时跑的正是这份会崩的**，而既有判据的桩只继承
        #     AgentResultMixin —— 判据打在了一份根本不会被调用的影子上。
        # 归一口径取**健壮的那份**（result_mixin 的 try 保护版），只加不减。
        # 上面的 docstring 里那句「本方法不重复实现」至此才名副其实。
        return tool_contract.tool_outcome(
            tool_result, name, result_str, failed_checker)

    def _tr_notable_flags(self, tool_result):
        """取ToolResult 上值得记账的诊断字段（供日志/排障，不参与判定）。

        刻意**不**返回 ok —— 成败判定只有 `_tool_outcome` 一个口径，
        避免两处判据漂移（与 `_tstate_record` 注入判据的同一原则）。
        """
        if tool_result is None or not hasattr(tool_result, "ok"):
            return {}
        out = {}
        for _f in ("verified", "error_code", "retryable"):
            try:
                _v = getattr(tool_result, _f, None)
            except Exception:
                continue
            if _v not in (None, False):
                out[_f] = _v
        return out


    @staticmethod
    def _sync_sig(m):
        """v4.284.0（P0）：`_sync_to_session` 的内容指纹 —— **四维**。

    比 v4.102 fix8 的三元组 `(role, content, tool_call_id)` 多一维
    `tool_calls`（id/name/arguments 规范化序列化）。为什么必须补：

    ui 侧 `stream_commit` 先把 assistant **纯文本**写进 session.messages，
    agent 侧随后才有「同 content + tool_calls」的完整版。三元组指纹把两者
    判成同一条 → 带调用版本被跳过 → session 里 tool 结果全部成孤儿 →
    续跑时 `_repair_tool_pairs` 按「无主即扔」整批丢弃 → 模型看不到自己
    调过什么（失忆重干 / 重复调工具 / 编造进度，「判断不准」与「工具调用
    不准」的共同温床）。实证：sessions.json 盘上 123 条 tool 结果 vs
    仅 5 条 assistant.tool_calls。
    """
        tcs = m.get("tool_calls") or []
        try:
            _tc_sig = json.dumps(
                [(tc.get("id"),
                  (tc.get("function") or {}).get("name"),
                  str((tc.get("function") or {}).get("arguments", "")))
                 for tc in tcs],
                ensure_ascii=False)
        except Exception:
            _tc_sig = ""
        return (m.get("role"), str(m.get("content") or ""),
                str(m.get("tool_call_id", "")), _tc_sig)


    def _trace_run_done(self, tracer, steps, duration_s, tool_calls):
        """Close the run trace with outcome and cumulative cost, if available."""
        try:
            outcome = self._infer_outcome(
                steps=int(steps or 0), duration_s=float(duration_s or 0),
                max_steps=int(getattr(self, "_max_steps", 0) or 0),
                step_limit_exhausted=(getattr(self, "_resumable_reason", "")
                                      in ("max_steps", "resume_exhausted")))
            self._final_outcome = outcome
            tracer.done(
                total_steps=int(steps or 0), total_duration_s=float(duration_s or 0),
                total_tokens=int(getattr(self, "_used_tokens", 0) or 0),
                tool_calls=int(tool_calls or 0),
                outcome=outcome,
            )
        except Exception:
            pass

    def _sync_to_session(self, mw):
        """把 agent 本轮产生的 assistant(tool_calls) + tool 结果回写到 session.messages，
        使『继续』时模型能看到真实断点（已搜了什么、结果是什么），而不是从零开始。

        对齐策略（④ 防御性优化）：
        - 主路径按 `_seq` 单调序号对齐：self.messages 中 `_seq` 大于 session 已记录最大
          `_seq` 的消息即为本次新增，直接写回；baseline 历史被打 `_seq=0` 哨兵，永不回写。
        - 兜底：若 session 尚无任何 `_seq`（首批运行），用内容指纹反向扫描定位历史边界
          （反向扫描避免重复消息命中错误首次出现），再写回其后的增量。

        v4.284.0（P0）：去重指纹升级为 `_sync_sig` 四维（含 tool_calls），且
        **同文缺调用时合并而非跳过**——session 侧已有 stream_commit 写入的纯文本
        assistant（base 三维相同、缺 tool_calls）时，把 agent 侧的 tool_calls
        补进那条既有消息：既不重复正文，又让紧随其后的 tool 结果在下轮有主可配
        （`_repair_tool_pairs` 不再把它们当孤儿丢弃）。
        """
        # v4.107：隔离会话（导演台独立对话条）一律不回写主会话历史。
        if getattr(self, "_isolated", False):
            return
        try:
            session = automation.bound_session(
                mw.store, getattr(self, "_bound_sid", None))
        except Exception:
            return
        if session is None:
            return
        existing = session.messages
        if not existing:
            return

        # 给 self.messages 中尚未编号的消息补单调序号（运行内递增，种子已在 __init__ 取
        # session 已有最大 _seq 之上，故跨运行不会撞号；baseline 已是 _seq=0 哨兵，跳过）。
        for m in self.messages:
            if isinstance(m, dict) and not isinstance(m.get("_seq"), int):
                self._seq_ctr += 1
                m["_seq"] = self._seq_ctr

        # 主路径：session 已记录过 _seq → 直接按序号对齐写回新增部分
        seqs = [m.get("_seq") for m in existing
                if isinstance(m, dict) and isinstance(m.get("_seq"), int) and m["_seq"] > 0]
        if seqs:
            max_seq = max(seqs)
            # v4.102 fix8：按内容指纹去重——stream_commit 已在 ui 侧把同一 assistant
            # 文本追加进 session（无 _seq），此处若再原样追加会导致每条回复/工具结果
            # 渲染两遍（用户实证：结论重复两次、工具卡片重复）。
            # v4.284.0（P0）：指纹升级为 `_sync_sig` 四维（含 tool_calls），且
            # **同文缺调用时合并而非跳过**（详见 _sync_sig 文档）——
            # stream_commit 写的纯文本 assistant 与 agent 侧「同 content + tool_calls」
            # 版本 base 三维相同，旧三元组判重跳过 → tool 结果全成孤儿被
            # _repair_tool_pairs 丢弃 → 续跑失忆。现在把 tool_calls 补进既有消息。
            _exist_sigs = set()
            _exist_by_base = {}
            for _em in existing:
                if isinstance(_em, dict):
                    _exist_sigs.add(self._sync_sig(_em))
                    if not _em.get("tool_calls"):
                        # 合并定位表：只收尚未带调用的（stream_commit 写的正是这种），
                        # 后写覆盖先写 → 指向最近一条同文消息（正是本轮刚提交的那条）。
                        _exist_by_base[self._sync_sig(_em)[:3]] = _em
            for m in self.messages:
                if not (isinstance(m, dict) and isinstance(m.get("_seq"), int)
                        and m["_seq"] > max_seq):
                    continue
                if not self._is_sync_writable(m):  # v4.108 M-14：内部消息不回写
                    continue
                _sig = self._sync_sig(m)
                if _sig in _exist_sigs:
                    continue
                _tgt = _exist_by_base.get(_sig[:3])
                if _tgt is not None and m.get("tool_calls") \
                        and not _tgt.get("tool_calls"):
                    # 同文、session 侧缺 tool_calls → 合并进既有消息（不重复正文）
                    _tgt["tool_calls"] = [dict(tc) for tc in m["tool_calls"]]
                    _exist_sigs.add(_sig)
                    continue
                _exist_sigs.add(_sig)
                existing.append(dict(m))
            return

        # 兜底：session 尚无 _seq（首批/旧会话），内容指纹反向扫描定位历史边界
        last_exist = existing[-1]
        start_idx = None
        # 反向扫描：取最后一条消息在 self.messages 中的「最后一次出现」，规避重复内容命中错误位置
        for i in range(len(self.messages) - 1, -1, -1):
            m = self.messages[i]
            if (m.get("role") == last_exist.get("role")
                    and m.get("content") == last_exist.get("content")
                    and m.get("role") != "system"):
                start_idx = i + 1
                break
        # v4.102 fix8：兜底追加也按指纹去重——stream_commit 已写入的同 content
        # assistant 不再重复追加（否则每条回复渲染两遍）
        # v4.284.0（P0）：同主路径，四维指纹 + 同文缺调用合并（见 _sync_sig 文档）
        _exist_sigs = set()
        _exist_by_base = {}
        for _em in existing:
            if isinstance(_em, dict):
                _exist_sigs.add(self._sync_sig(_em))
                if not _em.get("tool_calls"):
                    _exist_by_base[self._sync_sig(_em)[:3]] = _em

        def _write_back(m):
            _sig = self._sync_sig(m)
            if _sig in _exist_sigs:
                return
            _tgt = _exist_by_base.get(_sig[:3])
            if _tgt is not None and m.get("tool_calls") \
                    and not _tgt.get("tool_calls"):
                _tgt["tool_calls"] = [dict(tc) for tc in m["tool_calls"]]
                _exist_sigs.add(_sig)
                return
            _exist_sigs.add(_sig)
            existing.append(dict(m))

        if start_idx is None:
            # 无法对齐（例如结构变化），保守追加尾部增量
            for m in self.messages[-1:]:
                if self._is_sync_writable(m):  # v4.108 M-14
                    _write_back(m)
            return
        # v4.284.0（P0）：边界消息本身若带 tool_calls 而 session 侧同文消息没有
        # （stream_commit 只把文本写进了 session），先合并——否则反向扫描的边界
        # 落在带调用消息**之后**，下面的循环根本遍历不到它，紧随的 tool 结果
        # 回写后全成孤儿（主路径无此洞：那里按 _seq 全量遍历新消息）。
        _bm = self.messages[start_idx - 1]
        _le = existing[-1]
        if (isinstance(_bm, dict) and _bm.get("tool_calls")
                and isinstance(_le, dict) and not _le.get("tool_calls")):
            _le["tool_calls"] = [dict(tc) for tc in _bm["tool_calls"]]
        for m in self.messages[start_idx:]:
            if self._is_sync_writable(m):  # v4.108 M-14（原白名单 role in assistant/tool）
                _write_back(m)


__all__ = ["VERSION", "AgentTaskMixin"]