# -*- coding: utf-8 -*-
"""Agent 军团面板 v4.124.11

把「编排页」从单一小说流水线扩展成**可自定义团队的多项目军团**：

- 左栏：项目列表（多项目并存）+「+ 添加团队」**v4.124.6：🟡 中断项目标 + 续跑入口**
- 右栏：当前项目的波次编排（波内并行、波间串行）+ 成员增删改移
- 底部：给军团下任务 → 启动 → 实时日志 + 产出

v4.124.6 改动：断点续传 UI 入口（项目主面板 / 续跑按钮 / 弹窗选「续/重/取」）。
        详见 LegionWorker.resume_from 字段 + legion.has_checkpoint()。
v4.124.8 改动：联系项目经理对话框（两档：备忘进队列 / 急件本波跑完立即响应），
        每句话进审计账本（legion.record_message），PM 判定需重走流程时弹窗拍板。
v4.124.9 改动：修「点续跑没动静」三根因——补 _log_line 方法（原来调用不存在的方法
        抛 AttributeError 静默失败）、续跑时任务框空自动复用存档任务、续跑按钮文案
        起点波号 +1→+2 对齐日志。
v4.124.10 改动：修「第 3 波 FAIL 却续(第4波)」——每波完成落盘用 last_passed_wave
        （最后 PASS 的波）而非 wi（当前波索引），避免未验收/FAIL 的波被当"完成"、
        续跑跳过它；PASS 波后立即落盘持久化新进度。
v4.124.11 改动：验收链五修（实盘跑通失败的五个根因）——
        ① 空产出不得放行：parse_verdict(has_output=False) 强制打回，PM 写 PASS 也不翻盘；
        ② 续跑 run_id 补登记（legion.ensure_run）—— 旧 run_id 不在内存状态仓导致
           record_log/record_output 全哑火、PM 三件套全瞎（审校读不到产出就是这个坑），
           续跑时同时回填存档里前几波产出；
        ③ 标的锁死：涉及选品/选题的任务，选品波必须收敛唯一标的，否则 FAIL；
        ④ 交付物形态第一道闸：交的不是约定形态（报告/说明/提示词）直接 FAIL；
        ⑤ 读不到产出禁止脑补：PM 与审校必须写 FAIL + 「产出不可读」，禁止复述打回指令。
v4.135.0 改动：军团双页 + 原生对话页（本次）：
        把「所有决策/成果/建议在一个对话页实时交互」落地，右栏拆 QStackedWidget 双页：
        ① 编排页（页0）：原波次编排/成员管理/任务下发，低频配置态，不动；
        ② 对话页（页1）：新建 legion_chat.LegionChatPanel —— 原生 QTextEdit 时间线 +
           输入框（**刻意不内嵌网页**，复用 director_chat 范式，避免再拉 QWebEngine 进程）；
        ③ 运行中日志/成果/PM 汇报/重编请求**同步进对话流**（信号桥接 log_line/done/
           replan_request），PM 每波结束一句话进展 + 下一步 + 提醒；
        ④ 授权去自动挡：auth_request 不再模态 dlg.exec() 挡输入，改为渲染进对话页 + 自动
           切到对话页，大哥在对话框里「放行/打回/终止」做决策；模态按钮弹窗抽成 _open_auth_dialog
           兜底（对话页「授权弹窗」按钮触发，保留宪法第二章人手放行权）；
        ⑤ 轻量意图解析 legion_chat.parse_intent（纯规则不调 LLM）：abort>reject>pass 优先级，
           非授权语境一律 message 路由给 PM；
        ⑥ 历史持久化 LEGION_DIR/legion_chat/<pid>.json 跟随项目，换项目 reload_for_project
           清/载最近 40 条；左栏（项目列表 + 8 按钮）两页共用，所有 self.xxx 引用只改父级不删。
"""
import os
import copy
import json
import logging
import uuid

