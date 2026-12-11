# -*- coding: utf-8 -*-
"""agent_loop_mixin.py —— v4.226 四阶段循环接线（从 agent.py 抽出）

为什么单独一个文件
------------------
与 v4.225 的 `agent_task_mixin.py` 同理：v4.216 立的拆分红线
（`tests/test_split_216.py` 的 `D2 agent.py < 2400 行`）作用是**防慢慢回弹**，
阈值不能抬。所以四阶段循环的**接线**搬出 agent.py，主类只留一行调用点。

分工（刻意不重叠）
------------------
    agent_loop.py        阶段常量 / LoopState / 五个门的判定（纯逻辑，可单测）
    agent_loop_mixin.py  取状态 → 调判定 → 执行副作用（注入消息、发信号）
    agent.py             一行调用点

**判定逻辑一律不在本文件实现** —— 两处判据漂移是本项目明确吃过的坑
（见 MEMORY.md 二·3）。这里只有「拿到结果后做什么」。

零行为变化保证
--------------
`should_plan` 只在「硬要求 ≥ 2 项 + 第一步」时为真（单硬要求 / 纯咨询一律
False）；`should_verify` 只固化记录、**不注入**补做指令（那唯一真源仍是
task_state.should_nudge）；`should_summarize` 要求「有硬要求 + 有事实 +
非空文本」三条件。任一为假 → 完全走 v4.225 的旧路径。

所有方法 fail-open：异常 → 返回「不介入」，主循环照旧。
"""
import logging
import hashlib

log = logging.getLogger("dsdesktop")

VERSION = "v4.337.0"