from PySide6.QtWidgets import (
    QWidget, QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QListWidget,
    QListWidgetItem, QLineEdit, QPushButton, QLabel, QTextEdit, QComboBox,
    QMessageBox, QGroupBox, QScrollArea, QDialogButtonBox, QAbstractItemView,
    QSizePolicy, QCheckBox, QSpinBox, QInputDialog, QStackedWidget,
    QSplitter, QTextBrowser, QPlainTextEdit, QMenu,
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize
from PySide6.QtGui import QBrush, QColor

import legion
from legion_worker import LegionWorker
from legion_chat import LegionChatPanel
# v4.208.0：空状态组件（波次成员空态）。组件自身惰性 import ui，不会循环依赖。
from empty_state import empty_state
from legion_status_widget import LegionStatusStrip, LegionAuditFeed
from ui import THEME
from ui import _nav_icon_qicon   # v4.354.0：按钮图标去 emoji（同 ui.py re-export）
from ui import clamp_dialog_to_screen as _clamp_dlg
from legion_feedback import notice as _notice, team_lineup_brief

log = logging.getLogger("legion")


def _fit_dlg(dlg, w, h):
    """v4.180.0：按屏幕可用区钳制弹窗尺寸 + 居中，保证底部按钮可见可点。

    替代裸 dlg.resize(w, h)/self.resize(w, h)：硬编码尺寸在笔记本缩放屏
    （可用高度可能只剩 600~880px）下会把底部按钮顶出屏幕，鼠标够不着。
    """
    try:
        _clamp_dlg(dlg, want_w=w, want_h=h)
    except Exception:
        try:
            dlg.resize(w, h)
        except Exception:
            pass
    return dlg


# ---- 审计修复 A6 残余：UI 保存统一走三方合并 ----
# legion.save_legion_merged 的 base 契约 = "UI 上次落盘时的自身快照"（不是盘内容）：
# 每次保存后把 self.data 深拷贝存档，下次落盘时锁内重读最新盘做三方合并——
# UI 没碰的键保留 worker 并发写（briefing/能力档案/新角色不再被旧快照覆盖），
# UI 改过的键以 UI 为准。self.data 本身不回灌（避免 Qt 子组件持嵌套引用被换尸），
# 展示侧陈旧是既有行为，无回退风险。
_LEGION_UI_BASE = {"snap": None}


def _ui_reset_legion_base(data):
    """重新 load_legion 后调用：base 跟随新视图重置。"""
    try:
        _LEGION_UI_BASE["snap"] = copy.deepcopy(data)
    except Exception:
        _LEGION_UI_BASE["snap"] = None


def _ui_save_legion(data):
    try:
        ok, _merged = legion.save_legion_merged(data, _LEGION_UI_BASE["snap"])
    except Exception as e:
        log.warning("军团数据合并保存异常，退化为整体覆盖: %s", e)
        ok = legion.save_legion(data)
    _ui_reset_legion_base(data)
    return ok


def team_approve_reply(rep):
    """v4.296.0：批准组建回复 = 原样报告 + 通用开工引导（Qt-free 纯函数）。

    旧版在报告尾巴无条件硬拼一句带具体任务名的固定示例，
    不管本次组队是漫剧还是别的任务都挂着它，看着像 PM 串台。
    ⚠️ 不把示例换成当前需求文本：_parse_launch_command 有 60 字上限，
       而组队需求允许 100 字，长需求照抄会被当普通留言（死指令）。
    ⚠️ 也不叫人点「▶ 启动军团」：批准组建后 task_edit 是空的，
       _run_legion 的缺任务检查会拦（半死指令）。
    """
    return str(rep or "") + "\n\n➡️ 说「启动军团 <任务描述>」就能开工"


class _NoWheelCombo(QComboBox):
    """v4.149.0：滚轮不切档的 QComboBox（军团编排页用）。

    为什么军团也要一份：**授权闸门（human/advisory/off）** 就在编排页上，它决定
    「每波是否停下来等大哥批准」—— 宪法第二章的红线。而 QComboBox 默认响应滚轮，
    光标滑过就切档；切档处理器 `_on_gate_changed` 会**直接落盘**到 legion.json。
    等于「滚过去一眼」就可能把『人手把关』降级成『关闭（一路跑完）』，零提示零确认。
    与 ui.py 的 `_NoWheelCombo` 同一策略：**未聚焦时忽略滚轮**，想滚轮换档先点它聚焦。
    """

    def wheelEvent(self, event):
        if not self.hasFocus():
            event.ignore()
            return
        super().wheelEvent(event)


def _add_skill_section_header(lst: QListWidget, text: str):
    """在 QListWidget 加一行不可勾选的分组标题（用于技能挂载的两段展示）。"""
    it = QListWidgetItem(text)
    # 不可选中 + 不可点：用户点上去没反应，视觉上像 header
    flags = it.flags() & ~Qt.ItemIsSelectable & ~Qt.ItemIsEnabled
    it.setFlags(flags)
    it.setForeground(QBrush(QColor("#666")))
    # 禁用样式加重一点：灰底
    it.setBackground(QBrush(QColor(THEME["row_gray_bg"])))
    lst.addItem(it)
    return it


# ============ 角色编辑器（7 要素）============
def _split_role_list(text):
    """顿号、逗号都拆。空项丢掉，顺序保留。"""
    parts = []
    for raw in str(text or "").replace("，", ",").replace("、", ",").split(","):
        s = raw.strip()
        if s and s not in parts:
            parts.append(s)
    return parts


class RoleEditor(QDialog):
    """团队成员编辑器：把角色拆成 7 个要素填，避免 prompt 写成一坨糊话。"""

    def __init__(self, role=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("团队成员 · 角色定义")
        # v4.180.0：不再硬编码 820 高（笔记本缩放屏下底部「确定/取消」会
        # 沉到屏幕外点不到）。改为记下期望值，由 clamp_dialog_to_screen
        # 在 exec 前钳进屏幕可用区；表单已包 QScrollArea，内容超出可滚动。
        self._want_size = (640, 820)
        r = role or legion.new_role()
        self._orig_role = dict(r) if isinstance(r, dict) else {}

        self.e_emoji = QLineEdit(r.get("emoji", ""))
        self.e_emoji.setFixedWidth(64)
        self.e_emoji.setPlaceholderText("🔍")
        self.e_name = QLineEdit(r.get("name", ""))
        # v4.123：分类（角色库 30 个后按组显示，自动组队也按组筛）
        self.c_category = QComboBox()
        self.c_category.addItems(legion.ROLE_CATEGORIES)
        self.c_category.setCurrentText(r.get("category") or "通用")
        self.c_category.setToolTip("角色分组，决定在选择器里归到哪一组")
        row_name = QHBoxLayout()
        row_name.addWidget(self.e_emoji)
        row_name.addWidget(self.e_name, 1)
        row_name.addWidget(QLabel("分组"))
        row_name.addWidget(self.c_category)

        self.e_mission = QTextEdit(r.get("mission", ""))
        self.e_mission.setFixedHeight(64)
        self.e_mission.setPlaceholderText("这个角色负责干什么，一句话说清")

        self.e_constraints = QTextEdit(r.get("constraints", ""))
        self.e_constraints.setFixedHeight(52)
        self.e_constraints.setPlaceholderText("不能做什么 / 必须遵守什么")

        self._orig_tools = [t for t in (r.get("tools") or [])
                            if isinstance(t, str) and t.strip()]
        self._tool_listed = legion.role_editor_tool_names()
        self.e_tools = QListWidget()
        self.e_tools.setSelectionMode(QAbstractItemView.MultiSelection)
        for t in self._tool_listed:
            it = QListWidgetItem(t)
            self.e_tools.addItem(it)
            if t in self._orig_tools:
                it.setSelected(True)
        self.e_tools.setFixedHeight(160)
        self.e_tools.setToolTip(
            "可多选，名单与当前工具池一致。"
            "留空 = 不使用列表里的工具。"
            "角色卡上已有、但这份列表里没有的工具（例如军团调度工具）保存时会保留。")

        self.e_model = QLineEdit(r.get("model", ""))
        # v4.148.2（模型分档）：取证/批量岗用便宜快模型省 token，终稿/决策岗用强模型。
        self.e_model.setPlaceholderText("留空=跟随主模型")
        self.e_model.setToolTip(
            "模型分档（对标 CrewAI per-agent right-sizing）：\n"
            "· 取证/批量岗（研究员、竞品分析师）→ 填便宜快档位（如「Agnes」），省 token；\n"
            "· 终稿/决策岗（写手、项目经理）→ 留空走主模型（DeepSeek）。\n"
            "档位名必须与 config.json 的 model_profiles 里的名字完全一致；\n"
            "填了但该档位没配 api_key，该成员会调用失败 —— 拿不准就留空。")
        self.e_model.setPlaceholderText("留空 = 跟随全局模型配置")

        self.e_output = QTextEdit(r.get("output_format", ""))
        self.e_output.setFixedHeight(52)
        self.e_output.setPlaceholderText("产出长什么样（格式要求）")

        self.e_quality = QTextEdit(r.get("quality", ""))
        self.e_quality.setFixedHeight(52)
        self.e_quality.setPlaceholderText("做到什么程度算合格")

        self.e_selfcheck = QTextEdit(r.get("self_check", ""))
        self.e_selfcheck.setFixedHeight(52)
        self.e_selfcheck.setPlaceholderText("交付前自检哪几项")

        self.e_tags = QLineEdit("、".join(
            str(t).strip() for t in (r.get("capability_tags") or [])
            if str(t).strip()))
        self.e_tags.setPlaceholderText("职责标签，顿号或逗号分开。保存后还在")
        self.e_aliases = QLineEdit("、".join(
            str(t).strip() for t in (r.get("aliases") or [])
            if str(t).strip()))
        self.e_aliases.setPlaceholderText("精确别名，顿号或逗号分开。组队按这些名字对上")

        # ---- ⑧ 挂载技能（v4.121.3 新增；v4.121.4 拆分两段；v4.121.5 归档元素带快照名）----
        # 运行时扫 skills 目录，不持久化。新建/改 SKILL.md 后重开编辑器立即可见。
        # 已挂载但被卸载的 slug 从成员 archived_skills 读，分两段展示：
        #   - 段 1：✓ 当前可挂载（已安装技能）
        #   - 段 2：⚠ 已下架但本项目仍挂着（灰显、可取消勾选=主动移除）
        # v4.121.5：archived_skills 元素从裸 slug 升级为 {slug, name, emoji} 字典，
        # UI 直接用存档里的 name/emoji 显示，不再用 _load_skill_prompt 拿（路径已无）。
        self._all_skills = legion.scan_available_skills()
        self.e_skills = QListWidget()
        self.e_skills.setSelectionMode(QAbstractItemView.MultiSelection)
        mounted = set(r.get("skills") or [])
        # v4.252.0：勾选真相（搜索重建时据此恢复勾选，不丢用户选择）
        self._selected_slugs = set(mounted)
        self._rebuilding_skills = False
        # 规范化 archived_skills：旧数据是 slug 字符串，新数据是 dict
        archived_raw = r.get("archived_skills") or []
        archived_norm = []
        for e in archived_raw:
            n = legion._normalize_archived_entry(e)
            if n:
                archived_norm.append(n)
        self._archived_norm = archived_norm
        self._selected_archived = {en.get("slug", "") for en in archived_norm}
        # v4.252.0：搜索框 + 分类分组（治「47 个技能要翻、记不得干嘛」）
        self.e_skill_filter = QLineEdit()
        self.e_skill_filter.setPlaceholderText("🔍 搜技能：名称 / 用途 / 分类")
        self.e_skill_filter.setClearButtonEnabled(True)
        self.e_skill_filter.textChanged.connect(self._on_skill_filter)
        self.e_skills.itemChanged.connect(self._on_skill_item_changed)
        self._build_skill_items("")
        self.e_skills.setFixedHeight(180)
        self.e_skills.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.e_skills.setToolTip(
            "可多选。技能 = 方法论 / 工作流，挂载后会拼进该角色的 system prompt 末尾。"
            "目录：~/Documents/小臭玩AI/skills/<slug>/SKILL.md，新建或修改后重开本对话框即生效。"
            "已下架段：保留 = 该技能回到 active 后会自动复活；取消勾选 = 主动移除。")

        form = QFormLayout()
        form.addRow("图标 + 角色名", row_name)
        form.addRow("① 使命", self.e_mission)
        form.addRow("② 约束", self.e_constraints)
        form.addRow("③ 工具白名单", self.e_tools)
        extra = [t for t in self._orig_tools if t not in set(self._tool_listed)]
        self._keep_note = QLabel(
            ("保存时会保留名单外的工具：" + "、".join(extra)) if extra else "")
        self._keep_note.setWordWrap(True)
        self._keep_note.setStyleSheet("color:%s;" % THEME["dim"])
        form.addRow("", self._keep_note)
        self._more = QCheckBox("更多设定（模型、输出、质量、自检）")
        _filled_more = any(str(r.get(k) or "").strip() for k in
                           ("model", "output_format", "quality", "self_check"))
        self._more.setChecked(_filled_more)
        self._more.toggled.connect(self._toggle_more)
        form.addRow("", self._more)
        form.addRow("④ 模型", self.e_model)
        form.addRow("⑤ 输出格式", self.e_output)
        form.addRow("⑥ 质量标准", self.e_quality)
        form.addRow("⑦ 自检", self.e_selfcheck)
        form.addRow("职责标签", self.e_tags)
        form.addRow("别名", self.e_aliases)
        # v4.252.0：搜索框 + 列表 包成一个 widget（原来只放列表，现在顶部加搜索）
        skill_box = QWidget()
        sv = QVBoxLayout(skill_box)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(4)
        sv.addWidget(self.e_skill_filter)
        sv.addWidget(self.e_skills)
        form.addRow("⑧ 挂载技能", skill_box)
        self._form = form
        if not _filled_more:
            self._toggle_more(False)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        # 滚动窗口包住表单：技能列表可能很长
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        host.setLayout(form)
        scroll.setWidget(host)
        self._err = QLabel("")
        self._err.setWordWrap(True)
        self._err.setStyleSheet("color:%s;" % THEME["danger"])
        lay.addWidget(scroll, 1)
        lay.addWidget(self._err)
        lay.addWidget(QLabel(
            "说明：勾选的工具写入白名单；列表里没有、卡上原有的工具会保留。"
            "勾选的技能会在执行时拼进 system prompt 末尾。"))
        lay.addWidget(btns)

    def _toggle_more(self, on):
        form = getattr(self, "_form", None)
        if form is None:
            return
        for i in (6, 7, 8, 9):
            form.setRowVisible(i, bool(on))

    def _on_ok(self):
        if not self.e_name.text().strip():
            self._err.setText("给这个成员起个名字，比如「研究员」。")
            return
        self._err.setText("")
        self.accept()

    def exec(self):
        """v4.180.0：打开前把弹窗钳进屏幕可用区 —— 保证底部按钮可见可点。"""
        try:
            from ui import clamp_dialog_to_screen
            w, h = getattr(self, "_want_size", (640, 820))
            clamp_dialog_to_screen(self, want_w=w, want_h=h)
        except Exception:
            pass
        return super().exec()

    # ---- v4.252.0：技能列表 搜索 + 分类分组 ----
    def _on_skill_filter(self, text):
        self._build_skill_items(text)

    def _on_skill_item_changed(self, it):
        """用户勾选/取消勾选 → 增量同步勾选真相（重建期间忽略程序化改动）。"""
        if self._rebuilding_skills:
            return
        payload = it.data(Qt.UserRole)
        if not (isinstance(payload, tuple) and len(payload) == 2):
            return
        kind, value = payload
        if kind == "installed" and isinstance(value, str):
            if it.isSelected():
                self._selected_slugs.add(value)
            else:
                self._selected_slugs.discard(value)
        elif kind == "archived":
            slug = value.get("slug", "") if isinstance(value, dict) else str(value or "")
            if it.isSelected():
                self._selected_archived.add(slug)
            else:
                self._selected_archived.discard(slug)

    def _build_skill_items(self, filter_text=""):
        """重建技能列表：按搜索词过滤 + 按 category 分组 + 恢复勾选状态。"""
        self._rebuilding_skills = True
        try:
            self.e_skills.clear()
            q = (filter_text or "").strip().lower()
            # 已安装技能：过滤 + 按分类分组
            _add_skill_section_header(self.e_skills, "✓ 当前可挂载")
            by_cat = {}
            for sk in self._all_skills:
                slug = sk.get("slug", "")
                name = sk.get("name") or slug
                emoji = sk.get("emoji", "")
                desc = (sk.get("description") or "").strip()
                cat = sk.get("category") or "未分类"
                if q:
                    hay = " ".join([slug, name, desc, cat]).lower()
                    if q not in hay:
                        continue
                by_cat.setdefault(cat, []).append((slug, name, emoji, desc))
            for cat in sorted(by_cat):
                _add_skill_section_header(self.e_skills, f"📂 {cat}")
                for slug, name, emoji, desc in by_cat[cat]:
                    label = f"{emoji} {name}".strip() if emoji else name
                    if desc:
                        label += "\n  " + desc[:50]
                    it = QListWidgetItem(label)
                    it.setData(Qt.UserRole, ("installed", slug))
                    tip = desc[:120] + ("…" if len(desc) > 120 else "")
                    if tip:
                        it.setToolTip(f"slug: {slug}\n{tip}")
                    else:
                        it.setToolTip(f"slug: {slug}")
                    it.setSizeHint(QSize(0, 42))
                    it.setSelected(slug in self._selected_slugs)
                    self.e_skills.addItem(it)
            # 已下架段（不参与搜索过滤，始终显示）
            if self._archived_norm:
                _add_skill_section_header(self.e_skills, "⚠ 已下架但本项目仍挂着")
                for entry in self._archived_norm:
                    slug = entry.get("slug", "")
                    # 显示名解析优先级：v4.121.5 存档快照 → 运行时扫（重装回来）→ slug
                    name = entry.get("name") or slug
                    emoji = entry.get("emoji") or ""
                    if name == slug or not emoji:
                        info = legion._load_skill_prompt(slug)
                        if info:
                            name = info.get("name") or name
                            emoji = emoji or (info.get("emoji") or "")
                    # 真正拿不到就用 ⚠ 前缀（极端情况：旧数据 + 未重装）
                    if name == slug and not emoji:
                        name = f"⚠ {slug}"
                    label = f"{emoji} {name}".strip()
                    it = QListWidgetItem(label)
                    # v4.121.5：payload 改为整个 dict，get_role 时整存回去名字不丢
                    it.setData(Qt.UserRole, ("archived", entry))
                    it.setForeground(QBrush(QColor(THEME["gray2"])))
                    it.setToolTip(
                        f"slug: {slug}\n"
                        f"状态：技能已下架（skills/{slug}/SKILL.md 不存在或读不动）\n"
                        f"默认勾选 = 保留在 archived_skills；取消勾选 = 主动移除")
                    self.e_skills.addItem(it)
                    # 默认勾选：用户原始意图是"留着"
                    it.setSelected(slug in self._selected_archived)
        finally:
            self._rebuilding_skills = False

    def get_role(self):
        orig = dict(getattr(self, "_orig_role", None) or {})
        role = dict(orig)
        role.update({
            "name": self.e_name.text().strip(),
            "emoji": self.e_emoji.text().strip(),
            "mission": self.e_mission.toPlainText().strip(),
            "constraints": self.e_constraints.toPlainText().strip(),
            "tools": legion.merge_saved_role_tools(
                [i.text() for i in self.e_tools.selectedItems()],
                getattr(self, "_orig_tools", []),
                getattr(self, "_tool_listed", [])),
            "model": self.e_model.text().strip(),
            "output_format": self.e_output.toPlainText().strip(),
            "quality": self.e_quality.toPlainText().strip(),
            "self_check": self.e_selfcheck.toPlainText().strip(),
            "category": self.c_category.currentText().strip(),
            "capability_tags": _split_role_list(self.e_tags.text()),
            "aliases": _split_role_list(self.e_aliases.text()),
        })
        if not str(role.get("id") or "").strip():
            role["id"] = str(uuid.uuid4())
        role.setdefault("focus", "")
        role.setdefault("completion_criteria", "")
        role.setdefault("card_ver", getattr(legion, "ROLE_CARD_VER", ""))
        # 挂载技能：v4.121.4 起按两段分拣
        # - ('installed', slug) 勾选 → 进 skills（运行时拼入 prompt）
        # - ('archived', entry)  勾选 → 保留在 archived_skills（运行时忽略）
        #   v4.121.5 起 entry 是 {slug, name, emoji} 字典，整存回去避免名字丢失
        # - ('archived', entry)  未勾 → 主动移除（不写回任何字段）
        new_skills, new_archived = [], []
        for it in self.e_skills.selectedItems():
            payload = it.data(Qt.UserRole)
            if not (isinstance(payload, tuple) and len(payload) == 2):
                continue
            kind, value = payload
            if kind == "installed":
                if isinstance(value, str) and value.strip():
                    new_skills.append(value)
            elif kind == "archived":
                # 兼容旧数据 / 极端情况：value 可能不是 dict
                if isinstance(value, dict):
                    slug = value.get("slug", "")
                    if isinstance(slug, str) and slug.strip():
                        new_archived.append(value)
                elif isinstance(value, str) and value.strip():
                    new_archived.append({"slug": value, "name": value, "emoji": ""})
        role["skills"] = new_skills
        role["archived_skills"] = new_archived
        return role


# ============ 成员挑选器 ============
class RolePicker(QDialog):
    """从角色库挑现成成员（复制一份进项目，改库不破项目），或新建空白。"""

    def __init__(self, library, parent=None):
        super().__init__(parent)
        self.setWindowTitle("添加团队成员")
        _fit_dlg(self, 460, 420)
        self._picked = None

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("从角色库选一个（会复制一份进本项目，之后改动互不影响）："))
        self.lst = QListWidget()
        # v4.123：角色库扩到 30 个，按分组显示（借用技能区的分组标题样式）
        _last_cat = None
        for r in legion._sorted_by_category(library):
            cat = r.get("category") or "通用"
            if cat != _last_cat:
                _add_skill_section_header(self.lst, "── %s ──" % cat)
                _last_cat = cat
            label = ("%s %s" % (r.get('emoji', ''), r.get('name', ''))).strip()
            it = QListWidgetItem("    " + label)
            it.setData(Qt.UserRole, r.get("id"))
            self.lst.addItem(it)
        self.lst.itemDoubleClicked.connect(lambda _i: self._pick())
        lay.addWidget(self.lst, 1)
        self._hint = QLabel("")
        self._hint.setStyleSheet("color:%s;" % THEME["danger"])
        lay.addWidget(self._hint)

        row = QHBoxLayout()
        b_pick = QPushButton("用选中的")
        b_new = QPushButton("+ 新建空白成员")
        b_cancel = QPushButton("取消")
        b_pick.clicked.connect(self._pick)
        b_new.clicked.connect(self._new)
        b_cancel.clicked.connect(self.reject)
        row.addWidget(b_pick)
        row.addWidget(b_new)
        row.addStretch(1)
        row.addWidget(b_cancel)
        lay.addLayout(row)

    def _pick(self):
        cur = self.lst.currentItem()
        # 分组标题行没有 UserRole，点它不算选择
        if not cur or not cur.data(Qt.UserRole):
            self._hint.setText("在分组下面的角色里选一个。")
            return
        self._picked = cur.data(Qt.UserRole)
        self.accept()

    def _new(self):
        self._picked = "__new__"
        self.accept()

    def picked_id(self):
        return self._picked


# ============ 自动组队（v4.123）：跟 PM 对话，让它帮你拉人 ============
class TeamBuildWorker(QThread):
    """后台跑一次「项目经理」节点，拿到 JSON 组队方案原文。

    不进工具链（tools 为空），只要一次纯文本回复，所以 max_turns=2 足够。
    """

    done = Signal(str)
    failed = Signal(str)

    def __init__(self, mw, need, lib, data=None, parent=None):
        super().__init__(parent)
        self.mw = mw
        self.need = need
        self.lib = lib
        self.data = data if isinstance(data, dict) else None

    def run(self):
        try:
            from agent_node import AgentNode
            # v4.124：提示词里带上历史班子（组织记忆）和技能清单，
            # PM 看得到库里有什么，才谈得上「差什么」。
            prompt = legion.build_team_prompt(self.need, self.lib, data=self.data)
            agent = AgentNode("team_build", prompt, tools=set(),
                              mw=self.mw, max_turns=2)
            st = agent.run({"task": self.need, "query": self.need})
            text = (st.get("team_build_output") or "").strip()
            if not text:
                self.failed.emit("项目经理没给出方案（返回为空），换个说法再试一次。")
                return
            self.done.emit(text)
        except Exception as e:
            log.error("自动组队失败: %s", e, exc_info=True)
            self.failed.emit("组队失败：%s" % e)


class TeamBuildDialog(QDialog):
    """提需求 → PM 出方案 → **你审理解、审名单、定缺角缺技能** → 批准才入职。

    v4.124：组队方案本身是一道闸。PM 只是「拟方案」，没有任何角色在他出方案的
    那一刻入职；只有用户点「批准组建」才真正写进项目。审批顺序刻意把
    **PM 对你需求的理解**放在最上面——理解错了，名单排得再漂亮也没意义。
    """

    def __init__(self, mw, project, library, data=None, parent=None):
        super().__init__(parent)
        self.mw = mw
        self.project = project
        self.library = library or []
        self.data = data if isinstance(data, dict) else {}
        self.plan = None
        self.worker = None
        self.advice = ""          # 打回意见，重来时会一起喂给 PM
        self.setWindowTitle("🧙 组队方案审批（第一道闸）")
        _fit_dlg(self, 760, 700)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("用一句话说清你要干什么（越具体，组队越准）："))
        self.ed = QTextEdit()
        self.ed.setPlaceholderText(
            "例：我要做一条抖音带货短视频，先选品看竞品，再写脚本，最后有人把关质量")
        self.ed.setFixedHeight(58)
        lay.addWidget(self.ed)

        row = QHBoxLayout()
        self.b_go = QPushButton(" 让 PM 出方案")
        self.b_go.setIcon(_nav_icon_qicon("角色", THEME["text"], 15))
        self.b_go.clicked.connect(self._build)
        self.b_adopt = QPushButton(" 采纳勾选的缺角草案")
        self.b_adopt.setIcon(_nav_icon_qicon("添加", THEME["text"], 15))
        self.b_adopt.setEnabled(False)
        self.b_adopt.clicked.connect(self._adopt_drafts)
        self.b_skill = QPushButton(" 去 GitHub 找缺的技能")
        self.b_skill.setIcon(_nav_icon_qicon("搜索", THEME["text"], 15))
        self.b_skill.setEnabled(False)
        self.b_skill.clicked.connect(self._find_skill)
        row.addWidget(self.b_go)
        row.addWidget(self.b_adopt)
        row.addWidget(self.b_skill)
        row.addStretch(1)
        lay.addLayout(row)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.lineup = QLabel("方案出来后，这里会用一句话写清阵容。")
        self.lineup.setWordWrap(True)
        self.lineup.setStyleSheet(
            "color:%s;font-size:%s;font-weight:600;" % (THEME["text"], THEME["font_input"]))
        self.gaps_lbl = QLabel("")
        self.gaps_lbl.setWordWrap(True)
        lay.addWidget(self.lineup)
        lay.addWidget(self.gaps_lbl)
        self.b_detail = QPushButton("方案详情")
        self.b_detail.setCheckable(True)
        self.out = QTextEdit()
        self.out.setReadOnly(True)
        self.out.setVisible(False)
        self.b_detail.toggled.connect(self.out.setVisible)
        lay.addWidget(self.b_detail)
        lay.addWidget(self.out, 1)

        # ---- 缺角区：角色库里没有的角色，PM 起草了定义草案等你点头 ----
        self.gap_box = QGroupBox("缺角（角色库里没有，PM 起草了定义草案）")
        gl = QVBoxLayout(self.gap_box)
        self.gap_list = QListWidget()
        self.gap_list.setMaximumHeight(110)
        gl.addWidget(self.gap_list)
        self.gap_box.setVisible(False)
        lay.addWidget(self.gap_box)

        # ---- 缺技能区：技能库里没有，PM 必须请示，用户点头才去 GitHub ----
        self.skill_box = QGroupBox("缺技能（PM 请示：技能库里没有，要不要去 GitHub 找）")
        sl = QVBoxLayout(self.skill_box)
        self.skill_list = QListWidget()
        self.skill_list.setMaximumHeight(100)
        sl.addWidget(self.skill_list)
        self.skill_box.setVisible(False)
        lay.addWidget(self.skill_box)

        # ---- 审批三按钮 ----
        brow = QHBoxLayout()
        self.b_approve = QPushButton("批准组建")
        self.b_approve.setEnabled(False)
        self.b_approve.setStyleSheet(
            "QPushButton{background:%s;color:%s;border:none;border-radius:8px;"
            "padding:6px 14px;font-weight:600;}"
            "QPushButton:disabled{background:%s;color:%s;}"
            % (THEME["accent"], THEME["white"], THEME["card"], THEME["faint"]))
        self.b_approve.clicked.connect(self._approve)
        self.advice_edit = QLineEdit()
        self.advice_edit.setPlaceholderText("打回意见，一句话")
        self.b_reject = QPushButton("打回")
        self.b_reject.setEnabled(False)
        self.b_reject.clicked.connect(self._reject_plan)
        b_close = QPushButton("终止")
        b_close.clicked.connect(self.reject)
        brow.addWidget(self.b_approve)
        brow.addWidget(self.advice_edit, 1)
        brow.addWidget(self.b_reject)
        brow.addStretch(1)
        brow.addWidget(b_close)
        lay.addLayout(brow)

    # ---- 内部 ----
    def _build(self):
        need = self.ed.toPlainText().strip()
        if len(need) < 6:
            self.status.setText("至少写 6 个字，说清要干什么。")
            return
        # 打回重来：把意见原样带进去，让 PM 照着改
        if self.advice.strip():
            need = need + "\n\n【上一版被打回，用户意见如下，必须照改】\n" + self.advice.strip()
        self.b_go.setEnabled(False)
        self.b_approve.setEnabled(False)
        self.b_reject.setEnabled(False)
        self.status.setText("⏳ 项目经理正在拟方案…")
        self.out.setPlainText("")
        self.plan = None
        self.worker = TeamBuildWorker(self.mw, need, self.library, self.data)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_fail)
        self.worker.start()

    def _on_done(self, text):
        self.b_go.setEnabled(True)
        plan = legion.parse_team_plan(text)
        if not plan:
            self.status.setText("⚠️ PM 没按 JSON 格式输出，下面是原文。可点「让 PM 出方案」再来一次。")
            self.out.setPlainText(text)
            self._clear_gates()
            return
        self.plan = plan
        self.out.setPlainText(self._fmt(plan))
        self._paint_lineup(plan)
        self._fill_gaps(plan)
        self.b_approve.setEnabled(True)
        self.b_reject.setEnabled(True)
        self.out.setVisible(False)
        self.b_detail.setChecked(False)
        self.status.setText("看清阵容和缺角后，点「批准组建」。批准前不会有人入职。")

    def _on_fail(self, msg):
        self.b_go.setEnabled(True)
        self.status.setText("❌ " + msg)

    def _clear_gates(self):
        self.b_approve.setEnabled(False)
        self.b_reject.setEnabled(False)
        self.b_adopt.setEnabled(False)
        self.b_skill.setEnabled(False)
        self.gap_box.setVisible(False)
        self.skill_box.setVisible(False)
        self.gap_list.clear()
        self.skill_list.clear()

    def _paint_lineup(self, plan):
        brief = team_lineup_brief(plan)
        self.lineup.setText(brief.get("headline") or "")
        self.gaps_lbl.setText(brief.get("gap_line") or "")
        hot = bool(brief.get("missing_roles") or brief.get("missing_skills"))
        color = THEME["danger"] if hot else THEME["ok"]
        self.gaps_lbl.setStyleSheet(
            "color:%s;font-size:13px;font-weight:600;" % color)

    def _fmt(self, plan):
        """方案排版：**理解置顶** —— 用户审批时第一眼看的就是这个。
        v4.246.0：逻辑提取到 legion.format_team_plan（组队弹窗与对话页共用）。
        """
        return legion.format_team_plan(plan, self.library)

    def _fill_gaps(self, plan):
        """把缺角/缺技能填进下面的勾选区——这两块都是**要你点头**的事。"""
        self.gap_list.clear()
        self.skill_list.clear()
        gaps = plan.get("missing_roles") or []
        for g in gaps:
            it = QListWidgetItem("%s —— %s" % (g.get("name", "?"),
                                                g.get("why") or "（未说明原因）"))
            it.setData(Qt.UserRole, g)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.gap_list.addItem(it)
        self.gap_box.setVisible(bool(gaps))
        self.b_adopt.setEnabled(bool(gaps))

        ms = plan.get("missing_skills") or []
        for s in ms:
            who = s.get("for_role") or "未指定角色"
            txt = "%s（给 %s 用）—— %s" % (s.get("name", "?"), who, s.get("why") or "")
            it = QListWidgetItem(txt)
            it.setData(Qt.UserRole, s)
            self.skill_list.addItem(it)
        self.skill_box.setVisible(bool(ms))
        self.b_skill.setEnabled(bool(ms))
        if ms and not self.skill_list.currentItem():
            self.skill_list.setCurrentRow(0)

    def _adopt_drafts(self):
        """用户勾选后，把 PM 起草的缺角定义正式收进角色库（滚雪球）。"""
        picked = []
        for i in range(self.gap_list.count()):
            it = self.gap_list.item(i)
            if it.checkState() == Qt.Checked:
                picked.append(it.data(Qt.UserRole))
        if not picked:
            self.status.setText("先勾选要采纳的缺角。")
            return
        n, msg = legion.adopt_missing_roles(self.data, picked)
        if n:
            self.library = self.data.get("role_library") or self.library
            _ui_save_legion(self.data)
        self.status.setText(msg or "")
        _notice("缺角已入库" if n else "没有新角色入库",
                kind="success" if n else "info", detail=(msg or "")[:180])
        if n:
            # 已入库的角色从缺角区移除，方案里对应的成员下次就能匹配上
            adopted = {str(p.get("name") or "") for p in picked}
            for i in range(self.gap_list.count() - 1, -1, -1):
                it = self.gap_list.item(i)
                d = it.data(Qt.UserRole) or {}
                if d.get("name") in adopted and it.checkState() == Qt.Checked:
                    self.gap_list.takeItem(i)
            self.gap_box.setVisible(self.gap_list.count() > 0)
            self.b_adopt.setEnabled(self.gap_list.count() > 0)

    def _find_skill(self):
        """PM 请示的缺技能 → 用户点头 → 才联网去 GitHub 找；装完顺手挂到角色上。"""
        cur = self.skill_list.currentItem()
        d = cur.data(Qt.UserRole) if cur else {}
        name = (d or {}).get("name") or ""
        who = (d or {}).get("for_role") or ""
        dlg = SkillInstallDialog(query=name, mw=self.mw, parent=self)
        dlg.exec()
        slug = getattr(dlg, "installed_slug", None)
        if not slug or not self.plan:
            return
        # 装完直接挂上，省得用户再跑一轮组队
        target = None
        for w in (self.plan.get("waves") or []):
            for m in (w.get("members") or []):
                if who and m.get("name") == who:
                    target = m
                    break
            if target:
                break
        if not target:
            return
        # 用户刚为这个缺技能装完，直接挂上，不再多问一次。
        _waves, _msg = legion.attach_skill_to_project(
            self.plan, slug, target.get("name"))
        self.out.setPlainText(self._fmt(self.plan))
        self._paint_lineup(self.plan)
        self.status.setText(_msg if _waves else ("未挂上：" + _msg))
        _notice("已把技能挂上" if _waves else "技能没挂上",
                kind="success" if _waves else "warn", detail=(_msg or "")[:180])

    def _reject_plan(self):
        """打回重来：意见就在旁边那一行，不再另开输入框。"""
        self.advice = self.advice_edit.text().strip()
        if not self.advice:
            self.status.setText("先写一句哪里不对，再打回。")
            self.advice_edit.setFocus()
            return
        self._clear_gates()
        self._build()

    def _approve(self):
        """✅ 批准 —— 这一下之前，没有任何角色入职。"""
        if not self.plan:
            return
        need = self.ed.toPlainText().strip()
        # 未勾选入库的缺角提示一下，但不拦（用户可以自己后面补）
        remain = self.gap_list.count()
        if remain:
            r = QMessageBox.question(
                self, "还有缺角没补",
                "方案里有 %d 个角色库还没有的角色（未采纳草案）。\n"
                "批准后会跳过这些角色，确定继续吗？" % remain,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        self.project, rep = legion.apply_team_plan(
            self.project, self.plan, self.library)
        # 班子留档：这次什么需求配了什么阵容，下次同类需求 PM 翻旧账
        try:
            rec, _ = legion.save_team_recipe(self.data, need, self.plan)
            if rec:
                self.project["recipe_id"] = rec.get("id")
        except Exception as e:
            log.warning("班子留档失败: %s", e)
        # 宪法第二章：组队是第一道闸，批准动作必须留审计痕（可抽查）
        try:
            names = []
            for w in (self.plan.get("waves") or []):
                names += [m.get("name", "") for m in (w.get("members") or [])]
            legion.record_auth(
                self.project.get("id", ""), self.project.get("name", ""),
                0, "team_plan",
                "PM:%s" % (self.plan.get("name") or ""),
                "approve", by="user",
                reason="批准组队方案：%s（%d 人）" % ("、".join(names)[:120], len(names)))
        except Exception as e:
            log.warning("组队审计写入失败: %s", e)
        _notice("班子已入职", kind="success", detail=(rep or "")[:180])
        self.accept()


# ============ GitHub 技能安装（v4.124）============
class GHWorker(QThread):
    """联网任务统一走后台线程，避免卡住界面。

    只在用户明确点头后才启动——PM 无权自己去 GitHub 装东西。
    """

    done = Signal(object, str)      # (payload, err)

    def __init__(self, mode, parent=None, **kw):
        super().__init__(parent)
        self.mode = mode
        self.kw = kw

    def run(self):
        payload, err = None, "未知任务"
        try:
            if self.mode == "search":
                payload, err = legion.github_search_skill_repos(
                    self.kw.get("query", ""), limit=10)
            elif self.mode == "find":
                # v4.294.0：按缺口名批量搜（只搜不装，装要用户点头）
                payload, err = legion.github_search_skill_gaps(
                    self.kw.get("queries") or [], limit=10), None
            elif self.mode == "list":
                payload, err = legion.github_list_skill_files(
                    self.kw.get("repo", ""), self.kw.get("branch"))
            elif self.mode == "preview":
                payload, err = legion.github_fetch_raw(
                    self.kw.get("repo", ""), self.kw.get("branch"),
                    self.kw.get("path", ""))
            elif self.mode == "install":
                ok, msg = legion.install_skill_from_github(
                    self.kw.get("repo", ""), self.kw.get("path", ""),
                    branch=self.kw.get("branch"), slug=self.kw.get("slug"))
                payload, err = {"ok": ok, "msg": msg,
                                "slug": self.kw.get("slug") or ""}, None
        except Exception as e:
            payload, err = None, "%s" % e
        self.done.emit(payload, err)


class _AuditWorker(QThread):
    """v4.124.1：让 PM 调 LLM 给候选出结构化安全审查报告（后台跑，不卡界面）。"""

    done = Signal(list, str)      # (evaluations, err)
    failed = Signal(str)

    def __init__(self, mw, prompt, n_candidates, parent=None):
        super().__init__(parent)
        self.mw = mw
        self.prompt = prompt
        self.n = int(n_candidates or 0)

    def run(self):
        try:
            from agent_node import AgentNode
            agent = AgentNode("skill_audit", self.prompt, tools=set(),
                              mw=self.mw, max_turns=2)
            st = agent.run({"task": "审查", "query": "审查候选技能仓库"})
            text = (st.get("skill_audit_output") or "").strip()
            if not text:
                self.failed.emit("PM 没返回审查结果。")
                return
            evs = legion.parse_candidate_evaluation(text, self.n)
            if not evs:
                self.failed.emit("PM 审查结果不是标准 JSON。")
                return
            self.done.emit(evs, "")
        except Exception as e:
            log.error("安全审查失败: %s", e, exc_info=True)
            self.failed.emit("审查失败：%s" % e)


class SkillInstallDialog(QDialog):
    """搜 GitHub → PM 安全审查（结构化报告）→ 你批 → 挑 SKILL.md → 装进本地。

    v4.124.1 关键升级：装之前必须有抓手——
    每候选都带 ⭐ stars / 📅 updated / 📜 License / archived 状态，
    点「🛡 让 PM 安全审查」会让 PM 给每个候选打 recommend + reasons + risks + danger，
    把一堆链接变成**结构化评估表**，你批完才让装。
    不推 / 缺 license / 已归档的会在装时二次确认。
    """

    def __init__(self, query="", mw=None, parent=None):
        super().__init__(parent)
        self.mw = mw
        self.setWindowTitle("🛡 从 GitHub 装技能（先审查后装）")
        _fit_dlg(self, 820, 760)
        self.worker = None
        self.audit_worker = None
        self.repo = None          # 当前选中的 owner/repo
        self.branch = None
        self.installed_slug = None
        self.candidates = []      # 当前列表展示的所有候选（结构化）
        self.evaluations = {}     # full_name -> {recommend, score, reasons, risks, danger}

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "搜到仓库后点进去，选中技能文件就会填好名字，再点安装。"
            "安全审查可选；有风险时安装前仍会再问你。"))

        row = QHBoxLayout()
        self.ed_q = QLineEdit(query or "")
        self.ed_q.setPlaceholderText("搜什么？例：seo audit / short video script")
        self.b_go = QPushButton(" 搜 GitHub")
        self.b_go.setIcon(_nav_icon_qicon("搜索", THEME["text"], 15))
        self.b_go.clicked.connect(self._search)
        self.b_audit = QPushButton(" 让 PM 安全审查")
        self.b_audit.setIcon(_nav_icon_qicon("通过", THEME["text"], 15))
        self.b_audit.setEnabled(False)
        self.b_audit.setToolTip("搜到候选后启用；让 PM 给每个候选打安全等级和推荐度")
        self.b_audit.clicked.connect(self._audit)
        row.addWidget(self.ed_q, 1)
        row.addWidget(self.b_go)
        row.addWidget(self.b_audit)
        lay.addLayout(row)

        self.status = QLabel("")
        lay.addWidget(self.status)

        lay.addWidget(QLabel("候选仓库（点一个就列出里面的技能文件）："))
        self.lst_repo = QListWidget()
        self.lst_repo.setMaximumHeight(180)
        self.lst_repo.itemSelectionChanged.connect(self._on_repo)
        lay.addWidget(self.lst_repo)

        lay.addWidget(QLabel("安全审查（可选）："))
        self.report = QTextEdit()
        self.report.setReadOnly(True)
        self.report.setMaximumHeight(120)
        self.report.setPlaceholderText("（未审查）")
        lay.addWidget(self.report)

        lay.addWidget(QLabel("技能文件（选中后名字会自动填上）："))
        self.lst_file = QListWidget()
        self.lst_file.setMaximumHeight(120)
        self.lst_file.itemSelectionChanged.connect(self._on_file)
        lay.addWidget(self.lst_file)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("安装为 slug："))
        self.ed_slug = QLineEdit("")
        self.ed_slug.setPlaceholderText("技能目录名，只能字母数字和 -")
        row2.addWidget(self.ed_slug, 1)
        self.b_inst = QPushButton(" 安装到技能库")
        self.b_inst.setIcon(_nav_icon_qicon("下载", THEME["text"], 15))
        self.b_inst.setEnabled(False)
        self.b_inst.clicked.connect(self._install)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.reject)
        row2.addWidget(self.b_inst)
        row2.addWidget(b_close)
        lay.addLayout(row2)

        lay.addWidget(QLabel("内容预览："))
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(120)
        lay.addWidget(self.preview)

    # ---- 内部 ----
    def _busy(self, on, text=""):
        self.b_go.setEnabled(not on)
        self.b_inst.setEnabled(not on and bool(self.lst_file.currentItem()))
        self.status.setText(text)

    def _search(self):
        q = self.ed_q.text().strip()
        if not q:
            self.status.setText("先写个搜索词。")
            return
        self._busy(True, "⏳ 正在搜 GitHub…")
        self.lst_repo.clear()
        self.lst_file.clear()
        self.preview.clear()
        self.report.clear()
        self.evaluations = {}
        self.candidates = []
        self._run("search", query=q)

    def _audit(self):
        """让 PM 调 LLM 给每个候选出结构化评估（安全等级/推荐度/风险点）。"""
        if not self.candidates:
            self.status.setText("先搜出候选，再点安全审查。")
            return
        if not self.mw:
            self.status.setText("缺少主程序，没法让项目经理审查。从军团面板打开再试。")
            return
        from agent_node import AgentNode
        prompt = legion.evaluate_skill_candidates_prompt(self.ed_q.text().strip(),
                                                        self.candidates)
        self.b_audit.setEnabled(False)
        self.status.setText("⏳ PM 正在安全审查 %d 个候选…" % len(self.candidates))
        self.audit_worker = _AuditWorker(self.mw, prompt, len(self.candidates), self)
        self.audit_worker.done.connect(self._on_audit)
        self.audit_worker.failed.connect(self._on_audit_fail)
        self.audit_worker.start()

    def _on_file(self):
        it = self.lst_file.currentItem()
        if not it:
            return
        d = it.data(Qt.UserRole) or {}
        self.ed_slug.setText(d.get("slug") or "")
        self.b_inst.setEnabled(True)
        self._busy(True, "⏳ 正在拉内容预览…")
        self._run("preview", repo=self.repo, branch=self.branch, path=d.get("path"))

    def _run(self, mode, **kw):
        self.worker = GHWorker(mode, self, **kw)
        # 审计修复 E7：发射时把 mode 绑进闭包。原 _on_result 读 self.worker.mode
        # 取到的是"最新"worker——快速切换文件/仓库时旧请求回调拿错 mode，
        # dict payload 被当 list 渲染，列表/预览串写。
        self.worker.done.connect(lambda p, e, _m=mode: self._on_result(_m, p, e))
        self.worker.start()

    def _on_result(self, mode, payload, err):
        if err:
            self._busy(False, "❌ " + err)
            return
        if mode == "search":
            repos = payload or []
            if not repos:
                self._busy(False, "没搜到，换个词试试（GitHub 未认证接口每小时限 60 次）。")
                return
            self.candidates = repos
            for r in repos:
                self._add_repo_item(r)
            self._busy(False, "✅ 找到 %d 个仓库。**建议先点「🛡 让 PM 安全审查」再挑。**"
                       % len(repos))
            self.b_audit.setEnabled(True)
        elif mode == "list":
            files = payload or []
            if not files:
                self._busy(False, "这个仓库里没找到 SKILL.md。")
                return
            for f in files:
                it = QListWidgetItem("%s  （%s）" % (f.get("path"), f.get("slug")))
                it.setData(Qt.UserRole, f)
                self.lst_file.addItem(it)
            self._busy(False, "✅ %d 个 SKILL.md，选一个安装。" % len(files))
        elif mode == "preview":
            self.preview.setPlainText((payload or "")[:600])
            self._busy(False, "✅ 看一眼内容对不对，再决定装不装。")
        elif mode == "install":
            ok = (payload or {}).get("ok")
            msg = (payload or {}).get("msg") or ""
            self._busy(False, msg)
            if ok:
                self.installed_slug = (
                    (payload or {}).get("slug") or self.ed_slug.text().strip())
                kind = "warn" if "⚠️" in msg else "success"
                _notice("技能已装好", kind=kind, detail=(msg or "")[:180])
                self.status.setText(msg or "技能已装好")

    # ---- 结构化候选 + 审查报告 ----
    _TAG = {
        "强推": ("✅ 强推", THEME["on_green2"]),
        "推":   ("✅ 推荐", THEME["on_green2"]),
        "慎":   ("⚠️ 慎装", THEME["warn_gold2"]),
        "不推": ("❌ 不推", THEME["tag_red"]),
    }

    def _add_repo_item(self, r):
        """结构化展示一个候选：⭐/📅/📜/archived + 评估标签。"""
        lic = legion._safe_license_text(r)
        badge = ""
        ev = self.evaluations.get(r.get("full_name"))
        if ev:
            tag, color = self._TAG.get(ev["recommend"], ("", ""))
            badge = "  %s(%d)" % (tag, ev.get("score") or 0)
        archived = "  🗄 已归档" if r.get("archived") else ""
        danger = ""
        if ev and ev.get("danger"):
            danger = "  🚩 %s" % ev["danger"]
        # 跨平台中文：全角符号便于辨识
        txt = "⭐%s  %s  📅%s  📜%s%s%s%s\n    %s" % (
            r.get("stars", 0), r.get("full_name", ""),
            r.get("updated", ""), lic, archived, danger, badge,
            r.get("description", "（无描述）"))
        it = QListWidgetItem(txt)
        it.setData(Qt.UserRole, r)
        if ev:
            # 用背景色标安全等级（一眼看得到）
            color = self._TAG.get(ev["recommend"], ("", None))[1]
            if color:
                from PySide6.QtGui import QBrush
                it.setBackground(QBrush(QColor(color if ev["recommend"] != "不推" else THEME["danger_bg2"])))
                it.setForeground(QBrush(QColor(THEME["white"] if ev["recommend"] in ("强推", "推") else THEME["text_dark"])))
        self.lst_repo.addItem(it)

    def _on_audit(self, evals, err):
        self.b_audit.setEnabled(True)
        if err:
            self.status.setText("❌ 审查失败：%s" % err)
            return
        for e in evals:
            idx = e.get("idx")
            if 0 <= (idx or -1) < len(self.candidates):
                self.evaluations[self.candidates[idx]["full_name"]] = e
        # 重新渲染列表（带评估色标）
        cur_full = self.lst_repo.currentItem().data(Qt.UserRole).get("full_name") \
            if self.lst_repo.currentItem() else None
        self.lst_repo.blockSignals(True)
        self.lst_repo.clear()
        for r in self.candidates:
            self._add_repo_item(r)
        # 恢复选中
        for i in range(self.lst_repo.count()):
            d = self.lst_repo.item(i).data(Qt.UserRole) or {}
            if d.get("full_name") == cur_full:
                self.lst_repo.setCurrentRow(i)
                break
        self.lst_repo.blockSignals(False)
        # 报告摘要
        recs = [e for e in evals if e["recommend"] in ("强推", "推")]
        bads = [e for e in evals if e["recommend"] == "不推" or e.get("danger")]
        msg = "✅ PM 审查完成：%d 推荐 / %d 慎或不推。" % (len(recs), len(bads))
        self.status.setText(msg)
        self._show_report_for_current()

    def _on_audit_fail(self, msg):
        self.b_audit.setEnabled(True)
        self.status.setText("❌ 审查失败：%s" % msg)

    def _show_report_for_current(self):
        it = self.lst_repo.currentItem()
        if not it:
            self.report.setPlainText("")
            return
        d = it.data(Qt.UserRole) or {}
        ev = self.evaluations.get(d.get("full_name"))
        if not ev:
            self.report.setPlainText(
                "（未审查）\n\n如果想看结构化评估，点「🛡 让 PM 安全审查」。\n"
                "**注意**：不审查直接装=你自担风险。")
            return
        rec_tag = self._TAG.get(ev["recommend"], ("", ""))[0]
        lines = ["【%s  %s  ⭐ %d/10】" % (rec_tag, d.get("full_name", ""), ev.get("score") or 0)]
        if ev.get("danger"):
            lines.append("🚩 红旗：%s" % ev["danger"])
        if ev.get("reasons"):
            lines.append("\n✅ 推荐理由：")
            for x in ev["reasons"]:
                lines.append("  · " + x)
        if ev.get("risks"):
            lines.append("\n⚠️ 风险点：")
            for x in ev["risks"]:
                lines.append("  · " + x)
        lic = d.get("license") or "—"
        lines.append("\n📋 仓库信息：%s  📜 %s  📅 %s  archived=%s  open_issues=%d" % (
            d.get("url", ""), lic, d.get("updated", ""),
            d.get("archived"), d.get("open_issues") or 0))
        self.report.setPlainText("\n".join(lines))

    def _on_repo(self):
        it = self.lst_repo.currentItem()
        if not it:
            return
        d = it.data(Qt.UserRole) or {}
        self.repo = d.get("full_name")
        self.branch = d.get("branch")
        self.lst_file.clear()
        self.preview.clear()
        self._show_report_for_current()   # 切仓库时同步刷新审查报告
        self._busy(True, "⏳ 正在列 %s 里的 SKILL.md…" % self.repo)
        self._run("list", repo=self.repo, branch=self.branch)

    def _install(self):
        it = self.lst_file.currentItem()
        if not it:
            return
        d = it.data(Qt.UserRole) or {}
        slug = self.ed_slug.text().strip()
        if not slug:
            self.status.setText("填一下安装后的名字（只能字母、数字和 -）。")
            return
        # v4.124.1：审查结果=不推 或 有 danger 时必须二次确认
        repo_d = None
        for r in self.candidates:
            if r.get("full_name") == self.repo:
                repo_d = r
                break
        ev = self.evaluations.get(self.repo) if self.repo else None
        risk_msg = []
        if repo_d and (repo_d.get("license") in ("", "—") or not repo_d.get("license")):
            risk_msg.append("· ⚠️ 这个仓库**没有明确 License**，装下来不受版权保护")
        if repo_d and repo_d.get("archived"):
            risk_msg.append("· 🗄 仓库已被作者**归档**，不会再维护")
        if ev and ev.get("recommend") == "不推":
            risk_msg.append("· ❌ PM 评「不推」：" + (ev.get("reasons") or ["（无）"])[0])
        if ev and ev.get("danger") and ev["recommend"] != "不推":
            risk_msg.append("· 🚩 红旗：" + ev["danger"])
        if risk_msg:
            r = QMessageBox.warning(
                self, "⚠️ 风险确认",
                "审查提示以下风险，**确定要装吗？**\n\n" + "\n".join(risk_msg),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                self._busy(False, "已取消安装。")
                return
        self._busy(True, "⏳ 正在安装…")
        self._run("install", repo=self.repo, branch=self.branch,
                  path=d.get("path"), slug=slug)


# ============ 技能缺口候选面板（v4.135 · 闭环）============
class SkillGapCandidateDialog(QDialog):
    """v4.135：技能缺口候选面板（闭合「差技能→去 GitHub 找→批→装→挂」断环）。

    跑批检测到的技能缺口（名字+给谁用+干什么用）自动去 GitHub 找候选仓库，
    列出 ⭐/📅/📜/archived 等结构化信息；点「安装」才装——
    装前过内容级静态安全审计（install_skill_from_github 内部），装完自动挂给对应角色。
    搜索只是「给报告」（大哥设计的机制一步），真正落盘要你点头（宪法第二章）。
    """

    def __init__(self, parent, gaps, mw=None, project=None, data=None):
        super().__init__(parent)
        self.mw = mw
        self.project = project
        self.data = data
        self.gaps = [g for g in (gaps or []) if isinstance(g, dict) and g.get("name")]
        self.setWindowTitle("🛡 技能缺口候选（自动找好，你批了才装）")
        _fit_dlg(self, 760, 580)
        self.gap_lists = {}
        self.gap_status = {}
        self.gap_meta = {}
        self.resolved = set()
        self.worker = None

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "本次跑批检测到 %d 个技能库里没有的需求。已自动去 GitHub 找候选"
            "（仅搜索，不安装）。点「安装」才装：装前过内容级安全审计，"
            "装完自动挂给对应角色。" % len(self.gaps)))

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

        self.status = QLabel("")
        lay.addWidget(self.status)

        row = QHBoxLayout()
        self.b_rescan = QPushButton(" 重新搜索")
        self.b_rescan.setIcon(_nav_icon_qicon("搜索", THEME["text"], 15))
        self.b_rescan.clicked.connect(self._search_all)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        row.addWidget(self.b_rescan)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)

        self._build_gap_sections()
        # 弹窗画好后再自动搜（避免卡绘制），这就是「去 GitHub 找」自动触发
        QTimer.singleShot(200, self._search_all)

    # ---- 缺口分段 ----
    def _build_gap_sections(self):
        seen = set()
        for g in self.gaps:
            nm = g.get("name")
            if nm in seen:
                continue
            seen.add(nm)
            self.gap_meta[nm] = g
            who = g.get("for_role") or "未指定角色"
            why = g.get("why") or ""
            gb = QGroupBox("🔧 缺口：%s（给 %s 用）" % (nm, who))
            gl = QVBoxLayout(gb)
            if why:
                gl.addWidget(QLabel("用途：%s" % why))
            lw = QListWidget()
            lw.setMaximumHeight(170)
            gl.addWidget(lw)
            st = QLabel("⏳ 正在去 GitHub 找候选…")
            gl.addWidget(st)
            self.body_lay.addWidget(gb)
            self.gap_lists[nm] = lw
            self.gap_status[nm] = st

    def _gap_for(self, nm):
        return (self.gap_meta.get(nm) or {}).get("for_role") or ""

    # ---- 搜索 ----
    def _search_all(self):
        for nm in list(self.gap_lists.keys()):
            self._search_one(nm)

    def _search_one(self, nm):
        st = self.gap_status.get(nm)
        lw = self.gap_lists.get(nm)
        if st is not None:
            st.setText("⏳ 正在搜 GitHub：%s …" % nm)
        if lw is not None:
            lw.clear()
        w = GHWorker("search", self, query=nm, gap_name=nm)
        w.done.connect(lambda pl, err, _w=w: self._on_search_done(pl, err, _w))
        w.start()

    def _on_search_done(self, payload, err, w):
        nm = (w.kw.get("gap_name") if w else None) or None
        lw = self.gap_lists.get(nm) if nm else None
        st = self.gap_status.get(nm) if nm else None
        if lw is None or st is None:
            return
        repos = payload or []
        if err:
            st.setText("❌ " + err)
            return
        if not repos:
            st.setText("ℹ️ GitHub 未搜到相关仓库（可去主窗口「🔧 装技能」换词手动搜）")
            return
        for r in repos:
            self._add_candidate_item(lw, r, nm)
        st.setText("✅ 找到 %d 个候选仓库，点「安装」才装。" % len(repos))

    def _add_candidate_item(self, lw, repo, nm):
        lic = legion._safe_license_text(repo)
        txt = "⭐%s  %s  📅%s  📜%s%s\n    %s" % (
            repo.get("stars", 0), repo.get("full_name", ""),
            repo.get("updated", ""), lic,
            "  🗄 已归档" if repo.get("archived") else "",
            repo.get("description", "（无描述）"))
        item = QListWidgetItem()
        item.setData(Qt.UserRole, repo)
        lw.addItem(item)
        row = QWidget()
        hl = QHBoxLayout(row)
        hl.setContentsMargins(2, 2, 2, 2)
        hl.addWidget(QLabel(txt), 1)
        btn = QPushButton(" 安装")
        btn.setIcon(_nav_icon_qicon("下载", THEME["text"], 15))
        btn.clicked.connect(
            lambda _=False, r=repo, g={"name": nm, "for_role": self._gap_for(nm),
                                       "why": (self.gap_meta.get(nm) or {}).get("why", "")}:
            self._install_candidate(r, g))
        hl.addWidget(btn)
        lw.setItemWidget(item, row)

    # ---- 安装闭环 ----
    def _install_candidate(self, repo, gap):
        full = repo.get("full_name")
        if not full:
            return
        lic = repo.get("license") or "—"
        risk = []
        if not lic or lic == "—":
            risk.append("· ⚠️ 仓库没有明确 License，装下来不受版权保护")
        if repo.get("archived"):
            risk.append("· 🗄 仓库已被归档，不会再维护")
        if risk:
            r = QMessageBox.warning(
                self, "⚠️ 风险确认",
                "以下风险，确定要装吗？\n\n" + "\n".join(risk),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        self.status.setText("⏳ 正在列 %s 里的 SKILL.md…" % full)
        w = GHWorker("list", self, repo=full, branch=repo.get("branch"))
        w.done.connect(
            lambda pl, err, _w=w, _repo=repo, _gap=gap:
            self._on_list_done(pl, err, _w, _repo, _gap))
        w.start()

    def _on_list_done(self, payload, err, w, repo, gap):
        files = payload or []
        if err:
            self.status.setText("❌ 列文件失败：" + err)
            return
        if not files:
            self.status.setText("❌ 这个仓库里没找到 SKILL.md。")
            return
        if len(files) == 1:
            self._do_install(repo, files[0], gap)
            return
        labels = ["%s（%s）" % (f.get("path"), f.get("slug")) for f in files]
        pick, ok = QInputDialog.getItem(
            self, "选 SKILL.md",
            "仓库 %s 里有 %d 个 SKILL.md，装哪个？" % (repo.get("full_name"), len(files)),
            labels, 0, False)
        if not ok or not pick:
            self.status.setText("已取消安装。")
            return
        try:
            idx = labels.index(pick)
        except Exception:
            return
        self._do_install(repo, files[idx], gap)

    def _do_install(self, repo, f, gap):
        slug = f.get("slug") or ""
        if not slug:
            self.status.setText("❌ 推不出 slug，没法装。")
            return
        self.status.setText("⏳ 正在安装 %s …" % slug)
        w = GHWorker("install", self, repo=repo.get("full_name"),
                     path=f.get("path"), branch=repo.get("branch"), slug=slug)
        w.done.connect(
            lambda pl, err, _w=w, _gap=gap, _slug=slug, _repo=repo:
            self._on_install_done(pl, err, _gap, _slug, _repo))
        w.start()

    def _on_install_done(self, payload, err, gap, slug, repo):
        if err:
            self.status.setText("❌ 安装失败：" + err)
            return
        ok = (payload or {}).get("ok")
        msg = (payload or {}).get("msg") or ""
        if not ok:
            self.status.setText("❌ " + msg)
            return
        who = gap.get("for_role")
        attach_msg = ""
        if who and self.project:
            try:
                _waves, _m = legion.attach_skill_to_project(self.project, slug, who)
                attach_msg = "｜" + _m
                if _waves:
                    try:
                        _ui_save_legion(self.data)
                        parent = self.parent()
                        if parent is not None and hasattr(parent, "_rebuild_waves"):
                            parent._rebuild_waves()
                    except Exception:
                        pass
            except Exception as e:
                attach_msg = "｜⚠️ 挂接失败：%s" % e
        elif who and not self.project:
            attach_msg = "｜（未选项目，未自动挂；可去「🔧 装技能」手动挂）"
        self.resolved.add(gap.get("name"))
        st = self.gap_status.get(gap.get("name"))
        if st is not None:
            st.setText("✅ 已安装 %s 并挂给 %s。下一波/重跑立即生效。"
                       % (slug, who or "—"))
        self.status.setText("✅ %s%s" % (msg, attach_msg))


# ============ 项目信息编辑器 ============
class ProjectEditor(QDialog):
    def __init__(self, project=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("项目信息")
        _fit_dlg(self, 520, 340)
        p = project or legion.new_project()

        self.e_emoji = QLineEdit(p.get("emoji", ""))
        self.e_emoji.setFixedWidth(64)
        self.e_emoji.setPlaceholderText("📝")
        self.e_name = QLineEdit(p.get("name", ""))
        row = QHBoxLayout()
        row.addWidget(self.e_emoji)
        row.addWidget(self.e_name, 1)

        self.e_desc = QTextEdit(p.get("description", ""))
        self.e_desc.setFixedHeight(80)
        self.e_desc.setPlaceholderText("这个项目用来干什么（给自己看的备注）")

        self.e_cat = QComboBox()
        self.e_cat.addItems(legion.CATEGORIES)
        if p.get("category") in legion.CATEGORIES:
            self.e_cat.setCurrentText(p.get("category"))

        # v4.148.2：配方化 —— 任务模板 + 填空变量（inputs）。留空 = 普通项目。
        self.e_tpl = QLineEdit(p.get("task_template", ""))
        self.e_tpl.setPlaceholderText(
            "可选。如：对 {region} 的 {category} 做选品全链路 —— {key} 会被填空替换")
        self.e_tpl.setToolTip(
            "任务模板：团队库点「▶ 启动此团队」时按下面的填空变量渲染成任务。\n"
            "留空 = 普通项目（启动时手动输任务）。")
        self.e_inputs = QPlainTextEdit()
        self.e_inputs.setPlainText(
            json.dumps(p.get("inputs") or [], ensure_ascii=False, indent=2))
        self.e_inputs.setFixedHeight(110)
        self.e_inputs.setPlaceholderText(
            '填空变量（JSON 数组）：[{"key":"region","label":"目标站点",\n'
            '  "default":"马来西亚(MY)","placeholder":"可选提示"}]')

        form = QFormLayout()
        form.addRow("图标 + 项目名称", row)
        form.addRow("说明", self.e_desc)
        form.addRow("分类", self.e_cat)
        form.addRow("任务模板（配方）", self.e_tpl)
        form.addRow("填空变量（配方）", self.e_inputs)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)

        self._err = QLabel("")
        self._err.setWordWrap(True)
        self._err.setStyleSheet("color:%s;" % THEME["danger"])
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self._err)
        lay.addWidget(btns)

    def _on_ok(self):
        if not self.e_name.text().strip():
            self._err.setText("给项目起个名字，比如「公众号养生文」。")
            return
        # v4.148.2：inputs 必须是合法 JSON 数组（留空 = 无填空变量）
        if self.e_inputs.toPlainText().strip():
            try:
                val = json.loads(self.e_inputs.toPlainText())
                if not isinstance(val, list):
                    raise ValueError("必须是 JSON 数组")
                for item in val:
                    if not isinstance(item, dict) or not item.get("key"):
                        raise ValueError("每项都要有 key 字段")
            except Exception as e:
                self._err.setText("填空变量要是 JSON 数组，每项含 key：%s" % e)
                return
        self._err.setText("")
        self.accept()

    def get_data(self):
        inputs = []
        if self.e_inputs.toPlainText().strip():
            try:
                inputs = json.loads(self.e_inputs.toPlainText())
            except Exception:
                inputs = []   # _on_ok 已拦截，这里只兜底
        return {
            "name": self.e_name.text().strip(),
            "emoji": self.e_emoji.text().strip(),
            "description": self.e_desc.toPlainText().strip(),
            "category": self.e_cat.currentText(),
            # v4.148.2：配方字段
            "task_template": self.e_tpl.text().strip(),
            "inputs": inputs,
        }


# ============ 配方启动 · 填空对话框（v4.148.2，对标 CrewAI inputs 模板变量）============
class RecipeLaunchDialog(QDialog):
    """按配方的 inputs 弹表单填空，渲染 task_template 成最终任务。"""

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"启动配方 · {project.get('name', '')}")
        _fit_dlg(self, 460, 200)
        self._project = project
        form = QFormLayout()
        self._edits = {}
        for spec in (project.get("inputs") or []):
            key = spec.get("key") or ""
            if not key:
                continue
            ed = QLineEdit(str(spec.get("default") or ""))
            ed.setPlaceholderText(str(spec.get("placeholder") or ""))
            self._edits[key] = ed
            form.addRow(spec.get("label") or key, ed)
        if not self._edits:
            self.reject()   # 没有可填项（理论不达，保险）
            return
        hint = QLabel("填完点「启动」—— 任务会按模板自动拼好交给项目经理。")
        hint.setStyleSheet("color:#888;font-size:12px;")
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("🚀 启动")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)

        self._err = QLabel("")
        self._err.setWordWrap(True)
        self._err.setStyleSheet("color:%s;" % THEME["danger"])
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(hint)
        lay.addWidget(self._err)
        lay.addWidget(btns)

    def _on_ok(self):
        # 必填校验：有 placeholder 提示且无默认值的，留空不给过（缺失交给 PM 澄清也行，
        # 但既然弹了表单，填全体验更顺）
        for key, ed in self._edits.items():
            if not ed.text().strip():
                self._err.setText("「%s」还没填。留空的话请回团队库直接启动。" % key)
                return
        self.accept()

    def values(self):
        return {k: ed.text().strip() for k, ed in self._edits.items()}