class AgentLoopMixin(object):
    """AgentWorker 的四阶段循环接线（无 self 状态假设之外的东西）。

    被 mixin 的类需能拿到：`_tstate`（v4.225 账本）、`messages`、
    `_emit_status`、`_force_next`。
    """

    @staticmethod
    def _step_response_signature(content, tool_calls):
        """为复读护栏生成完整响应指纹，避免截断长参数导致误判。"""
        fingerprints = []
        for tc in tool_calls or ():
            fn = tc.get("function", {}) if isinstance(tc, dict) else {}
            name = str(fn.get("name", "") or "") if isinstance(fn, dict) else ""
            args = fn.get("arguments", "") if isinstance(fn, dict) else ""
            digest = hashlib.sha256(str(args).encode("utf-8", "replace")).hexdigest()
            fingerprints.append((name, digest))
        return (str(content or ""), tuple(fingerprints))

    # --------------------------------------------------------
    # 1) 循环启动：建 LoopState + 判定要不要注入计划
    # --------------------------------------------------------
    def _loop_start(self, agent_loop, dag=None):
        """run() 开头调一次：建阶段状态 + （若门槛满足）注入计划清单。

        相B（v4.241.0）：传入意图层分解出的 ActionDAG（可能 None），让 PLAN 三函数
        输出带依赖边的清单（生成→落盘不可跳过）。

        返回 True = 已注入计划（调用方据此把阶段推进到 EXECUTE）。
        """
        try:
            ts = getattr(self, "_tstate", None)
            goal = ts.goal if ts is not None else ""
            self._loop = agent_loop.LoopState(goal)
            self._plan_keys = []          # v4.331.0：给界面的任务清单（只有注入了计划才有）
            self._plan_running = {}       # v4.333.0：{工具名: 进行中次数}，同名并发不互相清掉
            if not agent_loop.should_plan(
                    ts.required_tools if ts is not None else (), dag=dag):
                self._loop.enter(agent_loop.PHASE_EXECUTE, 0)
                return False
            plan = agent_loop.build_plan(
                goal, ts.required_tools if ts is not None else (), dag=dag)
            instr = agent_loop.plan_instruction(plan, dag=dag)
            if not instr:
                self._loop.enter(agent_loop.PHASE_EXECUTE, 0)
                return False
            self._loop.plan = list(plan or [])
            self._loop.plan_injected = True
            self._loop.enter(agent_loop.PHASE_EXECUTE, 1)
            self.messages.append({"role": "system", "content": instr,
                                  "_internal": True})
            self._emit_status("📋 已按用户点名的要求建立任务清单")
            log.info("四阶段循环：注入计划 %d 项", len(self._loop.plan))
            # v4.331.0：同一份清单推给界面（输入框上方逐项打勾）
            self._plan_keys = agent_loop.checklist_keys(
                ts.required_tools if ts is not None else (), dag=dag)
            self._emit_checklist()
            return True
        except Exception as e:
            log.warning("四阶段循环初始化失败（已忽略，退化为不介入）: %s", e)
            self._loop = None
            return False

    # --------------------------------------------------------
    # 1b) v4.331.0：任务清单推给界面
    # --------------------------------------------------------
    def _emit_checklist(self):
        """按账本算出清单每项状态，经 plan_update 信号推给界面。

        没有清单（没注入计划）/ 宿主没有该信号（测试替身、无界面运行）→ 什么都不做。
        判定全在 agent_loop.checklist_snapshot，本方法只发信号。
        """
        try:
            keys = getattr(self, "_plan_keys", None)
            sig = getattr(self, "plan_update", None)
            if not keys or sig is None:
                return False
            import agent_loop as _al
            items = _al.checklist_snapshot(keys, getattr(self, "_tstate", None),
                                           getattr(self, "_plan_running", None) or ())
            if not items:
                return False
            sig.emit(items)
            return True
        except Exception as e:
            log.warning("任务清单推送失败（已忽略）: %s", e)
            return False

    def _checklist_running(self, name, running=True):
        """工具开始（running=True）/ 记完账（False）时调；只有清单里的工具才推送。"""
        try:
            keys = getattr(self, "_plan_keys", None)
            if not keys or name not in keys:
                return False
            cur = getattr(self, "_plan_running", None)
            if not isinstance(cur, dict):
                cur = {}
                self._plan_running = cur
            if running:
                cur[name] = cur.get(name, 0) + 1
            else:
                left = cur.get(name, 0) - 1   # v4.333.0：同名并发时要等最后一个记完账
                if left > 0:
                    cur[name] = left
                else:
                    cur.pop(name, None)
            return self._emit_checklist()
        except Exception:
            return False

    # --------------------------------------------------------
    # 2) 每步：同步步号（阶段本身不随步号推进，只记步）
    # --------------------------------------------------------
    def _loop_step(self, step):
        """每步同步步号到 LoopState（不推进阶段）。"""
        try:
            _lp = getattr(self, "_loop", None)
            if _lp is not None:
                _lp.step = int(step)
        except Exception:
            pass

    # --------------------------------------------------------
    # 3) 工具执行后：进 VERIFY 并固化核验记录
    # --------------------------------------------------------
    def _loop_verify(self, agent_loop):
        """工具批次执行完调：把账本结论固化成核验记录。

        **不注入任何指令** —— 「要不要补做一轮」的唯一真源是
        `task_state.should_nudge`（v4.225 收尾闸门）。本方法只标注阶段 +
        存记录，供总结阶段引用与日志归因。
        """
        try:
            _lp = getattr(self, "_loop", None)
            if _lp is None:
                return False
            ts = getattr(self, "_tstate", None)
            if not agent_loop.should_verify(ts, plan_injected=_lp.plan_injected):
                return False
            _lp.verification = agent_loop.verify_report(ts)
            _lp.verified = agent_loop.is_verified(ts)
            _lp.enter(agent_loop.PHASE_VERIFY, _lp.step)
            log.info("四阶段循环：核验 %s", _lp.summary())
            return True
        except Exception as e:
            log.warning("四阶段循环核验失败（已忽略）: %s", e)
            return False

    # --------------------------------------------------------
    # 3b) v4.320.0：核验停滞 / 连续未过 早停判定（从 agent.py 外移，守 <2400 红线）
    # --------------------------------------------------------
    def _verify_stall_check(self, lp, stall_steps, stall_limit):
        """连续核验未过 / 停滞则发停止信号并返回 True（调用方 break）。

        lp 当前 LoopState；stall_steps v4.298 原一字不变计数；
        stall_limit 该计数阈值。判定逻辑来自 agent_text 纯函数，本方法只做副作用。
        """
        import agent_text as _at
        verified = bool(getattr(lp, "verified", False)) if lp is not None else False
        has_report = bool(getattr(lp, "verification", None)) if lp is not None else False
        self._verify_fail_streak = _at.verify_fail_streak(
            getattr(self, "_verify_fail_streak", 0), verified, has_report)
        _fail_exceeded = self._verify_fail_streak >= _at.MAX_VERIFY_FAIL_STREAK
        if stall_steps < stall_limit and not _fail_exceeded:
            return False
        self._note_exit("verify_stalled")
        self._emit_status("⏹ 核验一直没有进展，已自动停止空转。")
        self.stream_commit.emit(
            "\n\n⏹ 连续多步核验结果一模一样、迟迟达不到目标，已停止空转。"
            "已完成的部分都保留了，可以点「继续」接着做，"
            "或把任务拆小、换个更明确的做法。")
        self._mark_resumable("verify_stalled")
        return True

    # --------------------------------------------------------
    # 4) 收尾：追加机器小结
    # --------------------------------------------------------
    def _loop_summary(self, agent_loop):
        """模型给纯文本结论后调：追加机器生成的执行小结。

        返回 True = 确实追加了（调用方可据此打日志）；False = 不介入。
        """
        try:
            _lp = getattr(self, "_loop", None)
            if _lp is None:
                return False
            ts = getattr(self, "_tstate", None)
            if not agent_loop.should_summarize(ts, emitted=_lp.summary_emitted):
                return False
            text = agent_loop.build_summary(ts)
            if not text:
                return False
            _lp.enter(agent_loop.PHASE_SUMMARIZE, _lp.step)
            _lp.summary_emitted = True
            self.stream_commit.emit("\n\n" + text)
            log.info("四阶段循环：已追加机器小结（阶段=%s）", _lp.phase)
            return True
        except Exception as e:
            log.warning("四阶段循环小结失败（已忽略）: %s", e)
            return False

    # --------------------------------------------------------
    # 6) v4.322.0 P0-3：续跑轮护栏（与主循环同口径）
    # --------------------------------------------------------
    # 续跑循环是 _run_inner 里手抄的第二份循环，原先只有超时 / token 熔断 / nudge，
    # 缺复读、追问、伪造、连续失败、核验停滞、工具后超时 —— 长任务后半段护栏全空。
    # 阈值与主循环局部常量一致（MAX_QUESTION_STEPS / MAX_FAIL_STEPS /
    # MAX_FAKE_RETRIES / MAX_VERIFY_STALL_STEPS）。判定仍调 agent_text 纯函数，
    # 本节只做副作用。所有方法 fail-open：异常 → 不介入。
    _RS_MAX_QUESTION = 3
    _RS_MAX_FAIL = 3
    _RS_MAX_FAKE = 3
    _RS_MAX_VERIFY_STALL = 8

    def _fake_ctx(self):
        """伪造判据的豁免上下文 (ran_ok, wrote_ok)，来自账本事实（P0-2）。"""
        import agent_text as _at
        try:
            _ts = getattr(self, "_tstate", None)
            ok_tools = list(getattr(_ts, "succeeded_tools", None) or ())
        except Exception:
            ok_tools = []
        return _at.fake_claim_context(ok_tools, getattr(self, "_deliverables", None))

    def _resume_round_timeout(self, round_t0, max_duration, reason):
        """续跑轮超时：发提示 + 标可续并返回 True。"""
        import time as _time
        _el = _time.time() - round_t0
        if _el <= max_duration:
            return False
        self._emit_status(f"⏰ 续跑轮超时（{int(_el)}s），已自动停止。")
        self.stream_commit.emit(f"\n\n⏰ 续跑轮执行超时（{int(_el)}秒），已自动停止。")
        self._stop_toast(f"续跑轮执行超时（{int(_el)}秒），已自动停止。", "warn")
        self._mark_resumable(reason)
        return True

    def _resume_pre_guard(self, resp, round_t0, max_duration):
        """续跑轮：模型返回后、写入 messages 前。返回 True = 调用方 break。"""
        try:
            if self._resume_round_timeout(round_t0, max_duration, "timeout"):
                return True
            import agent_text as _at
            content = resp.get("content") or ""
            _sig = self._step_response_signature(content, resp.get("tool_calls") or [])
            if _sig == getattr(self, "_last_step_sig", None):
                self._repeat_steps = getattr(self, "_repeat_steps", 0) + 1
            else:
                self._repeat_steps = 0
            self._last_step_sig = _sig
            if self._repeat_steps >= 2:
                self._note_exit("repeat_converged")
                self._emit_status("⚠️ 续跑中检测到重复输出（模型原地打转），已强制收敛…")
                self.stream_commit.emit(
                    "\n\n⚠️ 续跑中刚才的内容和工具调用重复出现，已停止循环。")
                self._force_next = False
                self._force_retries = 0
                return True
            if content and _at._looks_like_question(content):
                self._question_steps = getattr(self, "_question_steps", 0) + 1
            else:
                self._question_steps = 0
            if self._question_steps >= self._RS_MAX_QUESTION:
                self._note_exit("question_stopped")
                if content:
                    self.stream_commit.emit(content)
                self.stream_commit.emit(
                    "\n\n⚠️ 续跑中连续多次只追问、未推进任务，已自动停止。"
                    "请补充关键信息后重新发送。")
                self._emit_status("⚠️ 追问过多，已自动停止")
                return True
        except Exception as e:
            log.warning("续跑前置护栏异常（已忽略）: %s", e)
        return False

    def _resume_post_tool_guard(self, mw, round_t0, max_duration, agent_loop):
        """续跑轮：一批工具执行并落盘之后。返回 True = 调用方 break。"""
        try:
            if self._resume_round_timeout(round_t0, max_duration, "tool_timeout"):
                return True
            if self._step_tools_all_failed():
                self._fail_steps = getattr(self, "_fail_steps", 0) + 1
            else:
                self._fail_steps = 0
            if self._fail_steps >= self._RS_MAX_FAIL:
                self._note_exit("tool_fail")
                if getattr(self, "_last_fail_backend_down", False):
                    self._emit_status("⏹ 搜索/网页资料源一直连不上，已停止空转。")
                    self.stream_commit.emit(
                        "\n\n⏹ 续跑中搜索或网页资料源连续多次连不上，已停止空转。"
                        "已完成的部分都保留了，网络恢复后可以点「继续」。")
                    self._mark_resumable("tool_backend_down")
                else:
                    self._emit_status("⏹ 工具连续失败，已自动停止。请检查路径/命令。")
                    self.stream_commit.emit(
                        "\n\n⏹ 续跑中工具连续多次执行失败，已自动停止以避免空转。"
                        "已完成的部分都保留了，可以点「继续」。")
                    self._mark_resumable("tool_fail")
                self._sync_to_session(mw)
                return True
            # 核验停滞：与主循环同一判据（只比「未满足」项；核验通过但回执不变也算空转）
            import agent_text as _at
            self._loop_verify(agent_loop)
            _lp = getattr(self, "_loop", None)
            _v = ""
            if (_lp is not None and getattr(_lp, "verification", None)
                    and not getattr(_lp, "verified", False)):
                _v = repr([str(x) for x in _lp.verification
                           if str(x).startswith("未满足")])
            _np = ("" if _v else _at.verified_no_progress_sig(
                self.messages, bool(getattr(_lp, "verified", False))))
            _v = _v or _np
            if _v and _v != "[]" and _v == getattr(self, "_last_verify_sig", ""):
                self._verify_stall_steps = getattr(self, "_verify_stall_steps", 0) + 1
            else:
                self._verify_stall_steps = 0
            self._last_verify_sig = _v
            _limit = _at.MAX_NO_PROGRESS_STEPS if _np else self._RS_MAX_VERIFY_STALL
            if self._verify_stall_check(_lp, self._verify_stall_steps, _limit):
                self._sync_to_session(mw)
                return True
        except Exception as e:
            log.warning("续跑工具后护栏异常（已忽略）: %s", e)
        return False

    def _resume_fake_guard(self, content):
        """续跑轮纯文本分支：文字伪造工具调用。

        返回 "retry"（已注入纠正，调用方 continue）/ "stop"（调用方 break）/
        ""（不是伪造，照旧走）。
        """
        try:
            import agent_text as _at
            if not content or not _at._looks_like_fake_tool_call(
                    content, *self._fake_ctx()):
                return ""
            self._fake_steps = getattr(self, "_fake_steps", 0) + 1
            self._emit_status(
                f"⚠ 续跑中检测到伪造工具调用（第 {self._fake_steps}/{self._RS_MAX_FAKE} 次），"
                "正在强制真正执行…")
            self._force_next = True
            if self._fake_steps >= self._RS_MAX_FAKE:
                self._note_exit("fake_tool_stopped")
                self.stream_commit.emit(
                    "\n\n⚠️ 续跑中 Agent 多次用文字伪造工具调用（声称已执行实际却没有），"
                    "已停止。请明确下达具体操作后重试。")
                return "stop"
            self.messages.append({"role": "user",
                                  "content": self._AGENT_FAKE_TOOL_INSTR,
                                  "_internal": True})
            self._idle_steps = 0
            return "retry"
        except Exception as e:
            log.warning("续跑伪造检测异常（已忽略）: %s", e)
            return ""

    def _loop_state_dict(self):
        """LoopState 的可序列化快照（轨迹/日志用）；无状态返回 {}。"""
        try:
            _lp = getattr(self, "_loop", None)
            return _lp.to_dict() if _lp is not None else {}
        except Exception:
            return {}


__all__ = ["VERSION", "AgentLoopMixin"]