# ============ 军团主窗口 ============
class LegionWindow(QWidget):
    """多项目军团管理 + 编排 + 执行。"""

    def __init__(self, mw=None, parent=None, embedded=False):
        super().__init__(parent)
        self.mw = mw
        # v4.135.0：embedded=True → 作为主窗口内嵌面板（不设 Qt.Window、不自定尺寸/居中，
        # 布局交给主窗口）；False → 保持独立窗口（旧行为，兼容 _open_legion 兜底与冒烟测试）。
        self.embedded = bool(embedded)
        self.data = legion.load_legion()
        _ui_reset_legion_base(self.data)  # 审计修复 A6 残余：base 与初始视图对齐
        self.cur_project_id = None
        self.worker = None
        # v4.137：正在执行的 worker 所属项目 id。用来识别「僵尸任务」——
        # 项目被删掉了但 worker 还在跑，此时光靠 isRunning() 判断会把
        # 整个军团的启动入口永久锁死，必须先能把执行对象认出来。
        self._worker_pid = ""
        # v4.124.1 修复：改「调度与授权」控件时，valueChanged 是在信号的派发栈上
        # 触发 _rebuild_waves()，而重建会销毁 sender（gate_box 整棵树），
        # 导致 "Internal C++ object already deleted" 段错误。
        # 改为用 QTimer.singleShot(0) 把重建推到事件循环下一轮，
        # 让 valueChanged 完整返回、Qt 不再访问 sender，再重建。
        self._gate_rebuild_pending = False
        self.setWindowTitle("Agent 军团 · 自定义团队")
        if not self.embedded:
            # 必须是独立窗口：否则会当成父窗口里的子控件，落在左上角盖住编排页，
            # 且没有自己的标题栏/关闭按钮。Qt.Window 让它带标题栏 + 关闭 X。
            # （内嵌模式反过来——绝不能设 Qt.Window，否则在页面里又弹独立窗。）
            self.setWindowFlags(self.windowFlags() | Qt.Window)
            _fit_dlg(self, 1040, 720)
        self._build_ui()
        self._refresh_projects()
        if not self.embedded:
            self._center_on_parent()

    def _center_on_parent(self):
        """首次打开时把窗口居中（相对父窗口，无父则居中屏幕）。只执行一次。"""
        try:
            parent = self.parentWidget() if self.parent() else None
            if parent is not None:
                geo = parent.frameGeometry()
                x = geo.x() + (geo.width() - self.width()) // 2
                y = geo.y() + (geo.height() - self.height()) // 2
            else:
                scr = self.screen()
                if scr is None:
                    return
                avail = scr.availableGeometry()
                x = avail.x() + (avail.width() - self.width()) // 2
                y = avail.y() + (avail.height() - self.height()) // 2
            self.move(max(0, x), max(0, y))
        except Exception:
            pass

    # ---- UI 骨架 ----
    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(0)
        panes = QSplitter(Qt.Horizontal)
        panes.setChildrenCollapsible(False)
        panes.setHandleWidth(12)
        panes.setStyleSheet(
            f"QSplitter::handle{{background:transparent;}}"
            f"QSplitter::handle:hover{{background:{THEME['border_highlight']};}}")
        root.addWidget(panes)

        # 左栏：项目列表
        left = QWidget()
        left.setObjectName("legionProjectPane")
        left.setStyleSheet(
            f"QWidget#legionProjectPane{{background:{THEME['card']};"
            f"border:1px solid {THEME['border']};border-radius:12px;}}")
        left.setMinimumWidth(180)
        left.setMaximumWidth(320)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(12, 12, 12, 12)
        lv.setSpacing(8)
        project_title = QLabel("项目列表 · 可并存")
        project_title.setStyleSheet(f"font-size:{THEME['font_input']};font-weight:600;")
        lv.addWidget(project_title)
        self.proj_list = QListWidget()
        self.proj_list.currentItemChanged.connect(self._on_select_project)
        lv.addWidget(self.proj_list, 1)
        # v4.247.0：左栏按钮全部对话化（组队/装技能/项目管理都在对话里说），只留项目列表
        hint = QLabel("组队与项目管理可直接在右侧聊天中描述。")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{THEME['faint']};font-size:12px;padding:4px 2px;")
        lv.addWidget(hint)
        panes.addWidget(left)

        # 右栏：波次编排 + 运行
        right = QWidget()
        rv = QVBoxLayout(right)
        self.head = QLabel("尚未选择项目")
        self.head.setStyleSheet("font-size:15px;font-weight:600;")
        self.sub = QLabel("")
        self.sub.setStyleSheet("color:#777;")
        rv.addWidget(self.head)
        rv.addWidget(self.sub)

        wave_head = QHBoxLayout()
        wave_title = QLabel("流程波次")
        wave_title.setStyleSheet(f"font-size:{THEME['font_input']};font-weight:600;")
        wave_head.addWidget(wave_title)
        wave_head.addStretch(1)
        b_wave = QPushButton("＋ 添加波次")
        b_wave.clicked.connect(self._add_wave)
        wave_head.addWidget(b_wave)
        rv.addLayout(wave_head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.waves_host = QWidget()
        self.waves_lay = QVBoxLayout(self.waves_host)
        self.waves_lay.setContentsMargins(8, 8, 8, 8)
        self.waves_lay.setSpacing(10)
        self.scroll.setWidget(self.waves_host)
        rv.addWidget(self.scroll, 1)

        # 成员行的技能摘要：slug → "emoji name"，按需缓存（一次扫描复用多次）
        self._skill_cache = {}

        run_box = QGroupBox("启动军团")
        rb = QVBoxLayout(run_box)
        rrow = QHBoxLayout()
        self.task_edit = QLineEdit()
        self.task_edit.setPlaceholderText("给军团下个任务，例如：调研 2026 年储能行业并给出入局建议")
        self.run_btn = QPushButton("▶ 启动军团")
        self.run_btn.clicked.connect(self._run_legion)
        rrow.addWidget(self.task_edit, 1)
        rrow.addWidget(self.run_btn)
        # v4.146：任务模板（反复任务一键加载 task_hint，开工前能力审计据此跑）
        self.tpl_btn = QPushButton(" 任务模板")
        self.tpl_btn.setIcon(_nav_icon_qicon("清单", THEME["text"], 15))
        self.tpl_btn.setToolTip("保存/套用/删除任务模板（must_roles/must_capabilities/task_hint）")
        self.tpl_btn.clicked.connect(self._open_task_templates)
        rrow.addWidget(self.tpl_btn)
        # v4.137：常驻「停止」入口。此前唯一的终止按钮藏在 human 模式的授权弹窗里，
        # 波内执行阶段（最耗时、也正是最想停的时候）界面上压根没有出口 ——
        # 表现为「删了团队它还在跑，而且停不下来」。运行时才显示。
        self.stop_btn = QPushButton(" 停止")
        self.stop_btn.setIcon(_nav_icon_qicon("停止", THEME["text"], 15))
        self.stop_btn.setToolTip(
            "向军团发出停止指令：\n"
            "  • 它会跑完正在进行的这一步后收尾，不把成员调用拦腰砍断\n"
            "  • 已产出的东西保留，可续跑\n"
            "（想更硬一点：删除该项目时选「立即停止并删除」）")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(self._on_stop_clicked)
        rrow.addWidget(self.stop_btn)
        # v4.124.6：续跑按钮，默认隐藏（_refresh_head 按 cur_project_id 是否带 ckpt 切可见）
        self.resume_btn = QPushButton("⏵ 续跑")
        self.resume_btn.setVisible(False)
        self.resume_btn.clicked.connect(self._on_resume_clicked)
        # 用一个状态变量记录「续跑弹窗选了哪种模式」：None / "from_scratch" / "resume"
        self._pending_resume = None
        rrow.addWidget(self.resume_btn)
        rb.addLayout(rrow)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(160)
        self.log_view.setPlaceholderText("执行日志与产出会显示在这里")
        rb.addWidget(self.log_view)
        # v4.124.8：联系项目经理 —— 军团运行时把要求传给 PM（两档：备忘 / 急件）
        self.pm_box = QGroupBox("联系项目经理")
        pm_lay = QVBoxLayout(self.pm_box)
        self.pm_msg_edit = QLineEdit()
        self.pm_msg_edit.setPlaceholderText("给项目经理传句话，例如：把选品范围收窄到 3C 类目")
        self.pm_msg_edit.returnPressed.connect(self._on_send_pm)
        pm_row = QHBoxLayout()
        self.pm_urgent_cb = QCheckBox("急件（本波跑完立即响应）")
        self.pm_urgent_cb.setToolTip(
            "默认「备忘」：进队列，下一个波界交给 PM。\n"
            "勾选「急件」：本波跑完后立即打断、PM 就地响应。\n"
            "两种都会进审计账本（与授权同一 run_id 谱系）。")
        self.pm_send_btn = QPushButton("发送")
        self.pm_send_btn.clicked.connect(self._on_send_pm)
        pm_row.addWidget(self.pm_urgent_cb)
        pm_row.addStretch(1)
        pm_row.addWidget(self.pm_send_btn)
        pm_lay.addWidget(self.pm_msg_edit)
        pm_lay.addLayout(pm_row)
        self.pm_box.setEnabled(False)   # 军团运行且开启验收（有 PM）时才启用
        rb.addWidget(self.pm_box)
        rv.addWidget(run_box)

        # v4.183.0：授权审计流（复用 legion_auth.jsonl + legion_tool_audit.jsonl）
        self.audit_feed = LegionAuditFeed()
        rv.addWidget(self.audit_feed, 1)

        # v4.148.1（UI 化繁为简，大哥定调）：页面重排为「💬 聊天（默认）/ 👥 角色库 /
        # 🧩 团队库 / ⚙️ 编排（高级，默认隐藏）」。编排页整段代码保留不删 —— 续跑/
        # 波次微调/补录数据等高级操作仍挂在它上面，点 ⚙️ 随时可展开；日常只面对聊天页。
        # 左栏（项目列表 + 按钮）不动 —— 项目即团队的载体，很多回调查它。
        self.chat_panel = LegionChatPanel(mw=self.mw)
        self.chat_panel.set_pm_sender(self._chat_send_pm)
        self.chat_panel.set_auth_resolver(self._chat_resolve_auth)
        self.chat_panel.set_auth_dialog_opener(self._open_auth_dialog)
        self.chat_panel.set_stopper(self._on_stop_clicked)   # v4.137 对话页也能停
        self.chat_panel.set_skill_helper(self._skill_cmd)    # v4.139 对话里查/搜/装技能
        self.chat_panel.set_launcher(self._chat_launch)      # v4.148.1 聊天框直接「启动 …」
        # v4.246.0 组队对话化：对话里说需求 → PM 出方案 → 一句话审批
        self.chat_panel.set_team_builder(self._chat_team_build)
        self.chat_panel.set_team_approver(self._chat_team_approve)
        # v4.247.0 管理命令对话化：项目信息/复制/删除/补录/清记忆/报告
        self.chat_panel.set_manager(self._chat_manage)

        right_container = QWidget()
        rcv = QVBoxLayout(right_container)
        rcv.setContentsMargins(0, 0, 0, 0)
        rcv.setSpacing(8)

        # v4.183.0：军团实时状态条（常驻所有页顶部，跨页可见）
        self.status_strip = LegionStatusStrip()
        rcv.addWidget(self.status_strip)

        # 顶部 tab 切换条（聊天 / 角色库 / 团队库 / ⚙️编排）
        tab_row = QHBoxLayout()
        tab_row.setSpacing(8)
        self._tab_chat = QPushButton(" 聊天")
        self._tab_chat.setIcon(_nav_icon_qicon("对话", THEME["text"], 15))
        self._tab_roles = QPushButton(" 角色库")
        self._tab_roles.setIcon(_nav_icon_qicon("角色", THEME["text"], 15))
        self._tab_teams = QPushButton(" 团队库")
        self._tab_teams.setIcon(_nav_icon_qicon("技能", THEME["text"], 15))
        self._tab_orch = QPushButton(" 编排")
        self._tab_orch.setIcon(_nav_icon_qicon("编排", THEME["text"], 15))
        for _tb in (self._tab_chat, self._tab_roles, self._tab_teams, self._tab_orch):
            _tb.setCheckable(True)
            _tb.setCursor(Qt.PointingHandCursor)
            _tb.setFixedHeight(34)
        self._tab_chat.setChecked(True)          # 默认进聊天页
        self._tab_chat.clicked.connect(lambda: self._switch_page(0))
        self._tab_roles.clicked.connect(lambda: self._switch_page(1))
        self._tab_teams.clicked.connect(lambda: self._switch_page(2))
        self._tab_orch.clicked.connect(lambda: self._switch_page(3))
        tab_row.addWidget(self._tab_chat)
        tab_row.addWidget(self._tab_roles)
        tab_row.addWidget(self._tab_teams)
        # ⚙️ 切换「编排（高级）」页的显隐：只藏 tab 按钮，不销毁任何控件/信号，
        # 高级操作（续跑、波次微调、补录、清记忆）都还在编排页上，随时可展开。
        self._gear_btn = QPushButton("")
        self._gear_btn.setIcon(_nav_icon_qicon("设置", THEME["text"], 16))
        self._gear_btn.setCheckable(True)
        self._gear_btn.setFixedHeight(34)
        self._gear_btn.setFixedWidth(44)
        self._gear_btn.setToolTip("展开「编排」高级页：波次微调 / 续跑 / 补录数据 / 清记忆")
        self._gear_btn.setCursor(Qt.PointingHandCursor)
        self._gear_btn.toggled.connect(self._toggle_orch_tab)
        tab_row.addWidget(self._gear_btn)
        tab_row.addStretch(1)
        rcv.addLayout(tab_row)

        # 三张新页
        self._roles_page = self._build_roles_page()
        self._teams_page = self._build_teams_page()

        self._stack = QStackedWidget()
        self._stack.addWidget(self.chat_panel)   # 页0 聊天（默认）
        self._stack.addWidget(self._roles_page)  # 页1 角色库
        self._stack.addWidget(self._teams_page)  # 页2 团队库
        self._stack.addWidget(right)             # 页3 编排（原右栏，高级）
        rcv.addWidget(self._stack, 1)

        self._style_tabs()
        self._toggle_orch_tab(False)             # 默认藏编排 tab
        panes.addWidget(right_container)
        panes.setStretchFactor(0, 0)
        panes.setStretchFactor(1, 1)
        panes.setSizes([240, 800])
        panes.handle(1).setToolTip("拖动调整项目列表与工作区宽度")

    def _toggle_orch_tab(self, on):
        """⚙️ 开关：显示/隐藏「编排」高级页 tab。开着时编排序号仍为 3。"""
        self._tab_orch.setVisible(bool(on))
        if not on and self._stack.currentIndex() == 3:
            self._switch_page(0)

    def _switch_page(self, idx):
        """切页并刷新 tab 高亮（0 聊天 / 1 角色库 / 2 团队库 / 3 编排-高级）。"""
        self._stack.setCurrentIndex(idx)
        # 直调（非点击）时也要同步 checked 态 —— 点击路径 Qt 自己会切，
        # 程序路径（如团队库点启动跳聊天页）必须手动对齐。
        self._tab_chat.setChecked(idx == 0)
        self._tab_roles.setChecked(idx == 1)
        self._tab_teams.setChecked(idx == 2)
        self._tab_orch.setChecked(idx == 3)
        if idx == 1:
            self._refresh_roles_page()
        elif idx == 2:
            self._refresh_teams_page()
        self._style_tabs()

    def _style_tabs(self):
        """按选中态给 tab 上色（active=accent / inactive=card）。"""
        from ui import THEME
        active = (f"QPushButton{{background:{THEME['accent']};color:#fff;border:none;"
                  f"border-radius:8px;padding:0 16px;font-size:13px;font-weight:600;}}")
        inactive = (f"QPushButton{{background:{THEME['card']};color:{THEME['text']};"
                    f"border:1px solid {THEME['border']};border-radius:8px;padding:0 16px;"
                    f"font-size:13px;}}"
                    f"QPushButton:disabled{{color:{THEME['faint']};}}")
        for _tb in (self._tab_chat, self._tab_roles, self._tab_teams, self._tab_orch):
            _tb.setStyleSheet(active if _tb.isChecked() else inactive)

    # ---- v4.148.1：角色库页 ----
    def _build_roles_page(self):
        """角色库：左边角色清单，右边「员工简历」详情（对标 TeamWork 员工卡）。"""
        from ui import THEME
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        split = QSplitter()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("角色库（角色即能力 —— 工具/技能/纪律都在角色卡上，"
                            "PM 不再代配）"))
        self.roles_list = QListWidget()
        self.roles_list.currentItemChanged.connect(self._on_role_selected)
        lv.addWidget(self.roles_list, 1)
        b_role_new = QPushButton("+ 新建角色")
        b_role_new.clicked.connect(self._add_standalone_role)
        lv.addWidget(b_role_new)
        split.addWidget(left)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.role_detail = QTextBrowser()
        self.role_detail.setStyleSheet(
            f"QTextBrowser{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:10px;padding:12px 12px;font-size:13px;color:{THEME['text']};}}")
        rv.addWidget(self.role_detail, 1)
        rb = QHBoxLayout()
        self.role_edit_btn = QPushButton(" 编辑此角色")
        self.role_edit_btn.setIcon(_nav_icon_qicon("编辑", THEME["text"], 15))
        self.role_edit_btn.clicked.connect(self._edit_current_role)
        rb.addWidget(self.role_edit_btn)
        rb.addStretch(1)
        rv.addLayout(rb)
        split.addWidget(right)
        split.setSizes([260, 640])
        lay.addWidget(split)
        return page

    def _current_role_library(self):
        """角色库数据源：默认角色库（已叠加角色成长库 override）。"""
        try:
            return legion.default_role_library()
        except Exception:
            return []

    def _refresh_roles_page(self, keep_sel=True):
        cur = (self.roles_list.currentItem().data(Qt.UserRole)
               if keep_sel and hasattr(self, "roles_list")
               and self.roles_list.currentItem() else None)
        self.roles_list.blockSignals(True)
        self.roles_list.clear()
        lib = self._current_role_library()
        for r in lib:
            tools = r.get("tools") or []
            sk = r.get("skills") or []
            tag = f"（{len(tools)} 工具 · {len(sk)} 技能）" if (tools or sk) else ""
            it = QListWidgetItem(f"{r.get('emoji') or '▫️'} {r.get('name', '?')}  {tag}")
            it.setData(Qt.UserRole, r.get("name"))
            self.roles_list.addItem(it)
        self.roles_list.blockSignals(False)
        _hit = None
        if cur:
            for i in range(self.roles_list.count()):
                if self.roles_list.item(i).data(Qt.UserRole) == cur:
                    _hit = i
                    break
        self.roles_list.setCurrentRow(_hit if _hit is not None else 0)

    def _on_role_selected(self, cur, _prev=None):
        if cur is None:
            return
        name = cur.data(Qt.UserRole)
        role = next((r for r in self._current_role_library()
                     if r.get("name") == name), None)
        if not role:
            return
        tools = "、".join(role.get("tools") or []) or "（无）"
        skills = "、".join(role.get("skills") or []) or "（无）"
        body = (role.get("constraints") or "").replace("&", "&amp;") \
                                               .replace("<", "&lt;")
        body = body.replace("\n", "<br>")
        self.role_detail.setHtml(
            f"<h2 style='margin:4px 0'>{role.get('emoji') or ''} "
            f"{role.get('name', '')} <span style='font-size:13px;color:#888'>"
            f"{role.get('category') or ''}</span></h2>"
            f"<p><b>使命：</b>{role.get('mission', '')}</p>"
            f"<p><b>🧰 工具集：</b>{tools}<br>"
            f"<b>🧩 技能：</b>{skills}</p>"
            f"<p><b>📦 交付形态：</b>{role.get('output_format', '')}<br>"
            f"<b>⭐ 质量线：</b>{role.get('quality', '')}<br>"
            f"<b>🔍 自检：</b>{role.get('self_check', '')}</p>"
            f"<hr><div style='white-space:pre-wrap'>{body}</div>")

    def _edit_current_role(self):
        """编辑当前选中的角色卡（复用 RoleEditor，改完写回角色成长库并刷新）。"""
        cur = self.roles_list.currentItem()
        if not cur:
            return
        name = cur.data(Qt.UserRole)
        role = next((r for r in self._current_role_library()
                     if r.get("name") == name), None)
        if not role:
            return
        dlg = RoleEditor(role=role, parent=self)
        if dlg.exec() != RoleEditor.Accepted:
            return
        new = dlg.get_role()
        # 写进角色成长库（role_library_override.json）—— 与「装技能挂角色」同一落点，
        # 下一次 default_role_library() 就带上改动；本会话立即刷新。
        try:
            ov = legion._cm_json_load(legion.ROLE_OVERRIDE_PATH, {})
            if not isinstance(ov, dict):
                ov = {}
            ov[name] = dict(ov.get(name) or {})
            for k in ("emoji", "mission", "constraints", "tools", "skills",
                      "output_format", "quality", "self_check"):
                if k in new and new[k] is not None:
                    ov[name][k] = new[k]
            legion._cm_json_save(legion.ROLE_OVERRIDE_PATH, ov)
        except Exception as e:
            _notice("角色没保存上", kind="error", detail=str(e)[:180])
        self._refresh_roles_page(keep_sel=True)

    def _add_standalone_role(self):
        """从角色库直接新建角色（进成长库；入队仍由团队页/PM 拉人完成）。"""
        dlg = RoleEditor(role=legion.new_role(name="新角色"), parent=self)
        if dlg.exec() != RoleEditor.Accepted:
            return
        new = dlg.get_role()
        try:
            ov = legion._cm_json_load(legion.ROLE_OVERRIDE_PATH, {})
            if not isinstance(ov, dict):
                ov = {}
            ov[new.get("name") or "新角色"] = {
                k: new[k] for k in ("emoji", "mission", "constraints", "tools",
                                    "skills", "output_format", "quality",
                                    "self_check") if k in new
            }
            legion._cm_json_save(legion.ROLE_OVERRIDE_PATH, ov)
        except Exception as e:
            _notice("新角色没保存上", kind="error", detail=str(e)[:180])
        self._refresh_roles_page(keep_sel=False)

    # ---- v4.148.1：团队库页 ----
    def _build_teams_page(self):
        """团队库：项目即成品配方（角色×波次×口径已冻结），克隆即用。"""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(QLabel("团队库（每个团队 = 角色 × 波次 × 口径的配方；"
                             "点「克隆」改个主题就能开跑）"))
        top.addStretch(1)
        b_new_team = QPushButton("+ 新建团队")
        b_new_team.clicked.connect(self._add_project)
        top.addWidget(b_new_team)
        b_pm_team = QPushButton(" PM 出方案（我审批）")
        b_pm_team.setIcon(_nav_icon_qicon("角色", THEME["text"], 15))
        b_pm_team.clicked.connect(self._auto_team)
        top.addWidget(b_pm_team)
        # v4.148.2（跑通即存配方）：把当前跑通的项目冻结成命名配方进团队库
        b_save_recipe = QPushButton(" 存为配方（当前项目）")
        b_save_recipe.setIcon(_nav_icon_qicon("存档", THEME["text"], 15))
        b_save_recipe.setToolTip(
            "把当前选中项目跑通后的 阵容+波次+纪律+数据口径 冻结成配方：\n"
            "可命名、可配填空变量（inputs）和任务模板，之后从团队库一键克隆启动。")
        b_save_recipe.clicked.connect(self._save_as_recipe)
        top.addWidget(b_save_recipe)
        lay.addLayout(top)
        self.teams_list = QListWidget()
        self.teams_list.setSpacing(4)
        self.teams_list.itemDoubleClicked.connect(self._on_team_launch)
        self.teams_list.currentItemChanged.connect(self._on_team_sel_changed)
        lay.addWidget(self.teams_list, 1)
        brow = QHBoxLayout()
        b_launch = QPushButton("▶ 启动此团队")
        b_launch.clicked.connect(self._on_team_launch)
        b_clone = QPushButton("⧉ 克隆")
        b_clone.clicked.connect(self._on_team_clone)
        b_edit = QPushButton(" 编辑成员/波次")
        b_edit.setIcon(_nav_icon_qicon("编辑", THEME["text"], 15))
        b_edit.clicked.connect(self._on_team_edit)
        b_del = QPushButton(" 删除")
        b_del.setIcon(_nav_icon_qicon("删除", THEME["text"], 15))
        b_del.clicked.connect(self._on_team_delete)
        # v4.250.0：克隆/编辑/删除是选中后才需要的低频操作，默认隐藏、选中浮现
        self._team_edit_btns = (b_clone, b_edit, b_del)
        for b in (b_clone, b_edit, b_del):
            b.setVisible(False)
        for b in (b_launch, b_clone, b_edit, b_del):
            b.setCursor(Qt.PointingHandCursor)
            brow.addWidget(b)
        brow.addStretch(1)
        lay.addLayout(brow)
        return page

    def _on_team_sel_changed(self, cur, prev):
        """v4.250.0：团队库选中才有克隆/编辑/删除，没选中隐藏（治「按钮多」）。"""
        has = cur is not None
        for b in self._team_edit_btns:
            b.setVisible(has)

    def _refresh_teams_page(self):
        """团队列表：emoji + 名称 + 成员头像串 + 波次流程线 + 续跑标记。"""
        cur = (self.teams_list.currentItem().data(Qt.UserRole)
               if hasattr(self, "teams_list") and self.teams_list.currentItem()
               else None)
        self.teams_list.blockSignals(True)
        self.teams_list.clear()
        for p in self.data.get("projects", []):
            # v4.148.2（⑤a）：流程线 —— 「🌐研究员+⚔️竞品分析师 → 📊分析师 → ✍️写手」
            flow = []
            for w in (p.get("waves") or []):
                names = [f"{m.get('emoji') or ''}{m.get('name') or '?'}"
                         for m in (w.get("members") or []) if m.get("name")]
                if names:
                    flow.append("+".join(names))
            flow_line = " → ".join(flow) or "（空团队）"
            ck = legion.has_checkpoint(p.get("id", ""))
            tag = ""
            if ck and ck.get("corrupt"):
                tag = "  ⚠️ 存档损坏"
            elif ck:
                tag = f"  🟡 可续跑(第{ck.get('last_completed_wave', 0) + 2}波起)"
            recipe_tag = "  📦配方" if (p.get("inputs") and p.get("task_template")) else ""
            line2 = f"　　{(p.get('description') or '').strip()[:48]}"
            it = QListWidgetItem(
                f"{p.get('emoji') or '🧩'} {p.get('name', '未命名')}{tag}{recipe_tag}\n"
                f"　　🔗 {flow_line}\n"
                f"{line2}")
            it.setData(Qt.UserRole, p.get("id"))
            self.teams_list.addItem(it)
        self.teams_list.blockSignals(False)
        if cur:
            for i in range(self.teams_list.count()):
                if self.teams_list.item(i).data(Qt.UserRole) == cur:
                    self.teams_list.setCurrentRow(i)
                    break
            else:
                self.teams_list.setCurrentRow(0)
        else:
            self.teams_list.setCurrentRow(0)

    def _surface(self, msg):
        """表单没填完、还没选项目：写到顶部一句话，不弹窗。"""
        strip = getattr(self, "status_strip", None)
        if strip is not None and hasattr(strip, "set_sentence"):
            strip.set_sentence(msg)
            return
        _notice(msg, kind="warn")

    def _save_as_recipe(self):
        """v4.148.2（跑通即存配方）：把当前项目冻结成命名配方。

        深拷贝阵容/波次/闸门配置 + 继承 briefing（组织记忆），剥掉运行期状态
        （锁定标的/否决黑名单/补录挂载/存档），配 inputs + task_template 后
        作为一个新项目落盘 —— 团队库里从此多一个可克隆的成品。
        """
        p = self._cur_project()
        if not p:
            self._surface("先在左侧或团队库选中要固化的项目。")
            return
        if not legion.wave_members(p):
            self._surface("这个项目还没有成员，先给波次里加人。")
            return
        dlg = ProjectEditor(p, self)
        dlg.setWindowTitle("存为配方")
        if dlg.exec() != QDialog.Accepted:
            return
        d = dlg.get_data()
        if not d["name"]:
            return
        np = copy.deepcopy(p)
        np["id"] = str(__import__("uuid").uuid4())
        np["name"] = d["name"]
        np["emoji"] = d["emoji"] or p.get("emoji", "")
        np["description"] = d["description"]
        np["category"] = d["category"]
        # 配方字段来自编辑器（含 inputs / task_template）
        np["inputs"] = d.get("inputs") or []
        np["task_template"] = d.get("task_template") or ""
        # 剥运行期状态：配方是干净的可复用成品，不背旧任务的包袱
        for k in ("locked_target", "dead_directions", "manual_files"):
            np.pop(k, None)
        self.data.setdefault("projects", []).append(np)
        _ui_save_legion(self.data)
        self._refresh_projects(select_id=np["id"])
        self._refresh_teams_page()
        _notice("已存为配方", kind="success",
                detail=("团队库点启动即可填空开跑" if np["inputs"]
                        else "启动时手动输任务即可"))

    def _teams_cur_project(self):
        it = self.teams_list.currentItem() if hasattr(self, "teams_list") else None
        if not it:
            return None
        return legion.find_project(self.data, it.data(Qt.UserRole))

    def _on_team_launch(self, *_a):
        """从团队库启动：选中该项目 → 切到聊天页 → 聚焦聊天输入框。

        v4.148.2：项目配了 inputs/task_template（配方）→ 先弹填空表单，
        渲染出任务后直接开跑；普通项目保持原行为（切聊天页聚焦）。
        """
        p = self._teams_cur_project()
        if not p:
            return
        self._on_select_project_by_id(p.get("id"))
        self._switch_page(0)
        # v4.148.2：配方填空启动
        if (p.get("inputs") or []) and (p.get("task_template") or "").strip():
            dlg = RecipeLaunchDialog(p, self)
            if dlg.exec() != QDialog.Accepted:
                return
            task = legion.render_task_template(p, dlg.values())
            if self.worker is not None and self.worker.isRunning():
                self.chat_panel.say("系统", "军团正在跑 —— 等它跑完，或先「⛔ 停止」。")
                return
            self.task_edit.setText(task)
            self._run_legion()
            self.chat_panel.say("系统", f"🚀 配方「{p.get('name')}」已按填空启动。"
                                        "浏览器弹出后记得点 VPN 扩展「连接」。")
            return
        if hasattr(self.chat_panel, "input"):
            self.chat_panel.input.setFocus()

    def _on_team_clone(self):
        """克隆当前选中的团队（复用 _dup_project，完成后刷新团队列表并选中新团）。"""
        p = self._teams_cur_project()
        if not p:
            return
        self.cur_project_id = p.get("id")
        self._dup_project()
        self._refresh_teams_page()

    def _on_team_edit(self):
        p = self._teams_cur_project()
        if not p:
            return
        self._on_select_project_by_id(p.get("id"))
        self._switch_page(3)      # 编辑成员/波次 → 编排（高级）页
        self._gear_btn.setChecked(True)
        self._edit_project()

    def _on_team_delete(self):
        p = self._teams_cur_project()
        if not p:
            return
        self._on_select_project_by_id(p.get("id"))
        self._del_project()
        self._refresh_teams_page()

    def _on_select_project_by_id(self, pid):
        for i in range(self.proj_list.count()):
            if self.proj_list.item(i).data(Qt.UserRole) == pid:
                self.proj_list.setCurrentRow(i)
                break

    # ---- 对话页回调（由 LegionChatPanel 注入）----
    def _chat_launch(self, task_text):
        """v4.148.1：聊天框「启动军团 <任务>」→ 用当前选中团队开跑。"""
        p = self._cur_project()
        if not p:
            self.chat_panel.say("系统", "还没有选中团队。先去「团队库」选一个。"
                                        "（或克隆/新建一个），再回来启动。")
            return
        if not legion.wave_members(p):
            self.chat_panel.say("系统", f"团队「{p.get('name')}」还没有成员。"
                                        "去「团队库 → 编辑成员/波次」加人后再启动。")
            return
        if self.worker is not None and self.worker.isRunning():
            self.chat_panel.say("系统", "军团正在跑 —— 等它跑完，或先「⛔ 停止」。")
            return
        self.task_edit.setText(task_text)
        self._run_legion()
        self.chat_panel.say("系统", f"🚀 已用团队「{p.get('name')}」启动军团，"
                                    "任务已下达。浏览器弹出后记得点 VPN 扩展「连接」。")

    def _chat_send_pm(self, text, urgent=False):
        """对话页输入框 → PM 留言（复用既有 _on_send_pm 的投送逻辑）。"""
        if self.worker is None or not self.worker.isRunning():
            self.log_view.append(f"\n💬 你 → 项目经理：{text}\n（军团未运行，消息未发送）\n")
            # v4.293.0：旧版只往技术日志框写这一行，对话时间线零回显 ——
            # 用户说「建角色，找技能」后看着像 PM 不理人。这里补一条对话内回执，
            # 明确告知没送达，并给出真正有执行入口的指令（别再让人对着空气下令）。
            panel = getattr(self, "chat_panel", None)
            if panel is not None and hasattr(panel, "say"):
                panel.say("系统",
                          "💬 军团没在跑，没有项目经理在线，这句没送达，也没有后台执行。\n"
                          "· 缺角角色在「批准组建」时已自动入库，不用再建；\n"
                          "· 找技能：直接说「找技能」，我按 PM 报的缺口名去 GitHub 找；也可说「去 GitHub 找 <技能名>」；\n"
                          "· 开工：说「启动军团 <任务描述>」。")
            return
        if self.worker.send_message(text, urgent=urgent):
            kind = "急件" if urgent else "备忘"
            self.log_view.append(f"\n💬 你 → 项目经理（{kind}）：{text}\n")

    def _chat_resolve_auth(self, intent, text):
        """对话页一句话决策 → 送回 worker（intent∈pass/reject/abort）。"""
        if self.worker is None or not self.worker.isRunning():
            self.log_view.append("\n⚠️ 授权上下文已失效（军团未运行），忽略。\n")
            if hasattr(self, "chat_panel"):
                self.chat_panel.auth_resolved()
            return
        try:
            if intent == "reject" and text:
                self.worker.set_auth_revision(text)
                self.log_view.append(f"\n✍️ 你的改稿要求：{text}\n")
            self.worker.set_auth_result(intent)
            _zh = {"pass": "✅ 放行下一波", "reject": "↩︎ 打回重做",
                   "abort": "⛔ 终止军团"}.get(intent, intent)
            self.log_view.append(f"\n{_zh}\n")
            if hasattr(self, "chat_panel"):
                self.chat_panel.say("你", f"授权决定：{_zh}")
        except Exception as e:
            self.log_view.append(f"\n⚠️ 授权结果发送失败：{e}\n")

    # ---- 组队对话化（v4.246.0）：对话说需求 → PM 出方案 → 一句话审批 ----
    def _chat_team_build(self, need):
        """对话页组队命令 → 复用 TeamBuildWorker 出方案（不弹窗）。"""
        if self.worker is not None and self.worker.isRunning():
            self.chat_panel.say("系统", "军团正在跑，先「⛔ 停止」再组队。")
            return
        self._team_need = need
        self._team_advice = ""
        self._team_plan = None
        self._team_created_proj = None
        # v4.248.0：组队 = 新建团队，绝不覆盖选中的老团队
        p = legion.new_project(name="新军团", emoji="🧙")
        self.data.setdefault("projects", []).append(p)
        self._team_created_proj = p
        self._team_target_proj = p
        lib = self.data.get("role_library") or []
        self._tb_worker = TeamBuildWorker(self.mw, need, lib, self.data)
        self._tb_worker.done.connect(self._on_chat_team_plan)
        self._tb_worker.failed.connect(self._on_chat_team_fail)
        self._tb_worker.start()

    def _discard_chat_team_draft(self):
        """组队解析失败或 PM 没出方案时，清掉这次新建的空项目。"""
        projects, removed = legion.drop_empty_team_draft(
            self.data.get("projects") or [],
            getattr(self, "_team_created_proj", None))
        if removed:
            self.data["projects"] = projects
            self._team_created_proj = None
            self._team_target_proj = None
            self._team_plan = None
        return removed

    def _on_chat_team_plan(self, text):
        """PM 方案回传：缓存 plan，交给聊天页渲染 + 进入待审批态。"""
        self._team_plan = legion.parse_team_plan(text)
        if not self._team_plan:
            self._discard_chat_team_draft()
        self.chat_panel.on_team_plan(text, self.data.get("role_library") or [])

    def _on_chat_team_fail(self, msg):
        self._discard_chat_team_draft()
        self.chat_panel.on_team_plan_fail(msg)

    def _chat_team_approve(self, intent, text):
        """对话页组队审批：pass 批准写项目 / reject 带意见重跑 / abort 放弃。"""
        if intent == "abort":
            self._team_plan = None
            self._team_need = None
            if getattr(self, "_team_created_proj", None) is not None:
                self.data["projects"] = [
                    x for x in self.data.get("projects", [])
                    if x is not self._team_created_proj]
                self._team_created_proj = None
            self.chat_panel.say("系统", "已放弃这次组队。")
            return
        if intent == "reject":
            # 带意见重跑（复用 TeamBuildDialog._reject_plan 的意见拼装方式）
            self._team_advice = (text or "").strip()
            need = self._team_need or ""
            if self._team_advice:
                need = need + "\n\n【上一版被打回，用户意见如下，必须照改】\n" + self._team_advice
            self._team_plan = None
            lib = self.data.get("role_library") or []
            self._tb_worker = TeamBuildWorker(self.mw, need, lib, self.data)
            self._tb_worker.done.connect(self._on_chat_team_plan)
            self._tb_worker.failed.connect(self._on_chat_team_fail)
            self._tb_worker.start()
            self.chat_panel.say("系统", "已打回，项目经理正在照意见重拟方案…")
            return
        # pass：批准组建（复用 TeamBuildDialog._approve 的既有逻辑，含审计）
        plan = getattr(self, "_team_plan", None)
        if not plan:
            self.chat_panel.say("系统", "组队方案已失效，重新说一次需求。")
            return
        p = getattr(self, "_team_target_proj", None) or self._cur_project()
        if not p:
            p = legion.new_project(name="新军团", emoji="🧙")
            self.data.setdefault("projects", []).append(p)
        need = getattr(self, "_team_need", "") or ""
        p, rep = legion.approve_team_plan(
            self.data, p, plan, self.data.get("role_library") or [],
            adopt_missing=True)
        # v4.294.0：PM 报的差技能留在会话里，供对话里「找技能」按真名去搜。
        # 只留内存、不落盘、不改数据结构：批准完 _team_plan 就置 None，
        # 旧版缺口随它一起消失，于是「缺技能」也只会回「没检测到缺口」。
        self._last_skill_gaps = [
            dict(x) for x in (plan.get("missing_skills") or [])
            if isinstance(x, dict) and str(x.get("name") or "").strip()]
        try:
            rec, _ = legion.save_team_recipe(self.data, need, plan)
            if rec:
                p["recipe_id"] = rec.get("id")
        except Exception as e:
            log.warning("班子留档失败: %s", e)
        # 宪法第二章：组队是第一道闸，批准动作必须留审计痕（可抽查）
        try:
            names = []
            for w in (plan.get("waves") or []):
                names += [m.get("name", "") for m in (w.get("members") or [])]
            legion.record_auth(
                p.get("id", ""), p.get("name", ""), 0, "team_plan",
                "PM:%s" % (plan.get("name") or ""), "approve", by="user",
                reason="批准组队方案：%s（%d 人）" % ("、".join(names)[:120], len(names)))
        except Exception as e:
            log.warning("组队审计写入失败: %s", e)
        self._team_plan = None
        self._team_need = None
        self._team_created_proj = None
        self._team_target_proj = None
        _ui_save_legion(self.data)
        self._refresh_projects(select_id=p.get("id"))
        self._rebuild_waves()
        self.chat_panel.say("系统", team_approve_reply(rep))

    def _chat_manage(self, kind):
        """v4.247.0：对话项目管理命令 → 复用既有方法（危险操作内部自带确认）。"""
        _fn = {
            "info": self._edit_project,
            "dup": self._dup_project,
            "delete": self._del_project,
            "manual": self._manage_manual,
            "wipe": self._wipe_memory,
            "report": self._open_last_report,
        }.get(kind)
        if not _fn:
            self.chat_panel.say("系统", "不认识的管理命令。")
            return
        try:
            _fn()
        except Exception as e:
            log.warning("对话管理命令 %s 失败: %s", kind, e)

    # ---- 工具 ----
    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
            elif it.layout() is not None:
                self._clear_layout(it.layout())

    def _cur_project(self):
        return legion.find_project(self.data, self.cur_project_id)

    def _resolve_skill_name(self, slug) -> str:
        """slug → "emoji name"，进程内缓存（避免每次刷新都全扫 skills 目录）。

        v4.121.5 起也能接受 {slug, name, emoji} 字典元素（archived_skills 用）：
        - 字典里的 name/emoji 是归档时的快照，优先用；磁盘重装回来后仍稳定显示原名
        - 兜底：缓存里没有时再走 _load_skill_prompt 拿最新
        """
        # v4.121.5: archived 元素是 dict，直接读快照
        snap_emoji = ""
        snap_name = ""
        if isinstance(slug, dict):
            snap_name = slug.get("name") or ""
            snap_emoji = slug.get("emoji") or ""
            slug = slug.get("slug", "")
        if not slug:
            return ""
        if slug not in self._skill_cache:
            info = legion._load_skill_prompt(slug)
            if info:
                emoji = info.get("emoji", "") or ""
                name = info.get("name") or slug
                self._skill_cache[slug] = f"{emoji} {name}".strip() if emoji else name
            else:
                self._skill_cache[slug] = f"⚠ {slug}"   # 找不到的标记一下
        cached = self._skill_cache[slug]
        # 如果字典里有快照而缓存里没 emoji（说明磁盘已无此 skill），优先用快照
        if snap_name and (cached.startswith("⚠") or " " not in cached.strip()):
            return f"{snap_emoji} {snap_name}".strip()
        return cached

    # ---- 项目列表 ----
    def _refresh_projects(self, select_id=None):
        target = select_id or self.cur_project_id
        self.proj_list.blockSignals(True)
        self.proj_list.clear()
        for p in self.data.get("projects", []):
            ck = legion.has_checkpoint(p.get("id", ""))
            if ck and ck.get("corrupt"):
                # v4.125 M-03：存档损坏——明示，不再静默当作"没有"
                tag = "  ⚠️ 存档损坏"
            elif ck:
                # v4.124.6：有 checkpoint → 项目后加 🟡 + 提示文字
                # v4.124.8 修正：续跑起点 = last_completed_wave + 2（+1 会显示成
                # 「上次完成的波」而非「下次要跑的波」，与日志提示差 1 让人困惑）。
                tag = f"  🟡 续(第{ck.get('last_completed_wave', 0)+2}波)"
            else:
                tag = ""
            it = QListWidgetItem(f"{p.get('emoji', '')} {p.get('name', '未命名')}".strip() + tag)
            it.setData(Qt.UserRole, p.get("id"))
            self.proj_list.addItem(it)
        self.proj_list.blockSignals(False)

        if target:
            for i in range(self.proj_list.count()):
                if self.proj_list.item(i).data(Qt.UserRole) == target:
                    self.proj_list.setCurrentRow(i)
                    break
        elif self.proj_list.count() > 0:
            self.proj_list.setCurrentRow(0)
        else:
            self.cur_project_id = None
            self._refresh_head()
            self._rebuild_waves()

    def _on_select_project(self, cur, prev):
        if cur is None:
            return
        self.cur_project_id = cur.data(Qt.UserRole)
        self._refresh_head()
        self._rebuild_waves()
        # v4.135.0：换项目同步切对话页历史（legion_chat/<pid>.json）
        if hasattr(self, "chat_panel"):
            try:
                self.chat_panel.reload_for_project(self.cur_project_id)
            except Exception:
                pass
        # v4.183.0：换项目加载该项目的授权审计流
        try:
            self.audit_feed.load(self.cur_project_id)
        except Exception:
            pass

    def _refresh_head(self):
        p = self._cur_project()
        # v4.124.6：续跑按钮的可见性（依赖 cur_project_id 是否有 ckpt）
        _ck_raw = legion.has_checkpoint(p.get("id", "")) if p else None
        has_ck = bool(_ck_raw) and not _ck_raw.get("corrupt")
        if hasattr(self, "resume_btn"):
            self.resume_btn.setVisible(bool(has_ck))
            if has_ck:
                ck = _ck_raw
                # v4.124.8 修正：续跑起点 = last_completed_wave + 2（与日志「从第 N 波启动」对齐）
                self.resume_btn.setText(
                    f"⏵ 续跑(第{ck.get('last_completed_wave', 0)+2}波)")
                self.resume_btn.setToolTip(
                    f"上次中断于：{ck.get('saved_at_human', '')}\n"
                    f"已完成 {ck.get('last_completed_wave', 0)+1} 波\n"
                    f"续跑从第 {ck.get('last_completed_wave', 0)+2} 波启动\n"
                    "点击会弹窗让你选：续/重/取")
        if not p:
            self.head.setText("尚未选择项目")
            self.sub.setText("点「+ 添加团队」新建一个")
            return
        ck_tag = ""
        if has_ck:
            ck = _ck_raw
            ck_tag = (f"  ·  💾 上次中断：第 {ck.get('last_completed_wave', 0)+1} 波完成 "
                      f"({ck.get('saved_at_human', '')})")
        elif _ck_raw and _ck_raw.get("corrupt"):
            # v4.125 M-03：损坏存档要在界面明示
            ck_tag = "  ·  ⚠️ 存档损坏，无法续跑（重新开跑将从第 1 波开始）"
        # v4.124.14：记忆层状态直接显示在标题栏 —— 「看不见的记忆＝失控的记忆」
        mem_bits = []
        _raw = p.get("locked_target")
        _lt = (_raw.get("text", "") if isinstance(_raw, dict)
               else str(_raw or "")).strip()
        if _lt:
            mem_bits.append(f"🔒{_lt[:18]}")
        _nd = len(p.get("dead_directions") or [])
        if _nd:
            mem_bits.append(f"🚫{_nd}")
        _nm = len(p.get("manual_files") or [])
        if _nm:
            mem_bits.append(f"📎{_nm}")
        mem_tag = ("  ·  " + " ".join(mem_bits)) if mem_bits else ""
        self.head.setText(f"{p.get('emoji', '')} {p.get('name', '')}".strip())
        self.sub.setText(f"{p.get('category', '')} · {legion.project_summary(p)}"
                         f"{(' · ' + p['description']) if p.get('description') else ''}"
                         f"{ck_tag}{mem_tag}")

    # ---- v4.124.14：记忆层管理（补录数据归属 / 清空记忆）----
    def _manage_manual(self):
        """手工补录文件归属管理：挂载到本项目 / 归档（移出自动扫描）。"""
        p = self._cur_project()
        if not p:
            self._surface("先选一个项目。")
            return
        files = legion.list_manual_files(include_archived=True)
        if not files:
            _notice("还没有补录文件", kind="info",
                    detail="把 manual_ 开头的 JSON 放进补录目录后再来。")
            return
        attached = set(p.get("manual_files") or [])

        dlg = QDialog(self)
        dlg.setWindowTitle("📎 手工补录数据 · 归属管理")
        _fit_dlg(dlg, 620, 380)
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel(
            "只有**挂载到本项目**的补录文件才会注入 PM 提示词。\n"
            "未挂载的文件不会被任何任务自动读取 —— 上一份跨境电商的补录不会再把新任务带跑偏。"))
        lst = QListWidget()
        lst.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for name in files:
            mark = "✅ 已挂载" if name in attached else "　未挂载"
            archived = name.startswith("archive/")
            if archived:
                mark = "🗄 已归档"
            lst.addItem(f"{mark} · {name}")
        v.addWidget(lst, 1)

        def _names_from_selected():
            out = []
            for it in lst.selectedItems():
                out.append(it.text().split(" · ", 1)[-1].strip())
            return out

        def _toggle():
            names = _names_from_selected()
            if not names:
                return
            for n in names:
                if n.startswith("archive/"):
                    continue
                legion.attach_manual_file(p.get("id", ""), n, on=(n not in attached))
            self._refresh_head()
            self._manage_manual_refresh = True
            dlg.accept()
            self._manage_manual()

        def _archive():
            names = _names_from_selected()
            if not names:
                return
            if QMessageBox.question(
                    self, "归档补录文件",
                    f"把 {len(names)} 份文件移入 manual_archive/ ？\n"
                    "归档后不再被任何任务自动扫描（文件不删除，可手动放回）。",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            for n in names:
                legion.archive_manual_file(n)
                legion.attach_manual_file(p.get("id", ""), n, on=False)
            self._refresh_head()
            dlg.accept()
            self._manage_manual()

        row = QHBoxLayout()
        b_tog = QPushButton("挂载 / 取消挂载")
        b_tog.clicked.connect(_toggle)
        b_arc = QPushButton(" 归档（移出扫描）")
        b_arc.setIcon(_nav_icon_qicon("存档", THEME["text"], 15))
        b_arc.clicked.connect(_archive)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(dlg.accept)
        row.addWidget(b_tog)
        row.addWidget(b_arc)
        row.addStretch(1)
        row.addWidget(b_close)
        v.addLayout(row)
        dlg.exec()

    def _wipe_memory(self):
        """清空本项目的标的记忆 / 否决名单 / 教训本。"""
        p = self._cur_project()
        if not p:
            self._surface("先选一个项目。")
            return
        raw = p.get("locked_target")
        lt = (raw.get("text", "") if isinstance(raw, dict) else str(raw or "")).strip()
        n_dead = len(p.get("dead_directions") or [])
        box = QMessageBox(self)
        box.setWindowTitle("🧹 清空本项目的记忆")
        box.setText("要清掉哪一项？（换任务跑偏时，先清「锁定标的」）")
        box.setInformativeText(
            f"当前：🔒 锁定标的＝{lt or '（无）'}\n"
            f"　　　🚫 否决黑名单＝{n_dead} 项\n"
            f"　　　📓 项目教训本＝随项目\n\n"
            "否决黑名单一般不用清（打死的方向到哪都别提）。")
        b_t = box.addButton("清 锁定标的", QMessageBox.AcceptRole)
        b_l = box.addButton("清 教训本", QMessageBox.AcceptRole)
        b_d = box.addButton("清 否决名单", QMessageBox.DestructiveRole)
        b_a = box.addButton("全部清空", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        what = None
        if clicked is b_t:
            what = "target"
        elif clicked is b_l:
            what = "lessons"
        elif clicked is b_d:
            what = "dead"
        elif clicked is b_a:
            what = "all"
        if not what:
            return
        did = legion.clear_target_memory(p.get("id", ""), what)
        self._refresh_projects()
        self._refresh_head()
        # v4.210.0：原来标题**写死**「已清空」—— 可 `did` 为空恰恰表示
        # **一个都没清**，标题和正文自相矛盾（对话框级别的"文案说谎"，与 P2-2 同类）。
        # 标题跟着 did 走；「没有可清的内容」保留原句式（DESIGN §13.5：
        # "可清的内容"不是用户要补的东西，属状态说明，不该说"还没有"）。
        _notice("已清空" if did else "无需清空",
                kind="success" if did else "info",
                detail=(did or "没有可清的内容")[:180])

    # ---- 项目增删改 ----
    def _add_project(self):
        dlg = ProjectEditor(None, self)
        if dlg.exec() != QDialog.Accepted:
            return
        d = dlg.get_data()
        p = legion.new_project(name=d["name"], emoji=d["emoji"],
                               description=d["description"], category=d["category"])
        self.data.setdefault("projects", []).append(p)
        _ui_save_legion(self.data)
        self._refresh_projects(select_id=p["id"])

    def _auto_team(self):
        """🧙 让项目经理按需求自动组队（v4.123）。

        没项目就先建一个空的；应用后覆盖该项目的波次编排。
        """
        p = self._cur_project()
        created = False
        if not p:
            p = legion.new_project(name="新军团", emoji="🧙")
            self.data.setdefault("projects", []).append(p)
            created = True
        dlg = TeamBuildDialog(self.mw, p, self.data.get("role_library") or [],
                              self.data, self)
        if dlg.exec() != QDialog.Accepted:
            # 只为组队而建的空项目，取消了就撤掉，不留垃圾
            if created:
                self.data["projects"] = [
                    x for x in self.data.get("projects", []) if x is not p]
            return
        _ui_save_legion(self.data)
        self._refresh_projects(select_id=p.get("id"))
        self._rebuild_waves()

    def _edit_project(self):
        p = self._cur_project()
        if not p:
            self._surface("先选一个项目。")
            return
        dlg = ProjectEditor(p, self)
        if dlg.exec() != QDialog.Accepted:
            return
        p.update(dlg.get_data())
        _ui_save_legion(self.data)
        self._refresh_projects(select_id=p["id"])

    def _dup_project(self):
        p = self._cur_project()
        if not p:
            self._surface("先选一个项目。")
            return
        np = copy.deepcopy(p)
        np["id"] = str(__import__("uuid").uuid4())
        np["name"] = p.get("name", "") + " 副本"
        self.data.setdefault("projects", []).append(np)
        _ui_save_legion(self.data)
        self._refresh_projects(select_id=np["id"])

    def _del_project(self):
        p = self._cur_project()
        if not p:
            return
        pid = p.get("id", "")
        # v4.137 病根修复：过去这里只删数据、不停 worker，于是造出「僵尸任务」——
        # 它继续烧 API、继续写产出；而 _run_legion 用 isRunning() 守卫，
        # 把整个军团的启动入口锁死；终止按钮又只存在于 human 模式的授权弹窗里，
        # 波内执行时没有任何出口 —— 三者叠加＝删了团队却停不下来、新团队也跑不了。
        if self._worker_running(pid):
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("该项目正在执行")
            box.setText(
                f"「{p.get('name', '')}」的军团正在执行中。\n\n"
                "只删配置不会让它停下 —— 它会在后台继续烧 API、继续写产出，\n"
                "而且会挡住其它项目启动。\n\n"
                "你要：")
            b_kill = box.addButton("⛔ 立即停止并删除（推荐）", QMessageBox.AcceptRole)
            b_keep = box.addButton("照删，让它在后台跑完", QMessageBox.DestructiveRole)
            b_cancel = box.addButton("取消", QMessageBox.RejectRole)
            box.setDefaultButton(b_cancel)   # 破坏性操作，默认停在「取消」
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_cancel or clicked is None:
                return
            if clicked is b_kill:
                self._detach_worker()
                # 信号已断开，不会再有 finished 回调来复位按钮，这里手动复位
                self._set_running_ui(False)
                self.log_view.append(
                    "\n⛔ 已向正在执行的军团发出停止指令（跑完当前这一步就收尾）。\n")
        r = QMessageBox.question(
            self, "删除项目",
            f"确定删除「{p.get('name', '')}」？该项目的团队配置会一起删掉（角色库不受影响）。")
        if r != QMessageBox.Yes:
            return
        self.data["projects"] = [x for x in self.data.get("projects", [])
                                 if x.get("id") != p.get("id")]
        self.cur_project_id = None
        _ui_save_legion(self.data)
        self._refresh_projects()

    # ---- 波次编排 ----
    def _rebuild_waves(self):
        self._clear_layout(self.waves_lay)
        p = self._cur_project()
        if not p:
            self.waves_lay.addWidget(QLabel("左侧选一个项目，或点「+ 添加团队」新建。"))
            return

        # ---- 调度与授权（v4.123：宪法第二章 —— 授权权在你手里，PM 只有建议权）----
        gate_box = QGroupBox("调度与授权")
        gv = QVBoxLayout(gate_box)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("模式"))
        mode_combo = _NoWheelCombo()
        mode_combo.addItem("关闭（一路跑完，不验收）", "off")
        mode_combo.addItem("顾问模式（PM 出建议，按建议走）", "advisory")
        mode_combo.addItem("人手把关（每波暂停等你批准）", "human")
        mode_combo.setToolTip(
            "宪法第二章：重要节点必须你授权，项目经理**没有放行权**，只有建议权。\n"
            "· 关闭：不要调度验收，一口气跑完（最省）。\n"
            "· 顾问模式：PM 出《执行计划》并逐波验收，按它的建议执行（老行为）。\n"
            "· 人手把关（推荐）：每波跑完弹窗问你 —— 放行 / 打回重做 / 终止。\n"
            "  等你点头才继续；超时按**不授权**处理，停在原地并保留产出。")
        cur_mode = (p.get("gate_mode")
                    or ("advisory" if p.get("gate_enabled") else "off"))
        mode_combo.setCurrentIndex(max(0, mode_combo.findData(cur_mode)))
        row1.addWidget(mode_combo)

        row1.addWidget(QLabel("重跑上限"))
        gate_spin = QSpinBox()
        gate_spin.setRange(0, 3)
        gate_spin.setSuffix(" 次")
        gate_spin.setFixedWidth(90)
        try:
            gate_spin.setValue(max(0, int(p.get("gate_max_retry") or 0)))
        except (TypeError, ValueError):
            gate_spin.setValue(1)
        gate_spin.setToolTip("顾问模式下 FAIL 最多自动重跑几次；用尽则标红放行。\n"
                             "人手把关模式下以你的决定为准。")
        row1.addWidget(gate_spin)
        row1.addStretch(1)
        gv.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("自动放行：同类批准满"))
        ap_spin = QSpinBox()
        ap_spin.setRange(0, 9)
        ap_spin.setFixedWidth(60)
        try:
            ap_spin.setValue(max(0, int(p.get("auto_pass_after") or 0)))
        except (TypeError, ValueError):
            ap_spin.setValue(0)
        ap_spin.setToolTip(
            "0 = **永不自动放行**（默认，最合宪）：每波都弹窗问你。\n"
            "设成 N：同一波次+同一批成员+同一任务（指纹相同）你亲手批准满 N 次后，\n"
            "第 N+1 次起可在围栏内自动放行 —— 换人/换波次/换任务，指纹立刻变，\n"
            "必须重新回到人手。")
        row2.addWidget(ap_spin)
        row2.addWidget(QLabel("次后自动放行，最多"))
        ap_max = QSpinBox()
        ap_max.setRange(0, 99)
        ap_max.setFixedWidth(60)
        try:
            ap_max.setValue(max(0, int(p.get("auto_pass_max") or 3)))
        except (TypeError, ValueError):
            ap_max.setValue(3)
        ap_max.setToolTip("自动放行累计上限，用尽即收回人手（次数围栏）。")
        row2.addWidget(ap_max)
        row2.addWidget(QLabel("次"))

        b_revoke = QPushButton(" 收回全部信任")
        b_revoke.setIcon(_nav_icon_qicon("收回", THEME["text"], 15))
        b_revoke.setToolTip(
            "一键清空所有「同类自动放行」的累积信任（并记进审计日志）。\n"
            "发现 PM 放错一次，点这里立刻收回 —— 信任是累积的，也必须可撤销。")
        b_revoke.clicked.connect(self._on_revoke_trust)
        row2.addWidget(b_revoke)

        b_auth = QPushButton(" 授权记录")
        b_auth.setIcon(_nav_icon_qicon("搜索", THEME["text"], 15))
        b_auth.setToolTip("查看每一次放行是谁批的（你 / 围栏自动 / 超时未授权）以及依据。")
        b_auth.clicked.connect(self._on_view_auth)
        row2.addWidget(b_auth)
        row2.addStretch(1)
        gv.addLayout(row2)

        # 先 setCurrentIndex/setValue 再 connect：避免重建 UI 时触发一次无谓的写盘
        # v4.149.0：currentIndexChanged → activated —— 授权模式只认「用户真选」，
        # 键盘上下/程序化改动都不再落盘（原写法会把「滚过/划过」当成「改配置」）。
        mode_combo.activated.connect(
            lambda _i: self._on_gate_changed(mode=mode_combo.currentData()))
        gate_spin.valueChanged.connect(
            lambda v: self._on_gate_changed(retry=int(v)))
        ap_spin.valueChanged.connect(
            lambda v: self._on_gate_changed(auto_after=int(v)))
        ap_max.valueChanged.connect(
            lambda v: self._on_gate_changed(auto_max=int(v)))
        self.waves_lay.addWidget(gate_box)

        waves = p.get("waves") or []
        for wi, wave in enumerate(waves):
            box = QGroupBox(f"第 {wi + 1} 波 · 波内并行")
            bl = QVBoxLayout(box)
            members = wave.get("members") or []
            if not members:
                # v4.208.0：接empty_state 完整形态（DESIGN §12.5 波次 3）。
                # 为什么这处该接、而 #2 长期记忆那处不该接：
                # 这里整个 GroupBox 就是"本波成员"这块区域，区域是空的；
                # #2 那个QTextEdit 框本身是内容容器（记忆浏览器），空的时候框也必须在。
                # **不给行动按钮**：下方 2798 行已存在「+ 添加成员」真实按钮，
                # 再给一个就是重复入口。
                bl.addWidget(empty_state(
                    "本波还没有成员",
                    hint="点下面「+ 添加成员」给他派活。",
                    icon="军团"))
            for mi, m in enumerate(members):
                row = QHBoxLayout()
                name_l = QLabel(f"{m.get('emoji', '')} {m.get('name', '')}".strip())
                name_l.setFixedWidth(140)
                tools = m.get("tools") or []
                skills = m.get("skills") or []
                archived = m.get("archived_skills") or []
                # 工具 + 技能 + 已下架 三段拼接展示（v4.121.4 加已下架段）
                tool_txt = ("工具：" + "、".join(tools)) if tools else "不用工具 · 纯输出"
                skill_txt = ""
                if skills:
                    names = [self._resolve_skill_name(s) for s in skills]
                    skill_txt = " | 技能：" + "、".join(n for n in names if n)
                if archived:
                    # _resolve_skill_name 对不存在的 slug 会前缀 ⚠，正好做视觉提示
                    names = [self._resolve_skill_name(s) for s in archived]
                    skill_txt += " | 已下架：" + "、".join(n for n in names if n)
                info_l = QLabel(tool_txt + skill_txt)
                info_l.setStyleSheet("color:#777;")
                info_l.setWordWrap(True)
                row.addWidget(name_l)
                row.addWidget(info_l, 1)

                # v4.252.0：↑↓ 两个按钮收敛成「移动▾」菜单——上移/下移一格，
                # 或直接「移到第 N 波」跨波（不再连点 N 次 + 滚屏确认）。
                b_move = QPushButton("移动▾")
                b_move.setFixedWidth(66)
                b_move.setToolTip("上移/下移一格，或直接跨波移到指定波次")
                move_menu = QMenu(b_move)
                act_up = move_menu.addAction("↑ 上移（越过波首并入上一波）")
                act_up.triggered.connect(
                    lambda _c=False, w=wi, i=mi: self._move_member(w, i, -1))
                act_dn = move_menu.addAction("↓ 下移（越过波尾并入下一波）")
                act_dn.triggered.connect(
                    lambda _c=False, w=wi, i=mi: self._move_member(w, i, 1))
                move_menu.addSeparator()
                for tw in range(len(waves)):
                    if tw == wi:
                        continue
                    act = move_menu.addAction(f"移到 第 {tw + 1} 波")
                    act.triggered.connect(
                        lambda _c=False, w=wi, i=mi, t=tw: self._move_member_to(w, i, t))
                b_move.setMenu(move_menu)
                b_ed = QPushButton("编辑")
                b_ed.clicked.connect(
                    lambda _c=False, w=wi, i=mi: self._edit_member(w, i))
                b_rm = QPushButton("移除")
                b_rm.clicked.connect(
                    lambda _c=False, w=wi, i=mi: self._del_member(w, i))
                for b in (b_move, b_ed, b_rm):
                    row.addWidget(b)
                bl.addLayout(row)

            brow = QHBoxLayout()
            b_add = QPushButton("+ 添加成员")
            b_add.clicked.connect(lambda _c=False, w=wi: self._add_member(w))
            b_delw = QPushButton("删除本波")
            b_delw.clicked.connect(lambda _c=False, w=wi: self._del_wave(w))
            brow.addWidget(b_add)
            brow.addWidget(b_delw)
            brow.addStretch(1)
            bl.addLayout(brow)
            self.waves_lay.addWidget(box)

        # v4.210.0（BUG 审核 P2-3）：新建项目默认带 1 个空波（`waves=[{"members": []}]`），
        # 所以"一个波都没有"只在**用户把最后一波删掉**后出现 —— 此时上面的 for
        # 循环一次都不执行，整个波次区只剩 addStretch，看起来像"加载失败"。
        # 补空态（不重复给按钮：真正的「+ 添加波次」在面板顶部，一直可见）。
        if not waves:
            self.waves_lay.addWidget(empty_state(
                "还没有波次",
                hint="点上方「+ 添加波次」开始组队。",
                icon="军团"))

        self.waves_lay.addStretch(1)

    def _on_gate_changed(self, enabled=None, retry=None, mode=None,
                         auto_after=None, auto_max=None):
        """「调度与授权」设置变更（v4.123）。未传的项（None）表示不改。

        改完重建波次区让控件可用性跟随状态。
        （rebuild 里 setCurrentIndex/setValue 都在 connect 之前，不会递归触发本方法。）
        """
        p = self._cur_project()
        if not p:
            return
        if mode is not None:
            p["gate_mode"] = str(mode)
            # 与旧字段保持同步：非 off 即启用闸门
            p["gate_enabled"] = (str(mode) != "off")
            if str(mode) != "off" and not legion.pm_role(self.data):
                _notice("还没有项目经理", kind="warn",
                        detail="调度验收不会生效。重启会补上预置角色，或到角色库新建同名角色。")
        if enabled is not None:
            p["gate_enabled"] = bool(enabled)
        if retry is not None:
            try:
                p["gate_max_retry"] = max(0, int(retry))
            except (TypeError, ValueError):
                pass
        if auto_after is not None:
            try:
                p["auto_pass_after"] = max(0, int(auto_after))
            except (TypeError, ValueError):
                pass
        if auto_max is not None:
            try:
                p["auto_pass_max"] = max(0, int(auto_max))
            except (TypeError, ValueError):
                pass
        _ui_save_legion(self.data)
        # v4.124.1 修复：不再在 valueChanged 派发栈上同步重建（会销毁 sender），
        # 推到下一轮事件循环，并防抖（用户连续点箭头/输入时只重建一次）。
        self._schedule_waves_rebuild()

    def _schedule_waves_rebuild(self):
        """延迟重建波次区，避免在控件的 valueChanged 派发栈上销毁 sender。"""
        if self._gate_rebuild_pending:
            return
        self._gate_rebuild_pending = True
        QTimer.singleShot(0, self._do_waves_rebuild)

    def _do_waves_rebuild(self):
        self._gate_rebuild_pending = False
        try:
            self._rebuild_waves()
        except Exception as e:
            log.warning("重建波次失败: %s", e)

    # ---- 授权：一键收回信任 / 查看审计 ----
    def _on_revoke_trust(self):
        n = legion.revoke_trust()
        _notice("已收回信任", kind="success",
                detail="清了 %s 条自动放行。之后每波都要你再批。" % n)

    def _on_view_auth(self):
        recs = legion.read_auth(60)
        if not recs:
            _notice("还没有授权记录", kind="info",
                    detail="跑一次带验收的军团后这里就有。")
            return
        by_txt = {"user": "👤 你批的", "auto": "🔓 围栏自动", "timeout": "⏱ 超时未授权",
                  "advisory": "📋 顾问模式（按建议执行，非授权）"}
        lines = []
        for r in recs:
            lines.append(
                f"{r.get('time','')} · {r.get('project_name','')} 第{r.get('wave')}波 · "
                f"{by_txt.get(r.get('by'), r.get('by'))}\n"
                f"   决策：{r.get('decision')} ｜ PM 建议：{r.get('pm_verdict') or '-'}\n"
                f"   依据：{r.get('reason') or '-'}（指纹 {r.get('fingerprint')}）")
        dlg = QDialog(self)
        dlg.setWindowTitle("授权审计记录（最近 %d 条）" % len(recs))
        _fit_dlg(dlg, 720, 480)
        lay = QVBoxLayout(dlg)
        tv = QTextEdit()
        tv.setReadOnly(True)
        tv.setPlainText("\n\n".join(lines))
        lay.addWidget(tv)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def _add_wave(self):
        p = self._cur_project()
        if not p:
            self._surface("先选一个项目。")
            return
        p.setdefault("waves", []).append(legion.new_wave())
        _ui_save_legion(self.data)
        self._rebuild_waves()
        self._refresh_head()

    def _del_wave(self, wi):
        p = self._cur_project()
        if not p:
            return
        waves = p.get("waves") or []
        if not (0 <= wi < len(waves)):
            return
        if (waves[wi].get("members") or []):
            r = QMessageBox.question(self, "删除波次",
                                     f"第 {wi + 1} 波还有成员，确定连人一起删？")
            if r != QMessageBox.Yes:
                return
        waves.pop(wi)
        if not waves:
            waves.append(legion.new_wave())
        _ui_save_legion(self.data)
        self._rebuild_waves()
        self._refresh_head()

    def _add_member(self, wi):
        p = self._cur_project()
        if not p:
            return
        # v4.251.0 修复：波次越界守卫（与 _edit_member/_del_member 对齐）。
        # 此前这里直接 p["waves"][wi]，渲染后项目/波次被删的竞态下会 KeyError 崩。
        if not (0 <= wi < len(p.get("waves") or [])):
            return
        picker = RolePicker(self.data.get("role_library", []), self)
        if picker.exec() != QDialog.Accepted:
            return
        pid = picker.picked_id()
        if pid == "__new__":
            role = legion.new_role()
        else:
            src = legion.find_role(self.data, pid)
            role = copy.deepcopy(src) if src else legion.new_role()
        dlg = RoleEditor(role, self)
        if dlg.exec() != QDialog.Accepted:
            return
        role = dlg.get_role()
        # 宪法第二章配套：调度器不当运动员 —— 项目经理不占波次执行位
        if legion.is_pm_role(role):
            _notice("项目经理不进波次", kind="info",
                    detail="它跨波调度和验收。开启调度后会自动参加，不占成员位。")
            return
        p["waves"][wi].setdefault("members", []).append(role)
        _ui_save_legion(self.data)
        self._rebuild_waves()
        self._refresh_head()

    def _edit_member(self, wi, mi):
        p = self._cur_project()
        if not p:
            return
        try:
            role = p["waves"][wi]["members"][mi]
        except (IndexError, KeyError):
            return
        dlg = RoleEditor(role, self)
        if dlg.exec() != QDialog.Accepted:
            return
        p["waves"][wi]["members"][mi] = dlg.get_role()
        _ui_save_legion(self.data)
        self._rebuild_waves()

    def _del_member(self, wi, mi):
        p = self._cur_project()
        if not p:
            return
        try:
            name = p["waves"][wi]["members"][mi].get("name", "该成员")
        except (IndexError, KeyError):
            return
        r = QMessageBox.question(self, "移除成员", f"把「{name}」移出本项目？")
        if r != QMessageBox.Yes:
            return
        p["waves"][wi]["members"].pop(mi)
        _ui_save_legion(self.data)
        self._rebuild_waves()
        self._refresh_head()

    def _move_member(self, wi, mi, d):
        """上/下移。同波内换位；越过边界则并入相邻波次。"""
        p = self._cur_project()
        if not p:
            return
        waves = p.get("waves") or []
        if not (0 <= wi < len(waves)):
            return
        members = waves[wi].get("members") or []
        if not (0 <= mi < len(members)):
            return

        member = members.pop(mi)
        tw, ti = wi, mi + d
        if ti < 0:
            tw, ti = wi - 1, None          # 并入上一波末尾
        elif ti > len(members):
            tw, ti = wi + 1, 0             # 并入下一波开头

        if not (0 <= tw < len(waves)):
            members.insert(mi, member)     # 越界，还原
            return
        if ti is None:
            waves[tw].setdefault("members", []).append(member)
        else:
            waves[tw].setdefault("members", []).insert(ti, member)

        _ui_save_legion(self.data)
        self._rebuild_waves()
        self._refresh_head()

    def _move_member_to(self, wi, mi, target_wi):
        """v4.252.0：把 (wi, mi) 的成员直接移到 target_wi 末尾（跨波一步到位）。

        相比 _move_member 的「一格一格挪」，这条是「移到第 N 波」菜单的直达路径，
        治「跨 3 波要连点 3 次还要滚屏确认」。
        """
        p = self._cur_project()
        if not p:
            return
        waves = p.get("waves") or []
        if not (0 <= wi < len(waves)) or not (0 <= target_wi < len(waves)):
            return
        if wi == target_wi:
            return
        members = waves[wi].get("members") or []
        if not (0 <= mi < len(members)):
            return
        member = members.pop(mi)
        waves[target_wi].setdefault("members", []).append(member)
        _ui_save_legion(self.data)
        self._rebuild_waves()
        self._refresh_head()

    # ---- 执行 ----
    # v4.137：worker 的生命周期以前散在三处各管一半 —— 启动处只管置位、
    # _on_finished 只管复位、删除项目处压根不管。于是「删了团队还在跑、
    # 而且停不下来、新团队也跑不了」。下面四个小工具把它收拢成一处。

    def _set_running_ui(self, running: bool):
        """统一维护执行态的三个控件：启动按钮 / 停止按钮 / 联系项目经理。

        以前只有 _on_finished 会复位；一旦那条路没走到（worker 被 detach，
        或项目被删导致信号断开），按钮就永远卡在「执行中…」，谁也点不动。
        """
        self.run_btn.setEnabled(not running)
        self.run_btn.setText("执行中…" if running else "▶ 启动军团")
        if hasattr(self, "stop_btn"):
            self.stop_btn.setVisible(running)
            self.stop_btn.setEnabled(True)
            self.stop_btn.setText(" 停止")
        # 对话页那颗同步显隐（两页共用一个 worker，停的入口也该有两处）
        _cp = getattr(self, "chat_panel", None)
        if _cp is not None and hasattr(_cp, "stop_btn"):
            _cp.stop_btn.setVisible(running)
            _cp.stop_btn.setEnabled(True)
        if hasattr(self, "pm_box"):
            self.pm_box.setEnabled(running)

    def _worker_running(self, pid="") -> bool:
        """当前有个在跑的 worker（传 pid 则进一步限定是它所属的项目）。"""
        if self.worker is None or not self.worker.isRunning():
            return False
        if pid and getattr(self, "_worker_pid", "") != pid:
            return False
        return True

    def _detach_worker(self):
        """切断与当前 worker 的一切联系：断信号 → 请求停止 → 丢弃引用。

        关键在「断信号」：worker 是合作式停止，调 abort 后线程不会立刻退出，
        它还会跑一小段；若不断开连接，它的 log/done/finished 会串进新任务的
        执行过程 —— 表现为新任务日志里混着旧日志，或者新任务还没跑完，
        按钮就被旧 worker 的 finished 提前解锁。
        """
        w = getattr(self, "worker", None)
        if w is None:
            return
        for _sig in ("log_line", "done", "finished", "auth_request", "replan_request"):
            _s = getattr(w, _sig, None)
            if _s is None:
                continue
            try:
                _s.disconnect()
            except Exception:
                pass
        try:
            w.abort()
        except Exception:
            pass
        self.worker = None
        self._worker_pid = ""
        # 审计修复 B1：abort 是合作式的，线程还会跑数十秒（当前 LLM 调用）。
        # 丢引用后 PySide6 会在 QThread 仍运行时析构 → qFatal 整进程崩溃。
        # 挂进 graveyard 持有到真正 finished 再释放（信号已断开，不会串进新任务）。
        pool = getattr(self, "_dead_workers", None)
        if pool is None:
            pool = self._dead_workers = []
        pool.append(w)
        try:
            w.finished.connect(lambda _w=w: pool.remove(_w) if _w in pool else None)
        except (RuntimeError, TypeError):
            pass

    # ---- v4.139 P2：对话里的技能指令（查缺口 / 去 GitHub 找 / 装）----
    def _skill_say(self, text):
        """把技能相关回复写进对话流（复用对话页的记录口）。"""
        cp = getattr(self, "chat_panel", None)
        if cp is None:
            return
        try:
            cp._record("系统", text)
        except Exception:
            pass

    def _skill_cmd(self, kind, arg):
        """对话页技能指令统一入口（由 LegionChatPanel.set_skill_helper 注入）。

        kind：list=查当前缺口；search=去 GitHub 找；install=装（序号 / owner/repo / 关键词）。
        「缺口 → 找 → 装」全程在对话里说完，不必等跑完弹窗、也不必点按钮。
        """
        if kind == "find":
            # v4.294.0：「找技能」= 按 PM 报的缺口名去找，而不是拿「技能」
            # 这个类别词去 GitHub 搜回一堆不相干的通用 skill 仓库。
            gaps = list(getattr(self, "_last_skill_gaps", None) or [])
            if not gaps:
                _meta = getattr(getattr(self, "worker", None), "last_meta", None) or {}
                gaps = [g for g in (_meta.get("skill_gaps") or [])
                        if isinstance(g, dict)]
            names = []
            for g in gaps[:5]:          # 最多 5 个，别一次烧光 GitHub 配额
                nm = str(g.get("name") or "").strip()
                if nm and nm not in names:
                    names.append(nm)
            if not names:
                self._skill_say("当前没有 PM 报的技能缺口，不用盲找。"
                                "要说具体名字，例如「去 GitHub 找 漫剧分镜节拍表」。")
                return
            self._skill_say("⏳ 按 PM 报的缺口名去 GitHub 找：%s …"
                            % "、".join(names))
            self._skill_find_worker = GHWorker("find", self, queries=names)
            self._skill_find_worker.done.connect(self._on_skill_find)
            self._skill_find_worker.start()
            return
        if kind == "list":
            meta = getattr(getattr(self, "worker", None), "last_meta", None) or {}
            gaps = meta.get("skill_gaps") or []
            res = meta.get("skill_candidates") or {}
            if not gaps:
                # v4.294.0：批准组建报的缺口留在会话里，军团没跑时也要能查到。
                # 旧版只认 worker.last_meta，于是「缺技能」在这时谎称没缺口。
                gaps = list(getattr(self, "_last_skill_gaps", None) or [])
            if not gaps:
                self._skill_say("当前没有 PM 报的技能缺口，也没检测到成员产出信号。"
                                "若你知道缺什么，说「去 GitHub 找 <关键词>」。")
                return
            if not res:
                # 没真去搜过就别用「已自动去 GitHub 找候选」那句谎话；
                # worker 跑批路径（res 非空）仍走原报告，不误伤引擎。
                names = [str(g.get("name") or "").strip() for g in gaps
                         if isinstance(g, dict) and str(g.get("name") or "").strip()]
                self._skill_say("🔧 PM 报的技能缺口（只列缺口，没联网搜）：%s\n"
                                "说「找技能」我就按这些名字去 GitHub 找（只搜不装）。"
                                % "、".join(names[:5]))
                return
            self._skill_say(legion.skill_candidates_report_text(gaps, res))
            return
        if kind == "search":
            q = (arg or "").strip()
            if not q:
                self._skill_say("要搜什么？说「去GitHub找 <关键词>」。")
                return
            self._skill_say("⏳ 正在去 GitHub 找「%s」…" % q)
            w = GHWorker("search", self, query=q)
            w.done.connect(lambda pl, err, _q=q: self._on_skill_search(pl, err, _q))
            w.start()
            return
        if kind == "install":
            a = (arg or "").strip()
            if a.isdigit():
                idx = int(a) - 1
                cands = getattr(self, "_last_skill_cands", None) or []
                if 0 <= idx < len(cands):
                    self._skill_install(cands[idx])
                else:
                    self._skill_say("没有第 %s 个候选 —— 先说「去GitHub找 <关键词>」，"
                                    "我再按序号装。" % a)
                return
            if "/" in a and " " not in a:
                self._skill_install({"full_name": a})
                return
            self._skill_say("「%s」不是序号也不是 owner/repo —— 我先搜，"
                            "你再按序号说「装第N个」。" % a)
            self._skill_cmd("search", a)
            return

    def _on_skill_search(self, payload, err, q):
        repos = payload or []
        self._last_skill_cands = repos
        if err:
            self._skill_say("❌ GitHub 搜索失败：%s" % err)
            return
        if not repos:
            self._skill_say("GitHub 没搜到「%s」相关仓库 —— 换个关键词再试。" % q)
            return
        lines = ["🔎 「%s」候选（搜到 %d 个）：" % (q, len(repos))]
        for i, r in enumerate(repos[:5]):
            lines.append("  %d) %s ★%s ｜ %s" % (
                i + 1, r.get("full_name", "?"), r.get("stars", 0),
                str(r.get("description") or "")[:60]))
        lines.append("说「装第N个」我就装（装前自动安全审计）。")
        self._skill_say("\n".join(lines))

    def _on_skill_find(self, payload, err):
        """v4.294.0：按缺口名批量搜的统一回调 —— 只搜不装。"""
        if err:
            self._skill_say("❌ 按缺口名找技能失败：%s" % err)
            return
        flat, text = legion.skill_gap_search_report(payload or {})
        self._last_skill_cands = flat
        self._skill_say(text)

    def _skill_install(self, repo):
        full = (repo or {}).get("full_name") or ""
        if not full:
            self._skill_say("这个候选没有仓库名，装不了。")
            return
        self._skill_say("⏳ 正在列 %s 里的 SKILL.md…" % full)
        w = GHWorker("list", self, repo=full, branch=(repo or {}).get("branch"))
        w.done.connect(lambda pl, err, _r=repo: self._on_skill_list(pl, err, _r))
        w.start()

    def _on_skill_list(self, files, err, repo):
        if err:
            self._skill_say("❌ 列文件失败：%s" % err)
            return
        files = files or []
        if not files:
            self._skill_say("这个仓库里没找到 SKILL.md。")
            return
        f = files[0]
        if len(files) > 1:
            self._skill_say("仓库里有 %d 个 SKILL.md，先装第一个「%s」"
                            "（想挑别的去主窗口「🔧 装技能」）。"
                            % (len(files), f.get("slug")))
        self._skill_say("⏳ 正在安装 %s（含内容级安全审计）…" % (f.get("slug") or ""))
        w = GHWorker("install", self, repo=(repo or {}).get("full_name"),
                     path=f.get("path"), branch=(repo or {}).get("branch"),
                     slug=f.get("slug"))
        w.done.connect(
            lambda pl, err, _s=f.get("slug"): self._on_skill_installed(pl, err, _s))
        w.start()

    def _on_skill_installed(self, payload, err, slug):
        if err:
            self._skill_say("❌ 安装失败：%s" % err)
            return
        p = payload or {}
        if p.get("ok"):
            self._skill_say("✅ 已装好技能「%s」——%s\n若要让某个角色用上，"
                            "在「编排」页把这个技能挂给它即可。"
                            % (slug, p.get("msg") or ""))
        else:
            self._skill_say("❌ 没装成：%s" % (p.get("msg") or "未知原因"))

    def _on_stop_clicked(self):
        """⛔ 停止：向 worker 发出合作式停止指令（保留已产出、可续跑）。

        v4.137 新增：此前「终止军团」只存在于 human 模式的授权弹窗里，
        波内执行阶段（最耗时、也正是最想停的时候）界面上没有任何出口。
        """
        if not self._worker_running():
            self._set_running_ui(False)
            return
        r = QMessageBox.question(
            self, "停止军团",
            "向军团发出停止指令：\n"
            "  • 它会跑完正在进行的这一步再收尾，不拦腰砍断成员调用\n"
            "  • 已产出的东西都保留，可以续跑\n\n"
            "确定停止？")
        if r != QMessageBox.Yes:
            return
        self.worker.abort()
        self.stop_btn.setEnabled(False)
        self.stop_btn.setText("停止中…")
        _cp = getattr(self, "chat_panel", None)
        if _cp is not None and hasattr(_cp, "stop_btn"):
            _cp.stop_btn.setEnabled(False)
        self.log_view.append(
            "\n⛔ 停止指令已发出 —— 当前这一步跑完就收尾，产出不会丢。\n")

    def _ask_kill_zombie(self) -> bool:
        """僵尸任务：worker 还在跑，但它所属的项目已经被删了。

        过去这里只会弹「等它跑完」——可项目都没了，它跑完也只是堆垃圾，
        产出还没地方挂；同时它占着执行名额，别的项目一律启动不了。
        返回 True 表示已清理干净、可以继续启动新的。
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("上一个军团已无处安放")
        box.setText(
            "检测到还在执行的军团，它所属的项目已经被删除了（僵尸任务）。\n\n"
            "它会继续烧 API、继续写产出，产出也没地方挂；\n"
            "同时它还占着执行名额，别的项目一律启动不了。\n\n"
            "你要：")
        b_kill = box.addButton("⛔ 终止它，然后启动这次的", QMessageBox.AcceptRole)
        b_wait = box.addButton("算了，等它自己跑完", QMessageBox.RejectRole)
        box.setDefaultButton(b_kill)
        box.exec()
        if box.clickedButton() is not b_kill:
            return False
        self._detach_worker()
        self._set_running_ui(False)
        self.log_view.append(
            "\n🧹 已终止僵尸任务（项目被删导致的残留执行），现在可以重新开始了。\n")
        return True

    # ---- v4.146：任务模板（反复任务一键加载）----
    def _open_task_templates(self):
        """任务模板管理：保存当前任务为模板 / 套用 / 删除。

        模板存 ~/Documents/小臭玩AI/task_templates.json（legion.save_task_template /
        load_task_template / save_all_task_templates）。套用把 task_hint 填进任务输入框，
        开工前能力审计据此跑；建议角色从当前项目团队抽样记录。
        """
        dlg = QDialog(self)
        dlg.setWindowTitle("任务模板")
        _fit_dlg(dlg, 420, 380)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("已存模板（套用 = 把任务提示填进输入框）："))
        lst = QListWidget()
        tpls = legion.load_task_template() or {}
        for nm in sorted(tpls.keys()):
            lst.addItem(nm)
        lay.addWidget(lst, 1)
        row = QHBoxLayout()
        b_apply = QPushButton("套用")
        b_save = QPushButton("存当前任务为模板")
        b_del = QPushButton("删除")
        row.addWidget(b_apply)
        row.addWidget(b_save)
        row.addWidget(b_del)
        lay.addLayout(row)
        tpl_hint = QLabel("")
        tpl_hint.setWordWrap(True)
        tpl_hint.setStyleSheet("color:%s;" % THEME["danger"])
        lay.addWidget(tpl_hint)

        def _project_roles():
            if not self.cur_project_id:
                return []
            for p in (self.data.get("projects") or []):
                if isinstance(p, dict) and p.get("id") == self.cur_project_id:
                    out = []
                    for w in (p.get("waves") or []):
                        for m in (w.get("members") or []):
                            if isinstance(m, dict) and m.get("name"):
                                out.append(m["name"])
                    return out[:12]
            return []

        def _apply():
            it = lst.currentItem()
            if not it:
                tpl_hint.setText("先选中一个模板。")
                return
            tpl = tpls.get(it.text()) or {}
            hint = tpl.get("task_hint") or ""
            if hint:
                self.task_edit.setText(hint)
            _more = []
            if tpl.get("must_roles"):
                _more.append("建议角色：" + "、".join(tpl["must_roles"]))
            if tpl.get("must_capabilities"):
                _more.append("建议能力：" + "、".join(tpl["must_capabilities"]))
            if _more:
                self.log_view.append("📋 套用模板「%s」\n  %s"
                                     % (it.text(), "\n  ".join(_more)))
            dlg.accept()

        def _save():
            nm, ok = QInputDialog.getText(dlg, "存为模板", "模板名（如 toutiao_爆文）：")
            nm = (nm or "").strip()
            if not ok or not nm:
                return
            tpl = {
                "task_hint": self.task_edit.text().strip(),
                "must_roles": _project_roles(),
                "must_capabilities": [],
            }
            legion.save_task_template(nm, tpl)
            tpls[nm] = tpl
            lst.addItem(nm)
            self.log_view.append("📋 已存模板「%s」" % nm)

        def _del():
            it = lst.currentItem()
            if not it:
                return
            nm = it.text()
            allt = legion.load_task_template() or {}
            if nm not in allt:
                return
            del allt[nm]
            legion.save_all_task_templates(allt)
            lst.takeItem(lst.row(it))
            self.log_view.append("📋 已删模板「%s」" % nm)

        b_apply.clicked.connect(_apply)
        b_save.clicked.connect(_save)
        b_del.clicked.connect(_del)
        dlg.exec()

    def _run_legion(self):
        """点 ▶ 启动军团 按钮：默认走"从头重跑"模式。

        v4.124.6：若 self._pending_resume == "resume"（_on_resume_clicked 设置），
        则传 resume_from / ckpt_run_id 给 LegionWorker → 跳到 ckpt 之后的波次。
        """
        p = self._cur_project()
        if not p:
            self._surface("先在左侧选一个项目。")
            return
        task = self.task_edit.text().strip()
        # v4.124.8 修复：续跑模式下任务框可能为空（用户中断后没重新填），
        # 从 checkpoint 复用原任务兜底，别让「缺任务」拦住续跑。
        if not task and self._pending_resume == "resume":
            ck = legion.load_checkpoint(p.get("id", ""))
            if ck and (ck.get("task") or "").strip():
                task = ck["task"].strip()
                self.task_edit.setText(task)
        if not task:
            self._surface("给军团下个任务再启动。")
            return
        if not legion.wave_members(p):
            self._surface("这个项目还没有成员，先给波次里加人。")
            return
        if self.worker is not None and self.worker.isRunning():
            # v4.137：分两种情况。项目还在 → 维持「等它跑完」（现在多了 ⛔ 停止 可选）；
            # 项目已经被删了 → 僵尸任务，必须给「终止它再开跑」的活路，
            # 否则整个军团从此永久卡在「执行中…」，谁也救不回来。
            _wpid = getattr(self, "_worker_pid", "")
            # 认不出归属（_wpid 为空）时按「还在」处理 —— 宁可让人多等一会儿、
            # 或自己点 ⛔ 停止，也不误伤正在跑的正事。
            _still_exists = (not _wpid) or any(
                x.get("id") == _wpid for x in self.data.get("projects", []))
            if _still_exists:
                _notice("军团还在跑", kind="warn",
                        detail="等它跑完，或点「停止」让它先收尾。")
                return
            if not self._ask_kill_zombie():
                return

        self.log_view.clear()
        self._set_running_ui(True)
        # 传 self.data：让验收用上用户在角色库里定制过的「项目经理」
        # v4.124.6：续跑模式 → 带 resume_from + ckpt_run_id
        kwargs = {"legion_data": self.data}
        if self._pending_resume == "resume":
            ck = legion.has_checkpoint(p["id"])
            if ck and not ck.get("corrupt"):
                kwargs["resume_from"] = ck.get("last_completed_wave", 0) + 1
                kwargs["ckpt_run_id"] = ck.get("run_id", "")
            elif ck:
                # v4.125 M-03：存档损坏——明示后全新开跑，不静默跳波
                self._on_log("⚠️ 检测到损坏的存档：无法续跑，本次从第 1 波全新开始"
                             "（旧产出仍在运行记录与报告中）。\n")
        self.worker = LegionWorker(self.mw, p, task, **kwargs)
        self._worker_pid = p.get("id", "")   # v4.137：认得出跑的是哪个项目
        self.worker.log_line.connect(self._on_log)
        self.worker.log_line.connect(self.chat_panel.on_log)   # v4.135.0 对话页同步
        self.worker.done.connect(self._on_done)
        self.worker.done.connect(self.chat_panel.on_done)       # v4.135.0 成果进对话流
        self.worker.finished.connect(self._on_finished)
        # 宪法第二章：人手授权闸门（PM 只有建议权，批不批在这里由你定）
        self.worker.auth_request.connect(self._on_auth_request)
        # v4.124.8：PM 判定「需重走流程」时的拍板弹窗
        self.worker.replan_request.connect(self._on_replan_request)
        self.worker.replan_request.connect(self.chat_panel.on_replan)  # v4.135.0 对话页同步
        # v4.183.0：任务板状态广播 → 状态条实时刷新
        self.worker.board_update.connect(self.status_strip.on_board)
        # v4.292.0：同一广播再接进对话时间线，给成员一个发言身份。
        # 直连 5 参槽，不用 lambda（避免引用生命周期坑）；信号已由 Qt
        # 跨线程排队到主线程，两个槽按 connect 顺序执行。
        self.worker.board_update.connect(self.chat_panel.on_member_status)
        self.status_strip.reset()
        try:
            _waves = legion.wave_members(p)
            self.status_strip.set_total_waves(len(_waves))
        except Exception:
            pass
        self.worker.start()
        # v4.124.8：启用「联系项目经理」（仅验收开启、有 PM 时才有意义）
        gate_mode = (p.get("gate_mode") or "").strip()
        if not gate_mode:
            gate_mode = "advisory" if p.get("gate_enabled") else "off"
        self.pm_box.setEnabled(gate_mode != "off")
        # 续跑模式用完即清
        self._pending_resume = None

    def _on_resume_clicked(self):
        """v4.124.6：点 ⏵ 续跑 按钮 → 弹「续/重/取」让大哥选。

        默认选中「从头重跑」防误点（毕竟点错了整个项目从头跑，最贵）；
        选「从上次续跑」会设 _pending_resume="resume"，下一次点 ▶ 启动军团 即走续跑路径；
        选「取消」则什么都不做。
        """
        p = self._cur_project()
        if not p:
            return
        ck = legion.has_checkpoint(p.get("id", ""))
        if not ck:
            # v4.210.0（BUG 审核 P2-1）：句式对齐 §13.2 口径一「还没有X」。
            # checkpoint 是**跑出来的**，用"还没有"才对（暗示跑完就有）；
            # 正文补了下一步，两段用句号断开（口径二）。
            _notice("还没有存档", kind="info",
                    detail="先跑一轮，跑完会自动存档。")
            return
        if ck.get("corrupt"):
            _notice("存档损坏，没法续跑", kind="warn",
                    detail="旧产出还在报告里。重新开跑会从第 1 波开始。")
            return
        # 自定义 QMessageBox 让默认按钮 = "从头重跑"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("续跑 vs 从头重跑")
        box.setText(
            f"项目「{p.get('name', '')}」有存档：\n"
            f"  • 已完成：{ck.get('last_completed_wave', 0)+1} 波\n"
            f"  • 中断时间：{ck.get('saved_at_human', '')}\n"
            f"  • run_id：{ck.get('run_id', '')[:12]}…\n\n"
            "你要：")
        btn_resume = box.addButton("⏵ 从上次续跑", QMessageBox.AcceptRole)
        btn_rescratch = box.addButton("🔄 从头重跑（推荐默认）", QMessageBox.DestructiveRole)
        btn_cancel = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(btn_rescratch)   # 默认选中「重跑」防误点
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_resume:
            self._pending_resume = "resume"
            # v4.124.8 修复：续跑自动复用存档里的任务，否则任务框空着、
            # 点「▶ 启动军团」会被 _run_legion 的「缺任务」检查拦住。
            if not self.task_edit.text().strip():
                full = legion.load_checkpoint(p.get("id", ""))
                if full and (full.get("task") or "").strip():
                    self.task_edit.setText(full["task"].strip())
            self._log_line("📌 已选「从上次续跑」——点「▶ 启动军团」即从第 "
                           f"{ck.get('last_completed_wave', 0)+2} 波启动")
        elif clicked is btn_rescratch:
            self._pending_resume = "from_scratch"
            # 用户接下来点 ▶ 启动军团 即按 _run_legion 默认走（不带 resume_from）
            self._log_line("📌 已选「从头重跑」——点「▶ 启动军团」即清存档从头跑")
        else:
            self._pending_resume = None

    def _on_auth_request(self, title, detail):
        """波次授权（宪法第二章）：渲染进对话页 + 自动切到对话页。

        v4.135.0 改动：**不再自动弹模态框**——模态框会挡住对话页输入，
        违背「在对话框里说话做决策」的定调。改为把授权渲染进对话时间线，
        并自动切到对话页；大哥一句话「放行 / 打回 / 终止」即可决策。
        模态按钮弹窗作为兜底（对话页「授权弹窗」按钮触发 _open_auth_dialog）。
        """
        self._auth_title = title
        self._auth_detail = detail
        if hasattr(self, "chat_panel"):
            try:
                self.chat_panel.begin_auth(title, detail)
                # v4.251.0 修复：授权要切到「聊天页」（idx 0），此前误写 1（角色库页）。
                # v4.148.1 页面重排（聊天 0/角色库 1/团队库 2/编排 3）时漏改此处直调，
                # 导致授权到来时把人带到角色库而非能看到「放行/打回/终止」的对话流。
                self._switch_page(0)
                # v4.145 修复①：把承载军团的顶层页提到前台——用户可能在别的页
                # （导演台/主对话），否则授权被渲染进不可见的对话页，600s 后静默超时、
                # 整轮多波次运行被破坏性中止（人不在必「卡死」）。
                try:
                    mw = getattr(self, "mw", None)
                    if mw is not None and hasattr(mw, "_open_legion"):
                        mw._open_legion()
                except Exception:
                    pass
            except Exception:
                # v4.145 修复①：聊天渲染失败兜底——弹模态授权框，保证一定有可见入口
                # （宪法第二章：授权权必须在大哥手里，但入口不能隐身）。
                try:
                    self._open_auth_dialog()
                except Exception:
                    pass

    def _open_auth_dialog(self):
        """兜底：用按钮打开授权模态弹窗（与对话输入决策二选一）。

        v4.135.0：从 _on_auth_request 抽出的原弹窗逻辑；只在大哥主动点
        「授权弹窗」时打开，不自动挡对话输入。宪法第二章按钮兜底保留。
        """
        title = getattr(self, "_auth_title", "") or "等待你授权"
        detail = getattr(self, "_auth_detail", "") or ""
        dlg = QDialog(self)
        dlg.setWindowTitle("⏸ 等待你授权 · 宪法第二章")
        dlg.setMinimumWidth(660)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(f"<b>{title}</b>"))
        body = QTextEdit()
        body.setReadOnly(True)
        body.setPlainText(detail)
        body.setMinimumHeight(300)   # v4.131-C：报告原文较长，加高可滚动
        lay.addWidget(body, 1)

        # v4.131-E：手写的改稿要求（选填）—— 打回时拼在 PM 指令最前面，
        # 优先级最高。过去大哥看到「建议打回」却没地方说「到底要改成啥样」。
        lay.addWidget(QLabel("我的改稿要求（选填）：打回时拼在打回指令最前面，"
                             "优先级高于项目经理的意见"))
        rev_edit = QTextEdit()
        rev_edit.setPlaceholderText(
            "例：数据必须带来源；别写「待核」这种模糊词；结论控制在 3 条以内")
        rev_edit.setFixedHeight(58)
        lay.addWidget(rev_edit)

        # v4.124.13：记忆一笔（选填）
        lay.addWidget(QLabel("记忆一笔（选填）：打回＝打死这个方向（永不再提）；"
                             "放行＝锁定这个标的（后续波只围绕它）"))
        note_edit = QLineEdit()
        note_edit.setPlaceholderText("例：香薰蜡烛 / 逗猫棒 —— 多个方向用顿号分隔")
        lay.addWidget(note_edit)
        cb_remember = QCheckBox("跨项目记住（写进长期教训，下次组队自动提醒相关角色）")
        lay.addWidget(cb_remember)

        btn_row = QHBoxLayout()
        b_pass = QPushButton(" 放行下一波")
        b_pass.setIcon(_nav_icon_qicon("通过", THEME["text"], 15))
        b_reject = QPushButton(" 打回重做")
        b_reject.setIcon(_nav_icon_qicon("收回", THEME["text"], 15))
        b_abort = QPushButton(" 终止军团")
        b_abort.setIcon(_nav_icon_qicon("停止", THEME["text"], 15))
        b_pass.setDefault(True)
        btn_row.addWidget(b_pass)
        btn_row.addWidget(b_reject)
        btn_row.addWidget(b_abort)
        lay.addLayout(btn_row)

        result = {"val": "abort"}

        def _finish(val):
            result["val"] = val
            dlg.accept()

        b_pass.clicked.connect(lambda: _finish("pass"))
        b_reject.clicked.connect(lambda: _finish("reject"))
        b_abort.clicked.connect(lambda: _finish("abort"))
        # v4.180.0：钳进屏幕可用区 —— 报告正文长时弹窗会撑高，底部三个决策
        # 按钮（放行/打回/终止）会沉到屏幕外点不到。正文框可滚动，钳制后
        # 内容在框内滚，按钮永远可见。这是「授权弹窗超出屏幕点不到」的直接修复。
        _fit_dlg(dlg, 660, 0)
        dlg.exec()

        val = result["val"]
        _rev = rev_edit.toPlainText().strip()
        try:
            if self.worker is not None:
                # v4.131-E：先送改稿要求（worker 端打回时才用），再送记忆与结果
                if _rev and val == "reject":
                    try:
                        self.worker.set_auth_revision(_rev)
                    except Exception:
                        pass
                    self.log_view.append(f"\n✍️ 你的改稿要求：{_rev}\n")
                elif _rev:
                    self.log_view.append(
                        f"\n✍️ 你写了改稿要求但选了放行 —— 只在打回时生效：{_rev}\n")
                # v4.124.13：先送记忆再送结果（worker 端在 set_auth_result 里解阻塞）
                try:
                    self.worker.set_auth_note(note_edit.text(), cb_remember.isChecked())
                except Exception:
                    pass
        except Exception:
            pass
        # P2-11 修：结果投递独立兜底——原版整段 try/except pass，改稿/记忆任何一步
        # 抛异常会连 set_auth_result 一起吞掉，用户点了决定却没送到，worker 白等
        # 600s 超时。结果必须无条件尝试投递（worker 已死时 set 自身失败无害）。
        try:
            if self.worker is not None:
                self.worker.set_auth_result(val)
        except Exception:
            pass
        # v4.135.0：同步进对话页（清授权待决态 + 记一句决策）
        if hasattr(self, "chat_panel"):
            try:
                self.chat_panel.auth_resolved()
                _zh = {"pass": "✅ 放行下一波", "reject": "↩︎ 打回重做",
                       "abort": "⛔ 终止军团"}.get(val, val)
                _note = (f"｜改稿：{_rev}" if (_rev and val == "reject") else "")
                self.chat_panel.say("你", f"授权决定（弹窗）：{_zh}{_note}")
            except Exception:
                pass

    def _on_send_pm(self):
        """v4.124.8：把「联系项目经理」输入框里的话投进 PM 收件箱。

        默认备忘（进队列，下一波界交给 PM）；勾「急件」则本波跑完立即响应。
        只入队不打断正在跑的波 —— 原子波不可中途杀成员。
        """
        text = self.pm_msg_edit.text().strip()
        if not text:
            return
        if self.worker is None or not self.worker.isRunning():
            self._surface("军团没在跑，没有项目经理可联系。")
            return
        urgent = self.pm_urgent_cb.isChecked()
        if self.worker.send_message(text, urgent=urgent):
            kind = "急件" if urgent else "备忘"
            self.log_view.append(f"\n💬 你 → 项目经理（{kind}）：{text}\n")
            self.pm_msg_edit.clear()
            self.pm_urgent_cb.setChecked(False)

    def _on_replan_request(self, reply):
        """v4.124.8：PM 判定「这条要求会影响后续波次，需重走流程」→ 让你拍板。

        继续 = 忽略重编建议，按原计划跑（要求已留痕）；
        停下重编 = 中止当前执行（保留已产出、可续跑），你回去改波次再启动。
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("📋 项目经理：需要重新编计划")
        box.setText("项目经理认为你这条要求会影响后续波次，需要重新编计划、重新走审批。")
        box.setInformativeText((reply or "")[:800])
        b_cont = box.addButton("▶ 继续按原计划跑", QMessageBox.AcceptRole)
        b_stop = box.addButton("⏹ 停下，我去重编计划", QMessageBox.DestructiveRole)
        box.setDefaultButton(b_stop)
        box.exec()
        clicked = box.clickedButton()
        try:
            if self.worker is not None:
                self.worker.set_replan_result(clicked is b_cont)
        except Exception:
            pass

    def _on_log(self, text):
        self.log_view.insertPlainText(text)
        sb = self.log_view.verticalScrollBar()
        sb.setValue(sb.maximum())
        strip = getattr(self, "status_strip", None)
        if strip is not None and hasattr(strip, "note_log"):
            try:
                strip.note_log(text)
            except Exception:
                pass

    def _log_line(self, text):
        """往执行日志区追加一行本地提示（续跑/重跑选择等，不走 worker 信号）。

        v4.124.8 修复：此前 _on_resume_clicked 调了 self._log_line() 但本类
        根本没这个方法 → 选「从上次续跑」后抛 AttributeError 静默失败，
        用户看不到「还得再点一次启动」的提示，体感就是"点续跑没动静"。
        """
        self.log_view.append(text)

    def _on_done(self, text):
        if text:
            self.log_view.append("\n" + "=" * 30 + " 军团产出 " + "=" * 30 + "\n")
            self.log_view.append(text)
        # v4.124.15：报告落盘 —— 此前成稿只在日志区（内存）里显示一遍，
        # 关掉窗口就什么都没了（「成功跑完了，但是我的报告没有给我」）。
        self._save_and_deliver_report(text)
        # v4.124：跑完给班子档案记一笔战绩——这个阵容到底行不行，
        # 下次同类需求 PM 翻旧账时会优先推荐跑通过的。
        try:
            p = self._cur_project()
            rid = (p or {}).get("recipe_id")
            if rid:
                v = legion.parse_verdict(text or "")
                legion.mark_recipe_result(self.data, rid, ok=bool(v.get("pass")))
                _ui_save_legion(self.data)
        except Exception as e:
            log.warning("回填班子战绩失败: %s", e)
        # v4.135：跑批检测到的技能缺口 → 自动去 GitHub 找候选，弹「你批了才装」面板，
        # 闭合「差技能→找→批→装→挂」断环（此前缺口只写文字、搜索只活在手按钮里）。
        try:
            _gm = getattr(self.worker, "last_meta", None) or {}
            _sk = _gm.get("skill_gaps") or []
            if _sk:
                dlg = SkillGapCandidateDialog(
                    self, _sk, mw=self.mw,
                    project=self._cur_project(), data=self.data)
                dlg.exec()
        except Exception as e:
            log.warning("技能缺口候选面板打开失败: %s", e)
        # v4.183.0：跑完刷新授权审计流（此时两账本已落盘）
        try:
            self.audit_feed.load(self._worker_pid)
        except Exception as e:
            log.warning("审计流刷新失败: %s", e)

    # ---- v4.124.15：报告落盘 + 交付 ----
    def _save_and_deliver_report(self, text):
        """把军团成稿写成 md 落盘、挂进交付物区，并给「打开」入口。"""
        p = self._cur_project() or {}
        meta = getattr(self.worker, "last_meta", None) or {}
        # 兜底：UI 没收到正文（崩溃/信号丢失）→ 从落盘产出重建，至少把稿捞回来
        if (not text or text.strip() == "（军团未产出内容）") and meta.get("run_id"):
            text = legion.rebuild_output_text(meta.get("run_id", ""))
            if text:
                self.log_view.append("♻️ 产出已从运行记录重建（自动找回，避免白跑）")
        if not text or text.strip() == "（军团未产出内容）":
            self.log_view.append("⚠️ 本次没有可交付的产出（未落盘报告）")
            return
        # v4.125 M-09：worker 线程内已兜底落盘（关窗也不丢）——UI 直接复用，
        # 不再重复写第二份；仅当 worker 落盘失败（如目录被锁）才由 UI 补写。
        path = meta.get("report_path") or ""
        if not path or not os.path.exists(path):
            path = legion.save_report(
                p.get("name", "") or "军团",
                meta.get("task", "") or (self.task_edit.text() if hasattr(self, "task_edit") else ""),
                text,
                run_id=meta.get("run_id", ""),
                n_waves=meta.get("n_waves", 0),
                n_done=meta.get("n_done", 0),
                status=meta.get("status", "done"),
                gate_reports=meta.get("gate_reports"),
                summary=meta.get("summary", ""),
                capability=meta.get("capability_text", ""),
                missing_skills=meta.get("missing_skills_text", ""),
            )
        if not path:
            self.log_view.append("⚠️ 报告落盘失败（内容仍在上方日志里，可手动复制）")
            return
        self._last_report = path
        _has_sum = bool((meta.get("summary") or "").strip())
        self.log_view.append(
            f"\n📄 报告已保存：{path}"
            + ("（含项目经理结项总结）" if _has_sum else "（⚠️ 缺结项总结，仅产出拼接）"))
        # 挂进主窗口交付物区（双击即可打开）
        try:
            mw = getattr(self, "mw", None)
            if mw is not None and hasattr(mw, "_on_deliverable_added"):
                mw._on_deliverable_added(path, "md", os.path.basename(path))
                self.log_view.append("📦 已加入交付物区（主界面右侧，双击可打开）")
        except Exception as e:
            log.warning("登记交付物失败: %s", e)
        _notice("报告已生成", kind="success", detail=os.path.basename(path))
        self._surface("报告已生成。说「上次报告」就能打开。")

    def _open_last_report(self):
        """打开最近一份报告（手动入口，防止弹窗被略过后找不回来）。"""
        path = getattr(self, "_last_report", "") or legion.latest_report()
        if not path or not os.path.exists(path):
            _notice("还没有报告", kind="info", detail="跑完一波就会出来。")
            return
        if not self._open_path(path):
            _notice("报告打不开", kind="error", detail=path)

    @staticmethod
    def _open_path(path):
        try:
            os.startfile(path)
            return True
        except Exception:
            try:
                import subprocess
                subprocess.Popen(["notepad", path])
                return True
            except Exception:
                return False

    def _on_finished(self):
        # v4.137：统一由 _set_running_ui 复位（顺带关闭「联系项目经理」入口）
        self._set_running_ui(False)
        self._worker_pid = ""
        # v4.124.7：任务结束（跑完/中断/续跑）后刷新项目列表与续跑入口，
        # 让刚写入的 checkpoint 立即变成可见的 🟡 + ⏵ 续跑按钮。
        # 否则按钮停留在启动前的隐藏状态，用户会以为"没存上"。
        try:
            self._refresh_projects()
            self._refresh_head()
        except Exception as e:
            log.warning("_on_finished 刷新续跑入口失败: %s", e)

    def closeEvent(self, e):
        if self._worker_running():
            r = QMessageBox.question(
                self, "军团运行中",
                "军团仍在执行。关闭窗口不会中断它，产出也不会丢（会写进日志）。\n\n"
                "（想让它停下来：点任务框右边的「⛔ 停止」，别关窗口。）\n\n"
                "确定关闭？")
            if r != QMessageBox.Yes:
                e.ignore()
                return
        e.accept()
