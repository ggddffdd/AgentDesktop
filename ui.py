# -*- coding: utf-8 -*-
"""
DeepSeek 桌面助手 v3 —— 自用微应用
功能：系统托盘常驻 + 全局热键呼出 + 调用 DeepSeek API 聊天
      v3 新增：联网搜索增强 / 流式输出 / 多会话标签 / 历史本地保存
技术：PySide6 (GUI + 原生网络 QNetworkAccessManager)
完全免费，仅依赖公开库。大哥练手可读可改。

v5 Codex UI 改版重设计：
- 三栏布局：左侧栏 220px → 主内容区 flex → 右侧面板 260px
- 侧边栏：Logo + 导航项 + 分隔线 + 分组标签 + 对话列表 + 底部设置
- 主区欢迎页：问候语 + 标题「今天想做什么？」+ 3 张功能卡片 + 最近对话列表
- 输入区：卡片式包裹，附件按钮 + 输入框 + 圆形发送按钮 + 提示文字
- 右侧交付物面板：标题 + 计数 badge + 交付卡片含左侧彩色竖条 + 操作按钮
- 暗色主题：基于参考设计稿的浅色方案映射
"""

import sys
import os
import subprocess  # v4.125 M-14：子进程统一无黑窗
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
import re
import base64
import ctypes
import html as html_mod
import json
import logging
import urllib.parse
import time
from datetime import datetime, timedelta  # v4.129：timedelta 用于交付物「昨天」分组判定
from pathlib import Path

# 长任务断点续跑 / 心跳（纯标准库模块，无 Qt 依赖）
import task_resume

# 可观测性：统一任务状态总线（纯标准库模块，无 Qt 依赖）。
# 把模型调用/网页抓取/文件解析/视频生成统一成「已接收/处理中/完成/失败原因」，
# 状态栏据此渲染任务状态条，替代此前「状态只落日志 → 用户以为没反应」。
import task_status

# v4.88：自动化任务（定时提醒 / 定时执行 Agent 任务）
import automation

# v4.204.0：轻量非模态提示（DESIGN.md §11）。纯 Qt + 标准库，不反向依赖 ui，
# 所以顶层 import 不会形成环；样式在渲染时惰性取 theme_qss。
from toast import register_toast_host, toast  # noqa: F401  (toast 供全项目调用)

# v4.206.0：空状态占位组件（DESIGN.md §12）。同理不反向依赖 ui（内部惰性 import），
# 顶层 import 不成环；会话空态已迁入。
from empty_state import empty_state  # noqa: F401  (empty_state 供全项目调用)

# v4.109：路由旁路日志（只写不读，任何失败静默吞掉，绝不干扰对话）
try:
    import route_log   # v4.109：旁路埋点（路由/用量/技能），只写不读
except Exception:      # 旁路模块缺失绝不能拖垮主界面（冻结环境 import 失败必炸）
    route_log = None

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTextEdit, QTextBrowser, QLineEdit, QPushButton, QSystemTrayIcon, QMenu, QLabel,
    QScrollArea, QCheckBox, QComboBox, QFileDialog, QMessageBox, QDialog,
    QStackedWidget, QSplitter, QFrame, QSizePolicy, QListWidget, QGridLayout, QSpinBox, QTimeEdit,
    QGroupBox,
)
from PySide6.QtCore import Qt, QUrl, QTimer, QByteArray, Signal, QPoint, QThread, QRect, QAbstractNativeEventFilter, QMutex, QWaitCondition
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtGui import QIcon, QColor, QFont, QAction, QDesktopServices, QTextCursor, QGuiApplication, QPixmap, QPainter

# ===== 无边框窗口：Win32 原生边缘缩放所需常量 =====
import ctypes
_WM_NCLBUTTONDBLCLK = 0x00A3

import config
import prompt_cache
import tool_schema_budget
from config import (
    APP_DIR, WORKSPACE_DIR, CONFIG_PATH, load_config, load_skills,
    AGENT_SYS_APPEND, TOOL_RESULT_LIMIT, load_dynamic_skills,
    get_app_icon, APP_VERSION, MAX_RENDERED_MSGS,
)
from session import SessionStore, Session
import search as search_mod
import tools as tools_mod
from permissions import PermissionEngine, MODES, default_audit_dir
import voice as voice_mod
from agent import AgentWorker
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
import chat_web  # v4.104：WebEngine 聊天渲染引擎

# v4.168.0：**顶层** import 一次统一判据。函数内的 `import intent_guard as _ig`
# 也能被 PyInstaller 扫到，但这条判据是路由链的一环 ——
# 万一漏打包，评价句又会误触生成工具（花钱 + 答非所问），代价太高，故显式声明。
try:
    import intent_guard            # noqa: F401
except Exception:                  # pragma: no cover
    intent_guard = None

log = logging.getLogger("dsdesktop")

# ===== v4.216.0 大文件拆分：THEME 与通用构件迁出，此处 re-export 保兼容 =====
# THEME 唯一真源在 theme_tokens.py；`from ui import THEME` 等外部引用不变。
from theme_tokens import THEME
from ui_agent_events_mixin import (ChatAgentEventsMixin,
                                   worker_event_is_current as _worker_event_is_current)  # noqa: F401
from ui_widgets import (  # noqa: F401
    RES_PRESETS, TaskStatusStrip, ThemedDialog, ConfirmDialog, RenameDialog,
    InfoDialog, MultiLineInput, SessionManagerDialog, _EdgeResizeFilter,
    _NoWheelCombo, _NAV_ICONS, _brief_err, _session_preview, _nav_icon_pixmap,
    _make_avatar_label, _nav_icon_qicon, _skill_icon_name, resource_path,
    build_workspace_shell, workspace_card,
    clamp_dialog_to_screen, clamp_popup_to_screen, SKILL_ICON_MAP,
    SKILL_ICON_FALLBACK, _WM_NCHITTEST, _HTCLIENT, _HTCAPTION, _HTLEFT,
    _HTRIGHT, _HTTOP, _HTTOPLEFT, _HTTOPRIGHT, _HT_BOTTOM, _HT_BOTTOMLEFT,
    _HT_BOTTOMRIGHT, _EDGE_MARGIN,
)
from ui_workers import (  # noqa: F401
    _GenThread, PerfWorker, GuiAsyncJob, OrchestrateWorker, _ASRWorker, _TTSWorker,
)
from ui_msg import (  # noqa: F401
    _flatten_text_content, _sanitize_filename, _vision_debug,
    _compress_image_for_api, _normalize_image_dataurl, _model_supports_vision,
    _strip_attachment_refs, _extract_file_image_parts, _sanitize_msg_for_api,
    _repair_tool_pairs, _tool_ids_present, _api_error_text, _attach_api_body,
    _is_thinking_channel, _ensure_reasoning_content, _fit_history_to_budget,
    _build_api_history, VISION_MODEL_KW,
)
from ui_msg import (  # noqa: F401
    is_transient_net_error, humanize_net_error,
)
from ui_audit_mixin import ChatAuditMixin
from ui_session_mixin import ChatSessionMixin  # v4.290.0：会话管理外移守红线
# v4.291.0：任务容器 + 气泡格式化族外移（ui.py 逼近 10000 行红线，按纪律搬家）
from ui_task_container_mixin import (TaskContainerMixin, split_leading_notice,
                                     stamp_task_message, set_task_phase,
                                     set_route_badge)
import ui_routing
from ui_focus_host import FocusChromeMixin
import ui_focus

# 交付物类型 → 彩色竖条配色
DELIVERY_COLORS = {
    "image": ("delivery_blue", "accent"),
    "img":   ("delivery_blue", "accent"),
    "video": ("delivery_purple", "magenta"),
    "doc":   ("delivery_green", "ok"),
    "md":    ("delivery_green", "ok"),
    "code":  ("delivery_orange", "tool_running"),
    "py":    ("delivery_orange", "tool_running"),
    "js":    ("delivery_orange", "tool_running"),
    "html":  ("delivery_orange", "tool_running"),
    "css":   ("delivery_orange", "tool_running"),
    "file":  ("delivery_blue", "accent"),
}

# v4.198.0 二期：导航分组（**纯视觉**，绝不能改变 nav_defs 的顺序）
#
# 为什么分组必须写成「组名 → 成员名单」而不是直接改 nav_defs 的顺序：
#   nav_defs 的顺序和 main_stack 的页面顺序是**同一个序列** ——
#   `_switch_nav(idx) -> main_stack.setCurrentIndex(idx + 1)`（首页占 index 0）。
#   按「好看」重排导航项，军团页就会静默串页。分组只加组标题与间距，
#   成员顺序仍以 nav_defs 为准（`tests/test_nav_ia_198.py` A4 钉死：展平必须逐项相等）。
#
# 想新增导航项时：① 按序插进 nav_defs；② 把名字加进下面对应组的成员元组；
# ③ 探针会自动校验两边一致 —— 只改一处会判红。
# v4.264.0：对话单独露出；协作 / 创作 / 系统默认收进「更多」。
# 展平顺序必须仍等于 nav_defs（test_nav_ia_198 A4）。
NAV_GROUPS = (
    ("对话", ("对话",)),
    ("协作", ("编排", "军团")),
    ("创作", ("生图", "生视频", "数字人", "导演台")),
    ("系统", ("工具", "任务", "设置")),
)
NAV_MORE_GROUPS = ("协作", "创作", "系统")

# 侧栏折叠：窄于此宽度自动收成图标栏（DESIGN.md §8 要求窄屏折叠，此前没落地）
NAV_COLLAPSE_WIDTH = 1100   # 触发阈值（宽 < 该值则折叠）
NAV_EXPANDED_W = 256        # 展开态宽度
NAV_COLLAPSED_W = 64        # 折叠态宽度（只留图标）













# v4.114：交付物 tag 莫兰迪低饱和配色（淡底 + 深字，替代高饱和实底）
DELIVERY_TAG_STYLES = {
    "image": ("rgba(26,115,232,0.10)", "#3B6FB5"),
    "img":   ("rgba(26,115,232,0.10)", "#3B6FB5"),
    "video": ("rgba(167,139,250,0.14)", "#7C6BB8"),
    "doc":   ("rgba(52,168,83,0.10)", "#4E8A5F"),
    "md":    ("rgba(52,168,83,0.10)", "#4E8A5F"),
    "code":  ("rgba(240,150,60,0.12)", "#A97B3C"),
    "py":    ("rgba(240,150,60,0.12)", "#A97B3C"),
    "js":    ("rgba(240,150,60,0.12)", "#A97B3C"),
    "html":  ("rgba(240,150,60,0.12)", "#A97B3C"),
    "css":   ("rgba(240,150,60,0.12)", "#A97B3C"),
    "file":  ("rgba(120,130,150,0.12)", "#6B7689"),
}
DELIVERY_TAG_FALLBACK = ("rgba(120,130,150,0.12)", "#6B7689")

# v4.112 P2：交付物 kind → 图标；v4.115 改 SVG 图标名（_NAV_ICONS key），
# tag 渲染时经 _nav_icon_pixmap 上色，彻底去 emoji
DELIVERY_ICONS = {
    "image": "生图", "img": "生图", "video": "生视频", "doc": "文档", "md": "文档",
    "code": "代码", "py": "代码", "js": "代码", "html": "代码", "css": "设计",
    "file": "附件",
}
DELIVERY_ICON_FALLBACK = "附件"
















































































class ChatWindow(FocusChromeMixin, ChatAuditMixin, ChatAgentEventsMixin,
                 ChatSessionMixin, TaskContainerMixin, QMainWindow):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        # v4.75：记忆加密启动解锁——配置了口令就先设 cipher 再加载记忆，
        # 否则 .enc 文件读不到（_cipher 默认 None 只认明文）
        _enc_pw = self.cfg.get("memory_encryption_passphrase", "")
        if _enc_pw:
            try:
                from memory_store import set_encryption
                set_encryption(_enc_pw)
            except Exception as e:
                log.warning("记忆加密解锁失败: %s", e)
        self.store = SessionStore()
        # v4.303.0：启动宽限期起点；并修正「上次卡死后 active 停在自动化会话」，
        # 否则首屏就会全量重建那个几百条的巨型会话，一打开就卡。
        self._automation_grace_started = time.monotonic()
        _fallback_sid = automation.pick_user_active_sid(
            self.store.sessions, self.store.active_sid)
        if _fallback_sid:
            self.store.switch(_fallback_sid)
            log.info("启动时活动会话落在自动化专属会话，已切回 %s", _fallback_sid)
        # v4.88：自动化任务（定时提醒 / 定时执行 Agent 任务）
        self.automation_store = automation.AutomationStore()
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(1000)
        self._auto_timer.timeout.connect(self._on_automation_tick)
        self._auto_timer.start()
        # v4.75：对话内搜索 / 单条重生成状态
        self._search_query = ""
        self._search_matches = []
        self._search_pos = -1
        self._edit_target_idx = None
        self._skills = load_skills()
        # v4.152.2：已懒建过的页面名集合（见 _ensure_lazy_page）
        # —— `_switch_nav` 每次切页都会进来，没有它就会重复构建整页控件。
        self._lazy_built = set()
        self._busy = False
        self._busy_timeout = QTimer(self)
        self._busy_timeout.setSingleShot(True)
        self._busy_timeout.timeout.connect(self._reset_busy)
        # v4.58：渲染节流 + 批量保存，避免工具调用期间 UI 线程被信号洪水打满
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self._on_render_tick)
        self._pending_render_force = False
        self._rendered_msg_count = 0  # v4.60：增量渲染消息计数
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._do_save)
        self._reply = None
        self._streaming = False
        self._streaming_text = ""
        self._sse_buf = ""
        # v4.108 M-25：live 工具卡台账（只在 DOM 中、不进 messages）。
        # agent_index（worker 内配对键）→ 卡片信息；UI 用自增 _live_seq 生成唯一
        # DOM id，彻底避开「agent 每批 index 从 0 起」导致的跨轮/跨任务 id 撞车。
        # 台账同时让「全量重建（会话切换/页面自愈）」能按序恢复进行中的工具卡。
        self._live_tools = {}
        self._live_seq = 0
        # v4.273：v4.264 把「助手做事」落成 agent 关。先升一次再读，否则推荐档仍不能调工具。
        if ui_focus.reconcile_persona_cfg(self.cfg):
            self._save_cfg()
        self.agent_mode = bool(self.cfg.get("agent_mode", False))
        self.agent_skip_confirm = self.cfg.get("agent_skip_confirm", False)
        # ---- 权限引擎（v4.50，借鉴 andrewyng/openworker 的 permissions.py）----
        _home = os.path.expanduser("~")
        _mode = self.cfg.get("permission_mode") or (
            "auto" if self.agent_skip_confirm else "interactive")
        _auto_allow = set(self.cfg.get("permission_auto_allow", []))
        _external_allow = set(self.cfg.get("permission_external_allow", []))
        _scope = [os.path.join(_home, "Documents"),
                  os.path.join(_home, "Desktop"),
                  config.APP_DIR, _home]
        # v4.211.4（盘点 G1）：主对话链是唯一真实构造点 —— 必须显式接线审计账本，
        # 否则 decide() 的决策只在内存里，用户确认过的键鼠/杀进程事后无从抽查。
        # 判据 tests/test_tool_audit_c.py F 组用 AST 守这条接线（删了就翻红）。
        self.permission_engine = PermissionEngine(_mode, _auto_allow, _scope, _external_allow,
                                                  audit_dir=default_audit_dir())
        self.permission_mode = self.permission_engine.mode
        self.session_trusted = False  # 本次会话信任危险/浏览器操作（确认弹窗勾选后置 True）
        self._agent_worker = None
        # ---- 滚动跟随状态（解耦自 setHtml：流式每 chunk 重渲会重置滚动条，读滚动条判断贴底
        #      与 setHtml 抢同一根滚动条会误判，改用粘性标志 + 用户上滑事件驱动）----
        self._follow_bottom = True          # True=新内容来时滚到底；用户上滑看历史置 False
        self._scroll_seq = 0                # 滚底请求序号：每次渲染 +1，过期的延迟滚底请求自动作废
        self._last_view_change = 0.0        # 时间戳哨兵：程序改 chat_view 的时间戳，屏蔽异步 valueChanged 误判
        # ---- 头像素材（v4.113 已停用）：气泡去头像去名字后不再生成 PNG；
        #      _ensure_avatars/_avatar_img_html 方法保留作降级回滚用 ----
        # self._ensure_avatars()
        # ---- 语音（实时语音：ASR 识别 + TTS 朗读，移植自数字分身）----
        self.speech_enabled = bool(self.cfg.get("voice", {}).get("speech_enabled", True))
        self.recorder = voice_mod.Recorder()
        self.audio_player = QMediaPlayer()
        self.audio_out = QAudioOutput()
        self.audio_player.setAudioOutput(self.audio_out)
        self._asr_thread = None
        self._tts_thread = None
        self._recording = False
        self.rec_wav = None
        self._init_ui()
        self.manager = QNetworkAccessManager()
        self.search_manager = QNetworkAccessManager()
        log.info("程序启动，模型=%s", cfg["model"])
        # v4.306.0 F-07：MCP 初始化已由 main.py 丢到后台线程，主线程绝不自己同步跑。
        # 这里只做"状态栏更新"：延时轮询等后台线程结束（有界，不阻塞事件循环），
        # 再读结果展示工具数/跳过提示。首帧 UI 不被 MCP 慢服务器拖住。
        def _init_mcp():
            try:
                config.mcp_init_wait(timeout=0.1)
            except Exception:
                pass
            hints = list(getattr(config, "mcp_skip_hints", None) or [])
            total_tools = sum(len(c.tools) for c in config.mcp_clients)
            if total_tools:
                names = "、".join(c.name for c in config.mcp_clients)
                self.status_label.setText("已接上外部工具：%s（%d 个）" % (names, total_tools))
                return
            if hints:
                self.status_label.setText(hints[0])
        QTimer.singleShot(100, _init_mcp)
        # 后台线程可能尚未结束，1.5s 后再刷一次状态栏（不阻塞、幂等）。
        QTimer.singleShot(1500, _init_mcp)

        # 注：toast 挂载点在 __init__ **末尾**（见 _mount_toast），
        # 因为它要挂在 main_stack 上 —— 那时 main_stack 才建好。

    def _spawn_thread(self, w):
        """审计修复 B（统一方案）：把运行中的 QThread 挂到 graveyard，
        线程 finished 前始终持有引用，规避「QThread: Destroyed while thread
        is still running」GC 析构崩溃；terminate() 后同样适用（异步收尾）。"""
        pool = getattr(self, "_thread_graveyard", None)
        if pool is None:
            pool = self._thread_graveyard = []
        pool.append(w)
        try:
            w.finished.connect(lambda _w=w: pool.remove(_w) if _w in pool else None)
        except (RuntimeError, TypeError):
            pass  # 线程已结束/信号不可连：留在池中，随窗口一起释放
        return w

    # ============ UI 搭建 ============
    def _init_ui(self):
        self.setWindowTitle("小臭玩AI")
        self.setWindowIcon(get_app_icon())
        # v4.189：窗口级拖拽添加附件——窗口开接收，chat_view/input_box 关掉
        # 各自的默认拖放（QTextEdit 默认只插 URL 文本、WebEngine 会吞事件），
        # 统一冒泡到 ChatWindow.dragEnterEvent/dropEvent 处理。
        self.setAcceptDrops(True)
        self._fit_window_to_screen()
        self.setMinimumSize(480, 520)  # 允许缩得更小，但避免窗口碎成不可用
        self.setWindowFlags(Qt.FramelessWindowHint)
        # v4.122.1：不再在 _init_ui 阶段贴圆角——此时 winId() 会强制创建原生句柄，
        # 而该句柄在窗口真正 show 时可能被 Qt 重建（frameless+标志变更），圆角贴到旧
        # 句柄上失效；且 winId() 冷启动实测 ~1s。圆角统一交给 showEvent（最终句柄）贴。
        # 全局样式
        self.setStyleSheet(f"""
            QMainWindow {{ background-color: {THEME['bg']}; }}
            /* ---- ???? QSS (Codex ??) ---- */
            QWidget {{
                font-family: -apple-system, "Segoe UI Variable", "Segoe UI", "Microsoft YaHei", system-ui, sans-serif;
                font-size: 13px;
            }}
            QWidget::selection {{
                background: rgba(26,115,232,0.20);
                color: {THEME['text']};
            }}
            QToolTip {{
                background: {THEME['card']}; color: {THEME['text']};
                border: 1px solid {THEME['border']}; border-radius: 8px;
                padding:8px 12px; font-size: 12px;
            }}
            QScrollBar:vertical {{
                background: transparent; width: 6px; margin: 0; border-radius: 3px;
            }}
            QScrollBar::handle:vertical {{
                background: rgba(148,163,184,0.25); min-height: 40px; border-radius: 4px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: rgba(148,163,184,0.45);
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
            QScrollBar:horizontal {{
                background: transparent; height: 6px; margin: 0; border-radius: 3px;
            }}
            QScrollBar::handle:horizontal {{
                background: rgba(148,163,184,0.25); min-width: 40px; border-radius: 4px;
            }}
            QScrollBar::handle:horizontal:hover {{
                background: rgba(148,163,184,0.45);
            }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                width: 0;
            }}
        """)

        central = QWidget()
        central.setStyleSheet(f"background:{THEME['bg']};")
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ===== 自定义标题栏（48）=====
        self._build_title_bar()
        main_layout.addWidget(self.title_bar)

        # ===== 内容区域：侧栏(256) + 右区 =====
        content = QWidget()
        content.setStyleSheet(f"background:{THEME['bg']};")
        outer = QHBoxLayout(content)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._build_sidebar()
        outer.addWidget(self.sidebar)

        # ===== 右区：主栈(1) + 状态条(24) =====
        right_area = QWidget()
        right_area.setStyleSheet(f"background:{THEME['bg']};")
        ra_lay = QVBoxLayout(right_area)
        ra_lay.setContentsMargins(0, 0, 0, 0)
        ra_lay.setSpacing(0)

        self.main_stack = QStackedWidget()
        self.main_stack.setStyleSheet(f"background:{THEME['bg']};")
        ra_lay.addWidget(self.main_stack, 1)

        # 页0：首页
        self.welcome_page = QWidget()
        self.welcome_page.setStyleSheet(f"background:{THEME['bg']};")
        self._build_welcome_page()
        self.main_stack.addWidget(self.welcome_page)

        # 页1：对话
        self.chat_page = QWidget()
        self.chat_page.setStyleSheet(f"background:{THEME['bg']};")
        self._build_chat_page()
        self.main_stack.addWidget(self.chat_page)

        # 页2：编排
        self.orchestrate_page = QWidget()
        self.orchestrate_page.setStyleSheet(f"background:{THEME['bg']};")
        # v4.152.2 启动提速：**内容构建推迟**（首次切到该页时由 _ensure_lazy_page 补建）。
        # 外壳、导航项、addWidget 全部照旧 —— 页数 / nav 下标契约不变。
        self.main_stack.addWidget(self.orchestrate_page)


        # 页3：Agent 军团（v4.135.0：真内嵌为工作台一页，左导航「军团」直达）
        # 位置紧跟「编排」——两者同属"组织协调"心智，且该位置在写死下标(0/1)之后，不串页。
        self.legion_page = QWidget()
        self.legion_page.setStyleSheet(f"background:{THEME['bg']};")
        # v4.152 启动提速：**内容构建推迟到 show 之后**（见 _post_show_init）。
        # 内嵌 LegionWindow 实测 ~172ms，对「窗口何时出现」零贡献。页面外壳与
        # 导航项仍在此建好 —— main_stack 页数 / nav 下标 / 军团嵌入的契约都不变。
        self.main_stack.addWidget(self.legion_page)

        # 页4：生图
        self.image_page = QWidget()
        self.image_page.setStyleSheet(f"background:{THEME['bg']};")
        # v4.152.2 启动提速：以下各页**内容构建一律推迟**到首次切页
        # （_ensure_lazy_page 补建）。外壳 / 导航 / addWidget 全照旧。
        # 依据：真实 GUI 口径实测，每个页面的 widget 挂载都在付「样式匹配」成本
        # （addWidget 331 次里 195ms 分摊 + 3 次慢调用 363ms），
        # 而首屏只用得到 welcome(0) 与 chat(1) —— 其余不点就是纯浪费。
        self.main_stack.addWidget(self.image_page)

        # 页5：生视频
        self.video_page = QWidget()
        self.video_page.setStyleSheet(f"background:{THEME['bg']};")
        self.main_stack.addWidget(self.video_page)

        # 页6：数字人分身（整合工作台之一）
        self.twin_page = QWidget()
        self.twin_page.setStyleSheet(f"background:{THEME['bg']};")
        self.main_stack.addWidget(self.twin_page)

        # 页7：导演台（整合工作台之二）
        self.director_page = QWidget()
        self.director_page.setStyleSheet(f"background:{THEME['bg']};")
        # v4.152 启动提速：**内容构建推迟到 show 之后**（见 _post_show_init）。
        # 导演台整页构建实测 ~92ms，同属「不点就不需要」的成本。
        self.main_stack.addWidget(self.director_page)

        # 页8：工具
        self.tools_page = QWidget()
        self.tools_page.setStyleSheet(f"background:{THEME['bg']};")
        self.main_stack.addWidget(self.tools_page)

        # 页9：自动化任务
        self.automation_page = QWidget()
        self.automation_page.setStyleSheet(f"background:{THEME['bg']};")
        self.main_stack.addWidget(self.automation_page)

        # 页10：设置
        self.settings_page = QWidget()
        self.settings_page.setStyleSheet(f"background:{THEME['bg']};")
        self.main_stack.addWidget(self.settings_page)

        self.main_stack.setCurrentIndex(0)

        # ===== 状态条(24) =====
        self._build_status_bar()
        ra_lay.addWidget(self.status_bar)

        outer.addWidget(right_area, 1)
        main_layout.addWidget(content, 1)

        # ===== 弹层（保留，工具/设置旧入口）=====
        self._skill_popup, skill_inner_layout = self._build_skill_popup()
        self.skill_inner_layout = skill_inner_layout  # v4.84：审核通过后热重载技能库用
        self._settings_popup = self._build_settings_popup()
        self.skill_buttons = {}
        self._populate_skill_lib(skill_inner_layout)

        # 模型选择（v4.149.0：只做「显示对齐」，**绝不回写 config**）
        # 老代码在这里做的是：能找到匹配档位就 `_on_model_change(nm)`；
        # **匹配不到就走 `for...else` 调 `_on_model_change(names[0])`** —— 无任何用户
        # 操作、每次启动都可能把主模型三件套改成档位列表第一项并落盘。已删除该兜底。
        self._init_settings_model_combo()

        # 初始化
        self._render_messages(force_bottom=True, follow_nav=True)   # 首屏聊天内容，必须在 show 之前跑
        self._refresh_recent_on_welcome()
        self.input_box.setFocus()
        # v4.152 启动提速：以下 6 项都是「把数据填进控件」的刷新动作，与「窗口能不能显示」
        # 无关，但此前同步跑在 __init__ 里 —— 而 __init__ 全程计入 window_shown，
        # 实测 window_shown 占启动总时长的 89%（1.2~1.5s）。用户感知的「打开速度」
        # 是**窗口何时出现**，所以把它们移到 show() 之后：QTimer.singleShot(0, ...)
        # 在下一轮事件循环执行（几乎立即，那时窗口已经画出来了）。
        # ⚠️ _render_messages 绝不能一起推后 —— 它是首屏内容。
        QTimer.singleShot(0, self._post_show_init)

        # ===== 模块1：剪贴板自动监听 =====
        from clipboard_monitor import ClipboardMonitor
        self.clipboard_monitor = ClipboardMonitor(self.cfg)
        self.clipboard_monitor.clipboard_event.connect(self._on_clipboard_event)
        if self.cfg.get("clipboard_enabled", True):
            self.clipboard_monitor.start()

        # ---- 边缘缩放过滤器（用 QAbstractNativeEventFilter 避免 nativeEvent 签名冲突）----
        self._edge_filter = _EdgeResizeFilter(self)
        QApplication.instance().installNativeEventFilter(self._edge_filter)

        self._mount_toast()

    def _mount_toast(self):
        """v4.205.0：toast 挂载点（DESIGN.md §11）—— 轻量非模态反馈。

        为什么挂 main_stack 而不是 chat_col（v4.204.0 的原选择）：
        chat_col 只是**对话页**里的右栏。切到设置页 / 工具页时它整体隐藏，
        挂在它上面的浮层跟着消失 —— 而"API Key 已保存""配对码已复制"这类提示
        恰恰发生在设置页，弹了等于没弹。main_stack 是所有页面共同的容器，
        挂它才能保证"哪个页面触发，哪个页面看得见"。

        avoid=input_area 保留：它只在对话页可见，`_ToastLayer._reposition`
        里有 `av.isVisible()` 判断，其它页面自动退化成"距底 24px"。
        """
        try:
            register_toast_host(self.main_stack, avoid=self.input_area)
        except Exception:                     # noqa: BLE001
            log.exception("toast 挂载失败（已降级：提示不显示）")

    def _post_show_init(self):
        """v4.152：show() 之后才做的「非首屏」初始化。

        原先这一批同步跑在 __init__ 里，把 window_shown 撑到 1.2~1.5s
        （占启动总时长 89%）。移到 show() 之后，窗口能更早出现。
        每项独立 try 包裹 —— 任何一项失败都不该影响其它项，更不该影响已显示的窗口。
        """
        # v4.156 启动提速：延迟创建 ChatWebView（QWebEngineView 渲染进程固有 ~200ms）。
        # 必须在首批轻量刷新之前完成，确保首屏渲染/用户交互前真实视图已就绪。
        self._build_chat_view()

        # 第 1 批：轻量刷新（合计约 50ms）—— 立刻跑，让窗口状态在首屏就正确。
        for fn in (self._refresh_skill_buttons,
                   self._update_skill_bar,
                   self._refresh_deliverables,
                   self._refresh_session_combo,
                   self._sync_product_context,     # v4.129 起：同步会话标题为项目名
                   self._scan_agent_resume):       # v4.101 起：检测可续跑的 Agent 任务
            try:
                fn()
            except Exception:
                try:
                    log.exception("启动后置初始化失败: %s", getattr(fn, "__name__", fn))
                except Exception:
                    pass
        # 第 2 批：重活预热（合计约 450ms）—— 延后 600ms 再跑。
        # 理由：这批（军团页 144ms + 导演台 94ms + 麦克风探测 ~200ms，
        # 其中麦克风探测首次会加载 sounddevice+numpy）如果紧跟 show() 同步执行，
        # 会**把首屏重绘一起卡住** —— 用户看到的是「窗口出来了但半秒不出内容」，
        # 并不比原来好。延后 600ms：先让窗口画出来、能响应，再在后台预热。
        # 用户在预热前就点进这两页也没关系：_switch_nav → _ensure_lazy_page
        # 会立刻同步补建，不会看到空白页。
        QTimer.singleShot(600, self._post_show_heavy)

    def _post_show_heavy(self):
        """v4.152：首屏画出来之后的「重活」预热（军团页 / 导演台 / 麦克风探测）。

        每一项独立 try —— 任何一项失败都不该影响其它项，也不该影响已跑起来的窗口。
        """
        for fn in (self._build_legion_page,     # 页面外壳已在 __init__ 建好，这里补内容
                   self._build_director_page,   # 同上
                   self._fill_mics):            # 探测录音设备（首次触发 sounddevice 加载）
            try:
                fn()
            except Exception:
                try:
                    log.exception("启动预热失败: %s", getattr(fn, "__name__", fn))
                except Exception:
                    pass



    # ---------- v4.156 启动提速：ChatWebView 延迟创建 ----------
    def _build_chat_view(self):
        """v4.156：把 ChatWebView 的创建从 __init__ 移到 show() 之后。

        根因：ChatWebView 内部 setHtml 会拉起 QWebEngineView 渲染进程，固有成本
        ~200ms，此前同步计入 window_shown 占启动感知时长。setHtml 本身是异步的
        （首屏本来就有空白期，要等 loadFinished 才渲染），所以延迟创建几乎不改变
        用户可见的首屏时序，但能把这 ~200ms 从「窗口出现」之前挪到之后。

        幂等：重复调用只创建一次（防御性，避免被误调导致双重视图）。
        """
        if getattr(self, "chat_view", None) is not None:
            return
        # 创建真实 ChatWebView 并连接既有信号
        self.chat_view = chat_web.ChatWebView(THEME)
        # v4.189：关 WebEngine 默认拖放（会吞事件不冒泡），让文件拖拽
        # 统一由 ChatWindow.dropEvent 处理（拖进聊天区 = 加附件）。
        self.chat_view.setAcceptDrops(False)
        # v4.75：对话内搜索跳转 + 单条「重新生成 / 改写问题」链接（app:// 协议拦截）
        self.chat_view.anchorActivated.connect(self._on_anchor_clicked)
        # v4.104：页面意外重载（DOM 清空）→ 全量重渲染自愈
        self.chat_view.pageReloaded.connect(self._on_chat_page_reloaded)
        # v4.120.2：首屏就绪（第一次 loadFinished）→ 权威数据全量重渲染，
        # 兜底首帧 runJavaScript 被吞导致的「首屏白屏 + 历史不显示」回归。
        self.chat_view.ready.connect(self._on_chat_page_reloaded)
        self.chat_view.loadGaveUp.connect(self._on_chat_load_gave_up)
        # 用真实视图替换占位容器（保持原有位置 + stretch=1，避免布局跳动）
        lay = getattr(self, "chat_col_lay", None)
        container = getattr(self, "chat_container", None)
        if lay is not None and container is not None:
            idx = lay.indexOf(container)
            lay.removeWidget(container)
            container.deleteLater()
            self.chat_container = None
            if idx < 0:
                idx = lay.count()  # 兜底：找不到就加到末尾
            lay.insertWidget(idx, self.chat_view, 1)
        else:
            # 防御性兜底：布局/占位引用丢失（正常流程不可能触发）。直接挂到聊天列，
            # 不抛异常，保证视图仍能显示而非永久空白。
            try:
                log.warning("延迟创建 ChatWebView 时布局引用丢失，回退挂载到 chat_page")
                self.chat_page.layout().addWidget(self.chat_view, 1)
            except Exception:
                pass

    def showEvent(self, e):
        """v4.113：窗口首次/重新显示时重贴 DWM 圆角。
        根因：_init_ui 阶段 winId() 触发生成的原生句柄，在窗口真正 show 时
        可能被 Qt 重建（frameless + 标志变更场景），导致 DWMWCP_ROUND 落在
        旧句柄上失效——外框呈现方角。showEvent 里 hwnd 已是最终句柄，重贴即稳。"""
        super().showEvent(e)
        try:
            self._apply_round_corners()
        except Exception:
            pass  # 圆角是纯视觉增强，任何异常都不影响主流程

    def _apply_round_corners(self):
        """Win11 DWM 圆角窗（v4.112 UI 美化）：无边框窗同样支持 DWMWCP_ROUND。
        非 Win11 / 调用失败一律静默降级为方角；最大化时 DWM 自动回方角（预期行为）。"""
        try:
            if sys.platform != "win32":
                return
            # v4.122.1：winId() 首次调用即强制创建原生句柄并返回，不必先调一次「触发」再取一次
            hwnd = int(self.winId())
            if not hwnd:
                return
            DWMWA_WINDOW_CORNER_PREFERENCE = 33
            DWMWCP_ROUND = 2  # 圆角（WIN11 自绘小圆角，非大弧度）
            pref = ctypes.c_int(DWMWCP_ROUND)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass  # 圆角纯属视觉增强，绝不能影响主流程

    def _fit_window_to_screen(self):
        """初始尺寸自适应屏幕可用区域并居中，并限制在舒适范围内便于用户后续手动缩放。

        无边框窗口默认取屏幕可用区的 ~82%（宽上限 1280、高上限 820），既不写死满屏，
        也留出边缘便于用户拖拽四边/四角缩放（见 _EdgeResizeFilter）。
        """
        try:
            scr = QApplication.primaryScreen()
            if scr is not None:
                avail = scr.availableGeometry()
                aw, ah = avail.width(), avail.height()
                if aw > 0 and ah > 0:
                    w = min(1280, max(960, int(aw * 0.82)))
                    h = min(820, max(620, int(ah * 0.85)))
                    self.resize(w, h)
                    x = avail.x() + max(0, (aw - w) // 2)
                    y = avail.y() + max(0, (ah - h) // 2)
                    self.move(x, y)
                    return
        except Exception as e:
            log.warning("自适应屏幕尺寸失败，使用默认尺寸: %s", e)
        # 兜底：无屏幕信息或异常时回退到固定尺寸
        self.resize(1280, 820)

    # ============ 对话页（会话头 + 聊天视图 + 输入区 + 交付物）============
    def _build_chat_page(self):
        """对话页：左聊天列（会话头/视图/输入）+ 右交付物(260)。"""
        split = QSplitter(Qt.Horizontal)
        split.setStyleSheet("QSplitter{background:transparent;border:none;}")
        split.setHandleWidth(0)

        # ---- 左：聊天列 ----
        chat_col = QWidget()
        self.chat_col = chat_col   # v4.204.0：toast 浮层的宿主
        chat_col.setStyleSheet(f"background:{THEME['bg']};")
        cc_lay = QVBoxLayout(chat_col)
        cc_lay.setContentsMargins(0, 0, 0, 0)
        cc_lay.setSpacing(0)

        # 会话头
        header = QWidget()
        header.setFixedHeight(56)
        header.setStyleSheet(f"background:{THEME['bg']};border-bottom:1px solid {THEME['border']};")
        hb = QHBoxLayout(header)
        hb.setContentsMargins(16, 0, 12, 0)
        hb.setSpacing(8)

        self.chat_session_title = QPushButton()
        self.chat_session_title.setFixedHeight(34)
        self.chat_session_title.setMinimumWidth(160)
        self.chat_session_title.setMaximumWidth(360)
        self.chat_session_title.setCursor(Qt.PointingHandCursor)
        self.chat_session_title.setToolTip("打开完整会话管理")
        self.chat_session_title.setStyleSheet(
            f"QPushButton{{background:transparent;border:none;color:{THEME['text']};"
            f"font-size:{THEME['font_title']};font-weight:600;text-align:left;padding:0 4px;}}"
            f"QPushButton:hover{{color:{THEME['accent']};}}")
        self.chat_session_title.clicked.connect(self._open_session_manager)
        hb.addWidget(self.chat_session_title)

        # 旧下拉仍作为兼容数据源保留（既有会话测试/外部调用不破坏），但不占顶栏。
        self.session_combo = _NoWheelCombo()
        self.session_combo.setFixedHeight(32)
        self.session_combo.setMinimumWidth(160)
        self.session_combo.setStyleSheet(
            f"QComboBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}"
            f"QComboBox:hover{{border-color:{THEME['border_hover']};}}"
            f"QComboBox:focus{{border:1px solid {THEME['accent']};}}"
            f"QComboBox::drop-down{{border:none;width:20px;}}")
        self.session_combo.currentIndexChanged.connect(self._on_session_combo)
        self.session_combo.setVisible(False)

        # v4.300.0：新建与历史会话归侧栏；顶栏只留当前标题、会话管理和更多。
        # 重命名/删除仍在溢出菜单与侧栏右键中，功能入口不减少。

        mgr_btn = QPushButton()
        mgr_btn.setFixedSize(32, 32)
        mgr_btn.setToolTip("会话管理")
        mgr_btn.setIcon(_nav_icon_qicon("清单", THEME["dim"], 15))
        mgr_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['card']};"
            f"border:1px solid {THEME['border']};border-radius:8px;padding:0;}}"
            f"QPushButton:hover{{border-color:{THEME['accent']};}}")
        mgr_btn.clicked.connect(self._open_session_manager)
        hb.addWidget(mgr_btn)

        # 麦克风选择
        self.mic_combo = _NoWheelCombo()
        self.mic_combo.setFixedHeight(32)
        self.mic_combo.setMinimumWidth(150)
        self.mic_combo.setStyleSheet(
            f"QComboBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 8px;font-size:12px;color:{THEME['dim']};}}"
            f"QComboBox:hover{{border-color:{THEME['border_hover']};}}")
        # v4.96：麦克风选择从 header 移除，节省空间（实例保留供 _fill_mics/_get_selected_mic 使用）
        # hb.addWidget(self.mic_combo)

        # 刷新麦克风按钮（实例保留，不在 header 显示）
        self.mic_refresh_btn = QPushButton()
        self.mic_refresh_btn.setFixedHeight(32)
        self.mic_refresh_btn.setFixedWidth(32)
        self.mic_refresh_btn.setToolTip("刷新麦克风列表")
        self.mic_refresh_btn.setIcon(_nav_icon_qicon("刷新", THEME["dim"], 15))
        self.mic_refresh_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['card']};"
            f"border:1px solid {THEME['border']};border-radius:8px;padding:0;}}"
            f"QPushButton:hover{{border-color:{THEME['border_hover']};}}")
        self.mic_refresh_btn.clicked.connect(self._fill_mics)
        # hb.addWidget(self.mic_refresh_btn)

        # 朗读开关仍要有实例（on_toggle_speech 会改它的样式），但不占顶栏。
        self.speech_chk = QPushButton(self)
        self.speech_chk.setFixedSize(32, 32)
        self.speech_chk.setToolTip("语音朗读开关")
        self.speech_chk.setCheckable(True)
        self.speech_chk.setChecked(self.speech_enabled)
        self.speech_chk.clicked.connect(self.on_toggle_speech)
        self.speech_chk.hide()
        self._style_voice_switch(self.speech_chk, self.speech_enabled)

        hb.addStretch(1)

        # v4.264.0：技能 / 市场 / 工作流 / 导出 / 朗读收进「⋯」，顶栏只留会话。
        self._chat_overflow_btn = QPushButton("⋯")
        self._chat_overflow_btn.setFixedSize(32, 32)
        self._chat_overflow_btn.setToolTip("更多：朗读、技能、市场、工作流、导出")
        self._chat_overflow_btn.setCursor(Qt.PointingHandCursor)
        self._chat_overflow_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['card']};"
            f"border:1px solid {THEME['border']};border-radius:8px;padding:0;"
            f"color:{THEME['text']};font-size:16px;font-weight:600;}}"
            f"QPushButton:hover{{border-color:{THEME['accent']};}}")
        self._chat_overflow_btn.clicked.connect(self._open_chat_overflow)
        hb.addWidget(self._chat_overflow_btn)

        self.dv_expand_btn = QPushButton("⟨ 交付物")
        self.dv_expand_btn.setFixedHeight(32)
        self.dv_expand_btn.setVisible(False)
        self.dv_expand_btn.setStyleSheet(
            f"QPushButton{{background:transparent;border:1px solid {THEME['border']};"
            f"border-radius:8px;color:{THEME['dim']};font-size:12px;padding:0 12px;}}"
            f"QPushButton:hover{{background:{THEME['panel2']};color:{THEME['text']};}}")
        self.dv_expand_btn.clicked.connect(self._toggle_deliverables)
        hb.addWidget(self.dv_expand_btn)

        cc_lay.addWidget(header)

        # 聊天视图占位容器（v4.156 启动提速）：ChatWebView 内部 setHtml 会拉起
        # QWebEngineView 渲染进程，固有成本 ~200ms，此前同步跑在 __init__ 里计入
        # window_shown。setHtml 本就异步、首屏本来就有空白期，故延迟到 show() 之后
        # 在 _build_chat_view() 创建真实视图；这里先放空容器撑住 stretch=1 布局，
        # 避免占位缺失导致聊天列塌缩/输入区顶到顶部。
        self.chat_container = QWidget()
        self.chat_container.setObjectName("chat_placeholder")
        self.chat_container.setStyleSheet(f"background:{THEME['bg']};")
        cc_lay.addWidget(self.chat_container, 1)
        # 记录聊天列布局，延迟创建后用于把占位容器替换成真实视图
        self.chat_col_lay = cc_lay

        # 输入区（v4.204.0：存引用，供 toast 避让 —— 浮层不能遮住输入框）
        self.input_area = self._build_input_area()
        cc_lay.addWidget(self.input_area)

        # v4.109：模型下拉填充（必须在 _build_input_area 建好 combo 之后）
        self._fill_model_combo()

        # v4.152 启动提速：麦克风列表填充**移到 show 之后**（_post_show_init）。
        # 它会探测录音设备 → 触发 sounddevice+numpy 加载（实测数百 ms），与「窗口
        # 能不能显示」毫无关系。原注释「必须在 status_label 建好之后」在延迟后
        # 反而更稳 —— 那时包括 status_label 在内的所有控件都已建好。
        # self._fill_mics()

        split.addWidget(chat_col)
        split.setStretchFactor(0, 1)

        # ---- 右：交付物 ----
        self._build_deliverables()
        split.addWidget(self.deliverables)
        split.setStretchFactor(1, 0)
        split.setSizes([980, 260])

        chat_layout = QVBoxLayout(self.chat_page)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(0)
        chat_layout.addWidget(split)

    # ---------- v4.109 模型选择下拉（Auto 智能路由 / 手动锁定档位） ----------
    def _fill_model_combo(self):
        """填充下拉：Auto + 主模型 + 各 model_profiles 档位。

        - Auto（默认）：走原有智能路由，行为与 v4.108 完全一致。
        - 主模型：锁定 cfg 的 base_url/model/api_key。
        - 各 profile：锁定该档位；未填 api_key 的档位列出但**禁用**，
          避免选中后静默失败（也能让大哥看到"去设置里填 key 就能用"）。
        选择持久化到 config.json 的 model_lock，重启保持。
        """
        # 注意：必须叫 chat_model_combo。设置弹层里还有一个同名的 self.model_combo
        # （_build_settings_popup 内创建，__init__ 在其后执行会覆盖本引用），
        # 复用会导致输入区下拉变孤儿控件、且路由读到设置弹层的值。
        if not hasattr(self, "chat_model_combo"):
            return
        cfg = self.cfg or {}
        self.chat_model_combo.blockSignals(True)
        try:
            self.chat_model_combo.clear()
            # v4.149.0：**Auto 标签里直接写出主模型是谁、复杂升到谁**。
            # 此前只写「Auto · 智能路由」，主模型被静默换掉（09-06→09-14 一直跑智谱 GLM）
            # 在界面上完全看不出来 —— 可见性缺口本身就是这次事故的一半。
            _rt = cfg.get("model_routing") or {}
            _cx = ""
            if _rt.get("enabled", True) and _rt.get("complex_model"):
                _cx = " → 复杂升 %s" % _rt["complex_model"]
            self.chat_model_combo.addItem(
                "Auto · 智能路由（主模型 %s%s）" % (cfg.get("model") or "未设置", _cx), "")
            self.chat_model_combo.addItem("主模型 · %s" % (cfg.get("model") or "未设置"),
                                          "__main__")
            for name, prof in (cfg.get("model_profiles") or {}).items():
                prof = prof or {}
                ok = bool(prof.get("api_key")) and bool(prof.get("model")) and bool(prof.get("base_url"))
                label = "%s · %s" % (name, prof.get("model") or "未设置")
                # v4.128：Agnes 系模型当前官方限免（刊例价非 0），标注「限免」不写死免费
                try:
                    import agnes_text as _at
                    if _at.is_agnes_text_model(prof.get("model", "")):
                        label += "（限免）"
                except Exception:
                    pass
                if not ok:
                    label += "（未配置 Key）"
                idx = self.chat_model_combo.addItem(label, name)
                if not ok:
                    try:
                        self.chat_model_combo.model().item(idx).setEnabled(False)
                    except Exception:
                        pass
            # 恢复上次选择（锁定档位若已不存在则安全回落 Auto）
            saved = cfg.get("model_lock", "") or ""
            target = 0
            for i in range(self.chat_model_combo.count()):
                if self.chat_model_combo.itemData(i) == saved:
                    target = i
                    break
            self.chat_model_combo.setCurrentIndex(target)
            self._model_lock = self.chat_model_combo.itemData(target) or ""
        finally:
            self.chat_model_combo.blockSignals(False)

    def _on_model_combo_changed(self, idx):
        """下拉切换：写入 self._model_lock 并持久化。Auto 时清空锁定。"""
        try:
            val = self.chat_model_combo.itemData(idx)
        except Exception:
            return
        val = val or ""
        self._model_lock = val
        try:
            self.cfg["model_lock"] = val
            import config as _cfg
            _cfg.save_config(self.cfg)
        except Exception as e:
            log.warning("保存 model_lock 失败: %s", e)
        try:
            name = (self.chat_model_combo.itemText(idx) or "").strip()
            if val:
                self.status_label.setText("已锁定模型：%s（Auto 路由已停用）" % name)
            else:
                self.status_label.setText("模型：Auto 智能路由")
        except Exception:
            pass

    # ===== v4.128：Agnes 文本模型设置（军团 / 导演台文本环节）=====
    def _save_agnes_text_cfg(self, **fields):
        """写回 config.json（与 model_lock 同口径，任何异常只记日志不打断 UI）。"""
        try:
            for k, v in fields.items():
                self.cfg[k] = v
            import config as _cfg
            _cfg.save_config(self.cfg)
            return True
        except Exception as e:
            log.warning("保存 Agnes 文本模型配置失败: %s", e)
            return False

    def _on_agnes_text_model_changed(self, idx):
        try:
            val = self.agnes_text_combo.itemData(idx) or "agnes-2.5-flash"
        except Exception:
            return
        self._save_agnes_text_cfg(agnes_text_model=val)
        try:
            self.status_label.setText("Agnes 文本模型：%s" % self.agnes_text_combo.itemText(idx))
        except Exception:
            pass

    def _on_agnes_fallback_changed(self, state):
        self._save_agnes_text_cfg(agnes_text_fallback=bool(state))

    def _on_agnes_thinking_changed(self, state):
        self._save_agnes_text_cfg(agnes_thinking_enabled=bool(state))

    def _refresh_agnes_stats(self):
        """回退率统计 + 不稳定提示（界面提示，不改代码行为）。"""
        try:
            import agnes_text as _at
            s = _at.stats()
            txt = "本次运行：调用 %d 次，回退 %d 次（总回退率 %d%%）" % (
                s["calls"], s["fallbacks"], int(round(s["rate"] * 100)))
            hint = _at.unstable_hint()
            if hint:
                txt += "\n⚠️ " + hint
            self.agnes_stats_lbl.setText(txt)
        except Exception:
            try:
                self.agnes_stats_lbl.setText("")
            except Exception:
                pass

    def _build_input_area(self):
        """输入区卡片：状态/技能条 + 附件 + 输入框 + 发送。"""
        from theme_qss import label_body, label_second
        input_area = QWidget()
        input_area.setStyleSheet(f"background:{THEME['bg']};")
        ia_lay = QVBoxLayout(input_area)
        ia_lay.setContentsMargins(20, 8, 20, 20)
        ia_lay.setSpacing(8)

        # v4.264.0：工具进度单行（默认不往气泡里刷工具卡）+ 人话三档 + 信任徽章
        self._tool_prog_state = {"total": 0, "done": 0, "running": "", "log": []}
        self._tool_progress = QFrame()
        self._tool_progress.setVisible(False)
        self._tool_progress.setStyleSheet(
            f"QFrame{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:10px;}}")
        tp = QVBoxLayout(self._tool_progress)
        tp.setContentsMargins(12, 6, 12, 6)
        tp.setSpacing(4)
        tp_row = QHBoxLayout()
        tp_row.setSpacing(8)
        self._tool_progress_label = QLabel("")
        self._tool_progress_label.setStyleSheet(
            label_body() + "background:transparent;")
        tp_row.addWidget(self._tool_progress_label, 1)
        self._tool_detail_btn = QPushButton("细节")
        self._tool_detail_btn.setFixedHeight(32)
        self._tool_detail_btn.setCursor(Qt.PointingHandCursor)
        self._tool_detail_btn.setStyleSheet(
            f"QPushButton{{background:transparent;border:none;color:{THEME['accent']};"
            f"font-size:12px;padding:0 8px;}}"
            f"QPushButton:hover{{color:{THEME['accent_hover']};}}")
        self._tool_detail_btn.clicked.connect(self._toggle_tool_progress_detail)
        tp_row.addWidget(self._tool_detail_btn)
        tp.addLayout(tp_row)
        self._tool_progress_detail = QLabel("")
        self._tool_progress_detail.setWordWrap(True)
        self._tool_progress_detail.setVisible(False)
        self._tool_progress_detail.setStyleSheet(
            label_second() + "background:transparent;")
        tp.addWidget(self._tool_progress_detail)
        ia_lay.addWidget(self._tool_progress)
        # v4.291.0：长任务期间追加消息的三选一条（默认隐藏）
        self._build_pending_bar(ia_lay)

        persona_row = QHBoxLayout()
        persona_row.setSpacing(8)
        self.persona_combo = _NoWheelCombo()
        self.persona_combo.setFixedHeight(32)
        self.persona_combo.setMinimumWidth(160)
        self.persona_combo.setToolTip("只聊天 / 助手做事（推荐）/ 尽量自己做")
        self._fill_persona_combo(self.persona_combo)
        self.persona_combo.activated.connect(self._on_persona_picked)
        persona_row.addWidget(self.persona_combo, 0)
        self.trust_badge_btn = QPushButton("少确认  ×")
        self.trust_badge_btn.setFixedHeight(32)
        self.trust_badge_btn.setVisible(False)
        self.trust_badge_btn.setCursor(Qt.PointingHandCursor)
        self.trust_badge_btn.setToolTip("本会话正在少问。点一下收回，之后危险操作会再问你。")
        self.trust_badge_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:16px;color:{THEME['dim']};font-size:12px;padding:0 12px;}}"
            f"QPushButton:hover{{border-color:{THEME['danger']};color:{THEME['danger']};}}")
        self.trust_badge_btn.clicked.connect(self._revoke_session_trust)
        persona_row.addWidget(self.trust_badge_btn, 0)
        # v4.291.0：普通回答 / 执行任务的入口状态，自动切换时徽章直接变色
        self._build_route_badge(persona_row)
        persona_row.addStretch(1)
        ia_lay.addLayout(persona_row)

        # v4.109：状态行 = 左状态文字 + 右模型选择（Auto 智能路由 / 手动锁定档位）
        _top_row = QWidget()
        _top_lay = QHBoxLayout(_top_row)
        _top_lay.setContentsMargins(0, 0, 0, 0)
        _top_lay.setSpacing(8)
        self.status_label = QLabel("")
        self.status_label.setStyleSheet(
            # v4.197.0：字号 11→12 后 min-height 必须同步抬到 16px，
            # 否则 12px 字（实际行高约 15-16px）会被 12px 容器裁掉底部 ——
            # 提字号反而更难读。
            f"color:{THEME['faint']};font-size:{THEME['font_micro']};min-height:16px;")
        _top_lay.addWidget(self.status_label, 1)
        self.chat_model_combo = _NoWheelCombo()
        self.chat_model_combo.setFixedHeight(28)
        self.chat_model_combo.setMinimumWidth(150)
        self.chat_model_combo.setMaximumWidth(280)
        self.chat_model_combo.setToolTip(
            "Auto = 智能路由（默认：轻量走 Agnes，工具/复杂任务自动升舱 DeepSeek）\n"
            "其他选项 = 手动锁定，本轮起全程只用该模型，不再自动切换")
        self.chat_model_combo.setStyleSheet(
            f"QComboBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:6px;padding:4px 8px;font-size:{THEME['font_micro']};color:{THEME['dim']};}}"
            f"QComboBox:hover{{border-color:{THEME['border_hover']};}}"
            f"QComboBox:focus{{border:1px solid {THEME['accent']};}}"
            f"QComboBox::drop-down{{border:none;width:18px;}}"
            f"QComboBox QAbstractItemView{{background:{THEME['card']};"
            f"border:1px solid {THEME['border']};"
            f"selection-background-color:{THEME['accent']};}}")
        # v4.149.0：currentIndexChanged → activated。前者连滚轮滑过/键盘上下/
        # 程序化 setCurrentIndex 都会触发 `_on_model_combo_changed` 把 model_lock
        # 写进 config.json（等于静默锁死档位、Auto 路由被绕过）；activated 只在
        # 用户真选时发出，语义正确且与设置弹层口径一致。
        self.chat_model_combo.activated.connect(self._on_model_combo_changed)
        _top_lay.addWidget(self.chat_model_combo, 0)
        ia_lay.addWidget(_top_row)

        self.skill_bar = QWidget()
        self.skill_bar.setVisible(False)
        skb_lay = QHBoxLayout(self.skill_bar)
        skb_lay.setContentsMargins(4, 0, 4, 0)
        skb_lay.setSpacing(8)
        self.skill_name_label = QLabel("")
        self.skill_name_label.setStyleSheet(
            label_second(color_key="accent2", weight="semibold"))
        skb_lay.addWidget(self.skill_name_label)
        skb_lay.addStretch(1)
        skill_clear_btn = QPushButton("取消技能")
        skill_clear_btn.setStyleSheet(
            f"QPushButton{{background:transparent;border:none;color:{THEME['faint']};font-size:12px;}}"
            f"QPushButton:hover{{color:{THEME['danger']};}}")
        skill_clear_btn.clicked.connect(self._clear_skill)
        skb_lay.addWidget(skill_clear_btn)
        ia_lay.addWidget(self.skill_bar)

        input_frame = QFrame()
        # v4.112 UI 美化：输入卡 = 白底悬浮卡 + 16px 大圆角 + 柔和阴影边。
        # Qt QSS 不支持 :focus-within（旧写法无效已移除），焦点反馈改由
        # _on_input_focus 联动边框色实现。
        input_frame.setObjectName("inputCard")
        input_frame.setStyleSheet(
            f"QFrame#inputCard{{"
            f"background:{THEME['surface']};"
            f"border:1.5px solid {THEME['border']};"
            f"border-radius:16px;"
            f"padding:4px 8px;"
            f"margin:0;"
            f"}}")
        self._input_frame = input_frame  # 供焦点联动换边框色
        ifl = QHBoxLayout(input_frame)
        ifl.setContentsMargins(8, 8, 8, 8)
        ifl.setSpacing(8)

        attach_btn = QPushButton("+")
        attach_btn.setFixedSize(34, 34)
        attach_btn.setToolTip("选择文件（拖拽也支持）")
        attach_btn.setCursor(Qt.PointingHandCursor)
        attach_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['panel2']};color:{THEME['dim']};"
            f"border:none;border-radius:17px;font-size:17px;font-weight:500;}}"
            f"QPushButton:hover{{background:{THEME['card_blue_bg']};color:{THEME['accent']};}}")
        attach_btn.clicked.connect(self._on_attach_file)
        ifl.addWidget(attach_btn, 0, Qt.AlignBottom)

        self.input_box = MultiLineInput()
        # v4.198.0：操作提示从状态条搬到这里 —— 用户视线落在输入框，说明才有用
        self.input_box.setPlaceholderText("输入自然语言指令…（Enter 发送 · Shift+Enter 换行）")
        self.input_box.sendRequested.connect(self.send)
        # v4.189：关 QTextEdit 默认拖放（拖文件只会插 URL 文本），统一由
        # ChatWindow.dropEvent 处理（拖进输入区 = 加附件；拖文本仍可插入）。
        self.input_box.setAcceptDrops(False)
        self.input_box.setStyleSheet(
            f"QTextEdit{{background:transparent;border:none;padding:8px 4px;"
            f"font-size:{THEME['font_input']};color:{THEME['text']};line-height:1.5;}}"
            f"QTextEdit:focus{{outline:none;}}")
        self.input_box.textChanged.connect(self._on_input_changed)
        # 焦点进入/离开 → 输入卡边框高亮（替代不生效的 :focus-within）
        self.input_box.installEventFilter(self)
        ifl.addWidget(self.input_box, 1)

        # 按住说话（实时语音输入）
        self.talk_btn = QPushButton("按住说话")
        self.talk_btn.setFixedHeight(34)
        self.talk_btn.setStyleSheet(
            f"QPushButton{{background:transparent;color:{THEME['dim']};"
            f"border:none;border-radius:17px;font-size:13px;padding:0 8px;}}"
            f"QPushButton:hover{{background:{THEME['panel2']};color:{THEME['text']};}}"
            f"QPushButton:pressed{{background:{THEME['accent']};color:white;}}")
        self.talk_btn.pressed.connect(self._start_talk)
        self.talk_btn.released.connect(self._stop_talk)
        ifl.addWidget(self.talk_btn, 0, Qt.AlignBottom)

        self.send_btn = QPushButton("↑")
        self.send_btn.setFixedSize(34, 34)
        self.send_btn.setEnabled(False)
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['accent']};color:white;"
            f"border:none;border-radius:17px;font-size:16px;font-weight:600;}}"
            f"QPushButton:hover{{background:{THEME['accent_hover']};}}"
            f"QPushButton:disabled{{background:{THEME['border']};color:{THEME['faint']};}}")
        self.send_btn.clicked.connect(self.send)
        ifl.addWidget(self.send_btn, 0, Qt.AlignBottom)

        # 停止按钮（Agent 执行中可见，随时中止等待中的轮次/工具）
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setFixedHeight(34)
        self.stop_btn.setFixedWidth(60)
        self.stop_btn.setVisible(False)
        self.stop_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['danger']};color:white;"
            f"border:none;border-radius:17px;font-size:13px;font-weight:600;}}"
            f"QPushButton:hover{{background:{THEME['btn_delete_hover']};}}"
            f"QPushButton:disabled{{background:{THEME['border']};color:{THEME['faint']};}}")
        self.stop_btn.clicked.connect(self._request_agent_stop)
        ifl.addWidget(self.stop_btn, 0, Qt.AlignBottom)

        # v4.101：任务暂停后「继续上次任务」入口（普通 Agent 断点续传）
        self.resume_agent_btn = QPushButton("继续上次任务")
        self.resume_agent_btn.setFixedHeight(34)
        self.resume_agent_btn.setFixedWidth(120)
        self.resume_agent_btn.setVisible(False)
        self.resume_agent_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['accent']};color:white;"
            f"border:none;border-radius:17px;font-size:13px;font-weight:600;}}"
            f"QPushButton:hover{{background:{THEME['accent_hover']};}}")
        self.resume_agent_btn.clicked.connect(self._resume_agent_task)
        ifl.addWidget(self.resume_agent_btn, 0, Qt.AlignBottom)

        ia_lay.addWidget(input_frame)

        input_hint = QLabel("Enter 发送 · Shift+Enter 换行")
        input_hint.setStyleSheet(f"color:{THEME['placeholder']};font-size:{THEME['font_micro']};padding-left:8px;")
        ia_lay.addWidget(input_hint)

        # 下拉默认停在第一项「只聊天」。这里按已经对齐过的 agent / 权限档拨回去。
        self._sync_persona_widgets()
        return input_area

    def eventFilter(self, obj, event):
        """v4.305.0 F-08：唯一的事件过滤器——合并输入框焦点联动 + 搜索框快捷键。

        旧代码此处与类尾各有一个 eventFilter，后者静默覆盖前者，导致输入框
        聚焦时边框不变色（焦点联动死代码）。现两段逻辑合一，同类仅此一个定义。
        """
        from PySide6.QtCore import QEvent
        if getattr(self, "_input_frame", None) is not None and obj is getattr(self, "input_box", None):
            if event.type() == QEvent.FocusIn:
                self._input_frame.setStyleSheet(
                    f"QFrame#inputCard{{background:{THEME['surface']};"
                    f"border:1.5px solid {THEME['accent']};border-radius:16px;padding:4px 8px;margin:0;}}")
            elif event.type() == QEvent.FocusOut:
                self._input_frame.setStyleSheet(
                    f"QFrame#inputCard{{background:{THEME['surface']};"
                    f"border:1.5px solid {THEME['border']};border-radius:16px;padding:4px 8px;margin:0;}}")
        # v4.75 搜索框：Enter=搜索/下一处，Shift+Enter=上一处，Esc=清除
        if obj is getattr(self, "search_box", None) and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._search_nav(1 if not (event.modifiers() & Qt.ShiftModifier) else -1)
                return True
            if key == Qt.Key_Escape:
                self.search_box.clear()
                self._search_in_chat()
                return True
        return super().eventFilter(obj, event)

    # ============ 实时语音（移植自数字分身）============
    def _style_voice_switch(self, btn, on):
        """语音开关视觉态：开=蓝底白喇叭图标，关=灰底弱化图标。"""
        btn.setIcon(_nav_icon_qicon("语音" if on else "静音",
                                    THEME["white"] if on else THEME["dim"], 15))
        if on:
            btn.setStyleSheet(
                f"QPushButton{{background:{THEME['accent']};border:none;"
                f"border-radius:8px;padding:0;}}")
        else:
            btn.setStyleSheet(
                f"QPushButton{{background:{THEME['card']};"
                f"border:1px solid {THEME['border']};border-radius:8px;"
                f"padding:0;}}")

    def _fill_mics(self):
        import tempfile as _tf
        diag = {}
        try:
            mics = voice_mod.detect_mics(diag=diag)
        except Exception as e:
            mics = []
            diag["exception"] = f"{type(e).__name__}: {e}"
        self.mic_combo.clear()
        # 写诊断日志到 %TEMP%/xiaochou_voice.log 便于排查
        try:
            logp = _tf.path.join(_tf.gettempdir(), "xiaochou_voice.log")
            with open(logp, "a", encoding="utf-8") as _lf:
                import datetime as _dt
                _lf.write(f"\n[{_dt.datetime.now():%H:%M:%S}] _fill_mics\n")
                for k, v in diag.items():
                    _lf.write(f"  {k}: {v}\n")
                _lf.write(f"  result: {mics}\n")
        except Exception:
            pass
        if mics:
            self.mic_combo.addItems(mics)
            self.status_label.setText(f"麦克风就绪：{mics[0]}")
        else:
            self.mic_combo.addItem("未检测到麦克风")
            # 在状态栏显示失败原因，方便用户/排查
            why = diag.get("exception") or (
                "ffmpeg 不存在" if not diag.get("ffmpeg_exists") else
                f"ffmpeg 返回空列表(rc={diag.get('returncode')}, stderr={diag.get('stderr_len')}B)")
            self.status_label.setText(f"⚠ 未检测到麦克风：{why}")

    def _current_mic(self):
        return self.mic_combo.currentText() if self.mic_combo.currentIndex() >= 0 else None

    def on_toggle_speech(self, checked):
        self.speech_enabled = bool(checked)
        self._style_voice_switch(self.speech_chk, self.speech_enabled)
        self.cfg.setdefault("voice", {})["speech_enabled"] = self.speech_enabled
        self._save_cfg()
        if not self.speech_enabled:
            self.audio_player.stop()  # 立即消声
        self.status_label.setText("🔊 语音朗读：开" if self.speech_enabled else "🔇 语音朗读：关")

    def _open_skill_manager(self):
        """呼出可视化技能管理器面板（按钮 / 托盘菜单 / Ctrl+Alt+S 共用）"""
        try:
            from skill_manager_ui import open_skill_manager
            open_skill_manager(self.cfg)
        except Exception as e:
            self.status_label.setText(f"技能管理器打开失败：{e}")

    def _open_skill_market(self):
        """呼出技能市场发现 UI（按钮 / 托盘菜单共用）"""
        try:
            from skill_market_ui import open_skill_market
            open_skill_market(self.cfg)
        except Exception as e:
            self.status_label.setText(f"技能市场打开失败：{e}")

    def _open_workflow_manager(self):
        """呼出工作流模板面板（按钮 / 托盘菜单 / Ctrl+Alt+W 共用）"""
        try:
            from workflow_manager_ui import open_workflow_manager
            open_workflow_manager(self.cfg, self)
        except Exception as e:
            self.status_label.setText(f"工作流模板打开失败：{e}")

    def _open_chat_overflow(self):
        """顶栏「⋯」：朗读、技能管理、技能市场、工作流、导出对话。"""
        menu = QMenu(self)
        speech = QAction("朗读回复", menu)
        speech.setCheckable(True)
        speech.setChecked(bool(self.speech_enabled))
        speech.triggered.connect(self.on_toggle_speech)
        menu.addAction(speech)
        menu.addAction("技能管理", self._open_skill_manager)
        menu.addAction("技能市场", self._open_skill_market)
        menu.addAction("工作流", self._open_workflow_manager)
        menu.addAction("导出对话", self.export_session)
        # v4.299.0：顶栏撤下的两个会话动作收进这里（原顶栏 32×32 小按钮）。
        menu.addSeparator()
        menu.addAction("重命名对话", self._rename_session)
        menu.addAction("删除当前对话", self._delete_active_session)
        btn = getattr(self, "_chat_overflow_btn", None)
        if btn is not None:
            menu.exec(btn.mapToGlobal(QPoint(0, btn.height())))
        else:
            menu.exec(self.mapToGlobal(QPoint(0, 0)))

    def export_diagnostic(self):
        """导出调试诊断包（设置页按钮 / 托盘菜单共用）"""
        try:
            from diagnostic_export import export_diagnostic_package
            export_diagnostic_package(self)
        except Exception as e:
            self.status_label.setText(f"诊断包导出失败：{e}")

    # v4.282.0：移除「连续对话(VAD)」模式。语音交互恢复为纯 push-to-talk——
    # 「按住说话」按钮按下录音、松开识别并发送；助手回复走直接 TTS 朗读。
    # v4.282.2：端点对话轮次机（voice_vad/voice_turn/voice_session）已整模块删除
    # （连同其专属测试/扰动/spec 登记/release_check 清单，防护判据并入
    # tests/test_voice_ptt_282.py D1~D5：死模块回流即红）。

    def _submit_asr(self, wav):
        try:
            self._task_asr = task_status.begin("speech", "语音识别")
            task_status.progress(self._task_asr, "识别中")
        except Exception:
            self._task_asr = ""
        if self._asr_thread and self._asr_thread.isRunning():
            self._asr_thread.terminate()
            self._spawn_thread(self._asr_thread)  # 审计修复 B2：terminate 异步，旧线程须持有到真退出
        sf = self.cfg.get("siliconflow", {})
        self._asr_thread = _ASRWorker(wav, sf)
        self._spawn_thread(self._asr_thread)
        self._asr_thread.sig_text.connect(self._on_asr_done)
        self._asr_thread.sig_error.connect(self._on_asr_error)
        self._asr_thread.start()

    def _start_talk(self):
        """按住说话：按下即开始录音，松开自动识别并发送（纯 push-to-talk，稳妥实用）。

        v4.282.0 回退：不再让端点检测(VAD)加载后把按钮劫持成「连续对话」模式——
        连续监听对噪声敏感、经常误触发，且会把助手自己的回读声当成插嘴，
        导致语音回复被静默丢弃。恢复用户熟悉的「按着讲话、松开发送」。
        """
        if self._busy:
            self.status_label.setText("上一条还在处理，稍等…")
            return
        if self._recording:
            return
        mic = self._current_mic()
        if not mic or mic == "未检测到麦克风":
            self.status_label.setText("没有可用麦克风，先选麦克风或直接打字")
            return
        self._recording = True
        try:
            self.rec_wav = self.recorder.start(mic=mic)
        except Exception as e:
            self._recording = False
            self.rec_wav = None
            self.status_label.setText(f"麦克风启动失败：{e}")
            return
        self.talk_btn.setText("🔴 聆听中…（松开结束）")
        self.status_label.setText(f"🔴 聆听中… 麦克风：{mic}")

    def _stop_talk(self):
        """松开按钮：停止录音并送去识别（纯 push-to-talk）。"""
        if self._busy:
            # 上一条还在处理：丢弃本次录音，但必须先停采集（否则麦克风/ffmpeg 残留）
            try:
                self.recorder.close()
            except Exception:
                pass
            self.rec_wav = None
            self._recording = False
            self.talk_btn.setText("按住说话")
            return
        if not self._recording:
            return
        self._recording = False
        self.talk_btn.setText("按住说话")
        if not self.rec_wav:
            # 按下即松开 / 没真正开始录音：直接恢复，不报错
            return
        self.status_label.setText("⏳ 语音识别中…")
        wav = self.recorder.stop()
        self.rec_wav = None
        if not wav:
            self.status_label.setText(f"没录到声音：{self.recorder.error or '未知'}")
            return
        self._submit_asr(wav)

    def _on_asr_done(self, text):
        # 可观测性：语音识别收口（不把识别出的原话写进状态文本）
        try:
            _tid = getattr(self, "_task_asr", "")
            if _tid:
                if text:
                    task_status.done(_tid)
                else:
                    task_status.fail(_tid, "没听清（无识别结果）", retryable=True)
                self._task_asr = ""
        except Exception:
            pass
        if not text:
            self.status_label.setText("没听清，再说一次 / 或直接打字")
            return
        self.input_box.setPlainText(text)
        self.send()

    def _on_asr_error(self, msg):
        # 可观测性：语音识别失败收口
        try:
            _tid = getattr(self, "_task_asr", "")
            if _tid:
                task_status.fail(_tid, msg, retryable=True)
                self._task_asr = ""
        except Exception:
            pass
        self.status_label.setText(f"语音识别失败：{msg}")

    def _speak(self, text):
        """若语音开关开，把助手回复合成为语音并播放（后台线程合成，主线程播放）。

        v4.282.0：回复一律走直接 TTS（`_TTSWorker` → `play_audio`），不再经过
        端点对话轮次机。旧「连续对话」模式会把助手自己的回读声误判为插嘴，
        `utterance_epoch` 自增导致回复 token 失配被整段丢弃（静默无语音）。
        """
        if not self.speech_enabled:
            return
        if not text or not text.strip():
            return
        if self._tts_thread and self._tts_thread.isRunning():
            self._tts_thread.terminate()
            self._spawn_thread(self._tts_thread)  # 审计修复 B4：旧线程持有到真退出
        tts = self.cfg.get("tts", {})
        if getattr(self, "_tts_degraded", False):
            return
        self._tts_thread = _TTSWorker(text, tts)
        self._spawn_thread(self._tts_thread)
        self._tts_thread.sig_mp3.connect(self.play_audio)
        self._tts_thread.sig_error.connect(self._on_tts_error)
        self._tts_thread.start()

    def play_audio(self, mp3):
        if not self.speech_enabled or not mp3 or not os.path.exists(mp3):
            return
        self.audio_player.setSource(QUrl.fromLocalFile(mp3))
        self.audio_player.play()

    def _on_tts_error(self, msg):
        """朗读失败：说一句人话，并在本轮先关掉朗读，避免每条回复都再失败一次。"""
        self._tts_fail_streak = getattr(self, "_tts_fail_streak", 0) + 1
        quota = voice_mod.tts_failure_is_quota(msg)
        if not (quota or self._tts_fail_streak >= 2):
            try:
                self.status_label.setText(voice_mod.tts_user_message(msg))
            except Exception:
                pass
            return
        if getattr(self, "_tts_degraded", False):
            return
        self._tts_degraded = True
        self.speech_enabled = False
        chk = getattr(self, "speech_chk", None)
        if chk is not None:
            try:
                chk.blockSignals(True)
                chk.setChecked(False)
                chk.blockSignals(False)
                self._style_voice_switch(chk, False)
            except Exception:
                pass
        try:
            self.status_label.setText(voice_mod.tts_user_message(msg))
        except Exception:
            pass

    def _notify_task_done(self, title, message):
        """v4.95 任务完成通知：托盘弹窗 + 语音播报（语音独立于对话语音开关，因是提醒非朗读）。"""
        try:
            tray = getattr(getattr(self, "tray_app", None), "tray", None)
            if tray is not None:
                tray.showMessage(title, message, QSystemTrayIcon.Information, 6000)
        except Exception as e:
            log.error("托盘通知失败: %s", e)
        # v4.317.0：自动化收尾不发语音——QMediaPlayer.play() 在主线程同步调，
        # WER 两次 AppHang 都载入音频/蓝牙栈，是卡死强线索。自动化无人值守，
        # 托盘 + 状态栏 + toast 已足够通知。普通对话朗读（_speak）不受此限。
        if not automation.should_speak_on_finish(
                bool(getattr(self, "speech_enabled", True)),
                bool(getattr(self, "_tts_degraded", False)),
                is_automation=True):
            return
        try:
            tts = self.cfg.get("tts", {})
            # 审计修复 B4：完成通知语音不得静默覆盖仍在跑的朗读线程（GC 崩溃），
            # 旧线程显式终止并持有到退出，再挂新线程。
            if self._tts_thread and self._tts_thread.isRunning():
                self._tts_thread.terminate()
                self._spawn_thread(self._tts_thread)
            self._tts_thread = _TTSWorker(message, tts)
            self._spawn_thread(self._tts_thread)
            self._tts_thread.sig_mp3.connect(self._play_notify_audio)
            self._tts_thread.sig_error.connect(self._on_tts_error)
            self._tts_thread.start()
        except Exception as e:
            log.error("语音提醒失败: %s", e)

    def _play_notify_audio(self, mp3):
        """播放提醒语音（不受对话语音开关限制）。"""
        if not mp3 or not os.path.exists(mp3):
            return
        try:
            self.audio_player.setSource(QUrl.fromLocalFile(mp3))
            self.audio_player.play()
        except Exception as e:
            log.error("播放提醒语音失败: %s", e)

    # ============ 状态条（24）============
    def _build_status_bar(self):
        self.status_bar = QWidget()
        # v4.198.0：24px 装不下 12px 字 + chip 内边距（字会被上下裁），抬到 28px
        self.status_bar.setFixedHeight(28)
        self.status_bar.setStyleSheet(
            f"background:{THEME['card']};border-top:1px solid {THEME['border']};")
        sb_lay = QHBoxLayout(self.status_bar)
        sb_lay.setContentsMargins(16, 0, 16, 0)
        sb_lay.setSpacing(12)
        self.conn_status = QLabel("● 已连接")
        self.conn_status.setStyleSheet(f"color:{THEME['ok']};font-size:{THEME['font_micro']};")
        sb_lay.addWidget(self.conn_status)
        # 可观测性：任务状态条（已接收/处理中/完成/失败原因 + 重试）
        self.task_strip = TaskStatusStrip(self.status_bar)
        sb_lay.addWidget(self.task_strip)
        self.task_strip.refresh()
        sb_lay.addStretch(1)
        # v4.198.0：计费信息是「要花钱」的信息，之前和状态条其它灰字一个样式、
        # 埋在最右下角，等于没有。给它 chip 底 + 深一档的字色，抬出来。
        token_label = QLabel("Agnes 免费 · DeepSeek 已订阅")
        token_label.setStyleSheet(
            f"color:{THEME['dim']};font-size:{THEME['font_micro']};"
            f"background:{THEME['bg']};border:1px solid {THEME['border']};"
            f"border-radius:10px;padding:3px 10px;")
        sb_lay.addWidget(token_label)
        # v4.198.0：「Enter 发送 · Shift+Enter 换行」是**操作说明**不是状态，
        # 放在状态条最右端没人看。已移进输入框 placeholder（视线落点在那儿）。

    # ============ 按钮样式 ============
    @staticmethod
    def _primary_btn_style():
        # v4.182.0 收编：真源在 theme_qss.btn_primary()（方法内惰性导入防循环依赖）
        from theme_qss import btn_primary
        return btn_primary()

    def _secondary_btn_style(self):
        # v4.182.0 收编：真源在 theme_qss.btn_secondary()
        from theme_qss import btn_secondary
        return btn_secondary()

    # ============ 浏览器扩展辅助 ============
    def _copy_ext_token(self):
        # v4.205.0：改走 toast —— 复制结果是一次性事件，弹在右下角比写进
        # 输入区上方的状态条更看得见（状态条在对话页，这里是设置页触发的）。
        tok = self.cfg.get("browser_bridge_token", "")
        if not tok:
            toast("配对码为空，重启小臭可重新生成", kind="warn")
            return
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(tok)
            toast("配对码已复制到剪贴板", kind="success")
        except Exception as e:
            toast("复制失败", kind="error", detail=_brief_err(e))

    def _open_path(self, path):
        """用系统默认程序打开文件/目录。"""
        import subprocess
        try:
            os.startfile(path) if os.name == "nt" else subprocess.run(
                ["open" if os.uname().sysname == "Darwin" else "xdg-open", path])
        except Exception as e:
            self.status_label.setText("打开失败：" + str(e))

    # ============ 编排页（小说一条龙）============
    def _build_orchestrate_page(self):
        # v4.152.2：**幂等** —— 内容改由「首次切页」补建（_ensure_lazy_page），
        # 但外部（验证脚本等）也可能显式调用；重复构建会把控件二次 addWidget 到同一页。
        from theme_qss import label_micro, label_second, label_title, label_title_xl
        if getattr(self, "_orchestrate_built", False):
            return
        self._orchestrate_built = True
        page = self.orchestrate_page
        lay = QVBoxLayout(page)
        lay.setContentsMargins(32, 24, 32, 24)
        lay.setSpacing(16)

        head = QLabel("小说一条龙 · 编排")
        head.setStyleSheet(label_title_xl())
        lay.addWidget(head)
        sub = QLabel("精简流水线（3Phase+2检查）：爆款雷达 → 选题验证 → 写手成稿 → 虚拟编辑审稿 → 终稿定稿"
                     "（节点间传递上文，结果写入下方日志）。短篇按「字数」一次性写满；长篇按章生成，"
                     "跑完点「续写下一章」出下一章。\n注意：爆款雷达出 3 个切入点后【会停下等你选定】，运行中可随时点「暂停/插入意见」改方向。")
        sub.setStyleSheet(label_second())
        lay.addWidget(sub)

        cfg_row = QHBoxLayout()
        self.orch_topic = QLineEdit()
        self.orch_topic.setPlaceholderText("输入小说主题，如：重生回到高考前")
        self.orch_topic.setFixedHeight(34)
        self.orch_topic.setStyleSheet(
            f"QLineEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}"
            f"QLineEdit:focus{{border:1px solid {THEME['accent']};}}")
        cfg_row.addWidget(self.orch_topic, 1)

        self.orch_len_type = _NoWheelCombo()
        self.orch_len_type.addItems(["短篇", "长篇"])
        self.orch_len_type.setFixedHeight(34)
        self.orch_len_type.setToolTip("短篇：一次性写完目标字数；长篇：按章生成，用「续写」出下一章")
        self.orch_len_type.setStyleSheet(
            f"QComboBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}")
        cfg_row.addWidget(self.orch_len_type)

        self.orch_words = QSpinBox()
        self.orch_words.setRange(300, 200000)
        self.orch_words.setSingleStep(500)
        self.orch_words.setValue(2000)
        self.orch_words.setSuffix(" 字")
        self.orch_words.setFixedHeight(34)
        self.orch_words.setToolTip("短篇=全文目标字数；长篇=每章目标字数")
        self.orch_words.setStyleSheet(
            f"QSpinBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}"
            f"QSpinBox:focus{{border:1px solid {THEME['accent']};}}")
        cfg_row.addWidget(self.orch_words)

        self.orch_platform = _NoWheelCombo()
        self.orch_platform.addItems(["番茄小说", "知乎", "公众号", "抖音", "头条"])
        self.orch_platform.setFixedHeight(34)
        self.orch_platform.setStyleSheet(
            f"QComboBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}")
        cfg_row.addWidget(self.orch_platform)

        self.orch_run_btn = QPushButton("开始生成")
        self.orch_run_btn.setFixedHeight(34)
        self.orch_run_btn.setStyleSheet(self._primary_btn_style())
        self.orch_run_btn.clicked.connect(self._run_orchestrate)
        cfg_row.addWidget(self.orch_run_btn)

        self.orch_continue_btn = QPushButton("续写下一章")
        self.orch_continue_btn.setFixedHeight(34)
        self.orch_continue_btn.setStyleSheet(self._secondary_btn_style())
        self.orch_continue_btn.setEnabled(False)
        self.orch_continue_btn.setToolTip("基于已生成底稿继续写（长篇出下一章 / 短篇扩写）")
        self.orch_continue_btn.clicked.connect(self._continue_orchestrate)
        cfg_row.addWidget(self.orch_continue_btn)

        self.orch_pause_btn = QPushButton("暂停/插入意见")
        self.orch_pause_btn.setFixedHeight(34)
        self.orch_pause_btn.setStyleSheet(self._secondary_btn_style())
        self.orch_pause_btn.setEnabled(False)
        self.orch_pause_btn.setToolTip("运行中请求在下一个阶段边界暂停，可插入修改意见")
        self.orch_pause_btn.clicked.connect(self._request_orch_pause)
        cfg_row.addWidget(self.orch_pause_btn)

        clear_btn = QPushButton("清空")
        clear_btn.setFixedHeight(34)
        clear_btn.setStyleSheet(self._secondary_btn_style())
        clear_btn.clicked.connect(lambda: self.orch_log.clear())
        cfg_row.addWidget(clear_btn)

        # v4.121：Agent 军团 —— 可自定义团队角色的多项目编排，与小说流水线并列，
        # 不局限于文案创作（数据层 legion.py / 执行器 legion_worker.py / 界面 legion_ui.py）
        legion_btn = QPushButton("⚔️ Agent 军团")
        legion_btn.setFixedHeight(34)
        legion_btn.setToolTip("自定义团队角色的多项目军团：自己配角色、分工、波次，不局限于文案")
        legion_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['panel2']};color:{THEME['accent']};"
            f"border:1px solid {THEME['accent']};border-radius:6px;padding:0 12px;}}")
        legion_btn.clicked.connect(self._open_legion)
        cfg_row.addWidget(legion_btn)
        lay.addLayout(cfg_row)

        node_colors = {"blue": THEME['accent'], "green": THEME['ok'],
                       "orange": THEME['warn'], "purple": THEME['accent2'],
                       "red": THEME['danger']}
        self.orch_node_status = []
        node_grid = QGridLayout()
        node_grid.setContentsMargins(0, 0, 0, 0)
        node_grid.setSpacing(12)
        for i, (name, color, brief) in enumerate(OrchestrateWorker.STAGES):
            card = QWidget()
            card.setStyleSheet(f"background:{THEME['card']};border:1px solid {THEME['border']};"
                               f"border-radius:10px;padding:12px 12px;")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(8, 8, 8, 8)
            cl.setSpacing(12)
            dot = QLabel("●")
            dot.setFixedSize(14, 14)
            dot.setStyleSheet(f"color:{node_colors[color]};font-size:12px;background:transparent;")
            cl.addWidget(dot)
            tl = QLabel(name)
            tl.setStyleSheet(f"{label_title()}background:transparent;")
            cl.addWidget(tl)
            st = QLabel("待运行")
            st.setStyleSheet(f"{label_micro()}background:transparent;")
            cl.addStretch(1)
            cl.addWidget(st)
            node_grid.addWidget(card, i // 3, i % 3)
            self.orch_node_status.append(st)
        lay.addLayout(node_grid)

        # —— 选题闸门：爆款雷达出选项后，展示让你选定（隐藏，需要时显示）——
        self.orch_choice_box = QGroupBox("① 爆款雷达已给出切入点，请选定（或自填）")
        self.orch_choice_box.setStyleSheet(
            f"QGroupBox{{background:{THEME['panel2']};border:1px solid {THEME['border_highlight']};"
            f"border-radius:10px;font-size:13px;font-weight:600;color:{THEME['text']};"
            f"padding:12px 12px;margin-top:8px;}}")
        cb_lay = QVBoxLayout(self.orch_choice_box)
        cb_lay.setSpacing(8)
        self.orch_choice_area = QWidget()
        self.orch_choice_area_lay = QVBoxLayout(self.orch_choice_area)
        self.orch_choice_area_lay.setContentsMargins(0, 0, 0, 0)
        self.orch_choice_area_lay.setSpacing(8)
        cb_lay.addWidget(self.orch_choice_area)
        custom_row = QHBoxLayout()
        self.orch_choice_custom = QLineEdit()
        self.orch_choice_custom.setPlaceholderText("都不满意？在此自填切入点方向，再点右侧按钮")
        self.orch_choice_custom.setFixedHeight(34)
        self.orch_choice_custom.setStyleSheet(
            f"QLineEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}")
        self.orch_choice_custom_btn = QPushButton("用我的输入")
        self.orch_choice_custom_btn.setFixedHeight(34)
        self.orch_choice_custom_btn.setStyleSheet(self._primary_btn_style())
        self.orch_choice_custom_btn.clicked.connect(self._on_orch_choice_custom)
        custom_row.addWidget(self.orch_choice_custom, 1)
        custom_row.addWidget(self.orch_choice_custom_btn)
        cb_lay.addLayout(custom_row)
        self.orch_choice_box.setVisible(False)
        lay.addWidget(self.orch_choice_box)

        # —— 中途暂停：插入修改意见的反馈框（隐藏，暂停时显示）——
        self.orch_pause_box = QGroupBox("已暂停 · 可插入修改意见，再继续")
        self.orch_pause_box.setStyleSheet(
            f"QGroupBox{{background:{THEME['panel2']};border:1px solid {THEME['warn']};"
            f"border-radius:10px;font-size:13px;font-weight:600;color:{THEME['text']};"
            f"padding:12px 12px;margin-top:8px;}}")
        pb_lay = QVBoxLayout(self.orch_pause_box)
        pb_lay.setSpacing(8)
        self.orch_pause_hint = QLabel("")
        self.orch_pause_hint.setStyleSheet(label_second())
        pb_lay.addWidget(self.orch_pause_hint)
        pf_row = QHBoxLayout()
        self.orch_feedback = QLineEdit()
        self.orch_feedback.setPlaceholderText("例如：第二主角动机再强点 / 换个大女主 / 节奏放慢…（留空则直接继续）")
        self.orch_feedback.setFixedHeight(34)
        self.orch_feedback.setStyleSheet(
            f"QLineEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}")
        self.orch_resume_btn = QPushButton("继续 ▶")
        self.orch_resume_btn.setFixedHeight(34)
        self.orch_resume_btn.setStyleSheet(self._primary_btn_style())
        self.orch_resume_btn.clicked.connect(self._on_orch_resume)
        pf_row.addWidget(self.orch_feedback, 1)
        pf_row.addWidget(self.orch_resume_btn)
        pb_lay.addLayout(pf_row)
        self.orch_pause_box.setVisible(False)
        lay.addWidget(self.orch_pause_box)

        self.orch_log = QTextEdit()
        self.orch_log.setReadOnly(True)
        self.orch_log.setStyleSheet(
            f"QTextEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:10px;padding:12px;font-size:13px;line-height:1.6;color:{THEME['text']};}}")
        lay.addWidget(self.orch_log, 1)

        # 断点恢复横幅（崩溃/强杀遗留的检查点，启动时提示续跑）
        self._orch_resume_banner = None
        self._scan_orch_resume()
        # 技能审核队列扫描（模型自动创建的技能待人工通过才生效）
        self._scan_skill_review()

    def _open_legion(self):
        """打开 Agent 军团（v4.135.0：优先切到内嵌页，内嵌不可用才回退独立窗口）。

        防御式 import：军团是新增旁路功能，模块加载/窗口构建失败只弹提示，
        绝不让异常冒泡到主窗口构造流程（旁路底线：自己死也不拖垮主程序）。
        """
        # v4.152：内嵌页的内容构建已推迟到 show 之后（启动提速）。这里**先确保
        # 它建好** —— 否则 `_legion_embedded` 仍是 None，会一路掉到下面的
        # 「独立窗口」回退分支，而那正是 v4.135 刻意消除的「两实例同写存档」。
        # 构建函数幂等，重复调用无害。
        self._build_legion_page()
        # 首选：内嵌页已就绪 → 直接切页（左导航同步高亮），不再弹独立窗口
        if getattr(self, "_legion_embedded", None) is not None:
            idx = getattr(self, "_legion_nav_idx", None)
            if idx is not None:
                self._switch_nav(idx)
                return
        # 回退：内嵌构建失败 → 独立窗口（旧行为）
        try:
            import legion_ui
        except Exception as e:
            try:
                QMessageBox.warning(self, "军团面板不可用", f"模块加载失败：{e}")
            except Exception:
                pass
            return
        try:
            if getattr(self, "_legion_win", None) is None:
                self._legion_win = legion_ui.LegionWindow(mw=self, parent=self)
            self._legion_win.show()
            self._legion_win.raise_()
            self._legion_win.activateWindow()
        except Exception as e:
            try:
                QMessageBox.warning(self, "军团面板打开失败", str(e))
            except Exception:
                pass

    def _run_orchestrate(self):
        topic = self.orch_topic.text().strip()
        if not topic:
            self.orch_log.setPlainText("请先填写小说主题。")
            return
        if getattr(self, "_orch_running", False):
            return
        self._orch_state = None  # 新小说，清空续写上下文
        worker = OrchestrateWorker(
            self, topic, self.orch_platform.currentText(),
            self.orch_len_type.currentText(), self.orch_words.value())
        self._start_orch_worker(worker)

    def _start_orch_worker(self, worker):
        """统一的 worker 接线 + 启动（开始生成 / 续写 / 断点恢复 共用）。"""
        self._orch_running = True
        self.orch_continue_btn.setEnabled(False)
        self.orch_run_btn.setText("取消生成")
        try:
            self.orch_run_btn.clicked.disconnect()
        except Exception:
            pass
        self.orch_run_btn.clicked.connect(self._cancel_orchestrate)
        self._orch_worker = worker
        self._orch_worker.stage.connect(lambda i, n: self.orch_node_status[i].setText(n))
        self._orch_worker.node_status.connect(self._on_orch_node_status)
        self._orch_worker.log.connect(lambda t: self.orch_log.insertPlainText(t))
        self._orch_worker.done.connect(self._on_orch_done)
        self._orch_worker.need_choice.connect(self._on_orch_need_choice)
        self._orch_worker.paused.connect(self._on_orch_paused)
        self.orch_pause_btn.setEnabled(True)
        self.orch_choice_box.setVisible(False)
        self.orch_pause_box.setVisible(False)
        self._orch_worker.start()

    def _on_orch_node_status(self, i, status):
        colors = {"running": THEME['tool_running'], "done": THEME['ok'], "error": THEME['danger']}
        text = {"running": "运行中…", "done": "完成", "error": "失败"}
        self.orch_node_status[i].setText(text.get(status, status))
        self.orch_node_status[i].setStyleSheet(
            f"font-size:12px;color:{colors.get(status, THEME['faint'])};background:transparent;")

    def _on_orch_done(self, msg):
        self._orch_running = False
        # v4.95：小说编排成功完成 → 托盘+语音通知
        if msg and "生成完成" in str(msg):
            self._notify_task_done("生成完成", "小说一条龙已生成完成")
        try:
            self.orch_run_btn.clicked.disconnect()
        except Exception:
            pass
        self.orch_run_btn.clicked.connect(self._run_orchestrate)
        self.orch_run_btn.setText("开始生成")
        self.orch_pause_btn.setEnabled(False)
        self.orch_choice_box.setVisible(False)
        self.orch_pause_box.setVisible(False)
        # 保存底稿上下文，供「续写」使用
        st = getattr(self._orch_worker, "final_state", None)
        if st:
            self._orch_state = st
            self.orch_continue_btn.setEnabled(True)
            self.orch_continue_btn.setText(
                "续写下一章" if st["length_type"] == "长篇" else "续写/扩写")
        # v4.101 断点续传：正常完成 → 删除检查点；用户取消 → 标记 paused 保留（可继续）
        try:
            tid = getattr(self._orch_worker, "task_id", None)
            if tid:
                if getattr(self._orch_worker, "_cancelled", False):
                    task_resume.mark_paused(self.cfg, tid)
                    self.orch_log.insertPlainText(
                        "⏸ 已取消（检查点已保留，重开 APP 或再次进入本页可继续，也可在横幅里丢弃）\n")
                else:
                    task_resume.mark_done(self.cfg, tid)
        except Exception:
            pass
        # D 项（轨迹记忆）：成功跑通则记录轨迹；并按配置（默认关）保守自动提炼经验库
        try:
            import trace_log
            w = self._orch_worker
            if w and msg and "生成完成" in msg:
                trace_log.capture_trace(self.cfg, {
                    "topic": w.topic,
                    "platform": w.platform,
                    "length_type": w.length_type,
                    "target_words": w.target_words,
                    "chosen_direction": (w._chosen_direction or "")[:300],
                    "chapter": w.chapter,
                    "stages": [s[0] for s in w.STAGES],
                    "stage_durations": getattr(w, "_stage_durations", {}),
                    "retry_count": getattr(w, "_retry_count", 0),
                    "final_words": len(w.full_draft or ""),
                    "outcome": "success",
                })
                if self.cfg.get("orch_trace_auto_refine", False):
                    trace_log.auto_refine_harness(
                        self.cfg, min_count=self.cfg.get("orch_trace_min_count", 3))
                trace_log.prune(self.cfg)
        except Exception:
            pass
        self.orch_log.insertPlainText(f"\n✅ {msg}\n")

    def _continue_orchestrate(self):
        """基于已生成底稿继续写：长篇出下一章，短篇扩写。"""
        if getattr(self, "_orch_running", False):
            return
        st = getattr(self, "_orch_state", None)
        if not st:
            self.orch_log.insertPlainText("⚠️ 还没有可续写的底稿，请先点「开始生成」。\n")
            return
        worker = OrchestrateWorker(
            self, st["topic"], st["platform"], st["length_type"],
            st["target_words"], prev_state=st)
        self._start_orch_worker(worker)

    def _resume_from_checkpoint(self, task_id):
        """断点恢复：从崩溃/强杀遗留的检查点继续跑（reattach）。"""
        cp = task_resume.load_checkpoint(self.cfg, task_id)
        if not cp:
            return
        if getattr(self, "_orch_running", False):
            return
        start = int(cp.get("stage", 0)) + 1
        worker = OrchestrateWorker(
            self, cp.get("topic", ""), cp.get("platform", "番茄小说"),
            cp.get("length_type", "短篇"), cp.get("target_words", 2000),
            prev_state=cp, task_id=task_id, start_stage=start)
        self._clear_resume_banner()
        self._start_orch_worker(worker)

    def _scan_orch_resume(self):
        """启动/进入编排页时扫描未完成的长任务检查点。

        若开启「自动续跑」(orch_auto_resume，默认 True)：重开 APP 即自动从断点继续，
        无需手动点「继续」（借鉴 Prime-Agent daemon 自动 reattach）。
        否则：弹「继续/丢弃」横幅等用户确认。
        """
        try:
            active = [c for c in task_resume.list_active(self.cfg)
                      if c.get("task_type") in (None, "orchestrate")]
        except Exception:
            return
        if not active:
            return
        if self.cfg.get("orch_auto_resume", True):
            tid = active[0].get("_task_id")
            self.orch_log.insertPlainText(
                "🔄 已自动恢复上次未完成的『小说一条龙』任务，从断点继续…\n")
            self._resume_from_checkpoint(tid)
        else:
            self._show_resume_banner(active[0])

    def _show_resume_banner(self, cp):
        from theme_qss import label_second
        self._clear_resume_banner()
        stage_idx = int(cp.get("stage", 0))
        stage_name = "未知"
        try:
            stage_name = OrchestrateWorker.STAGES[stage_idx][0]
        except Exception:
            pass
        updated = cp.get("updated", "")
        banner = QGroupBox("⏯ 检测到上次『小说一条龙』任务未跑完")
        banner.setStyleSheet(
            f"QGroupBox{{background:{THEME['panel2']};border:1px solid {THEME['accent']};"
            f"border-radius:10px;font-size:13px;font-weight:600;color:{THEME['text']};"
            f"padding:12px 12px;margin-top:8px;}}")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(12, 8, 12, 8)
        bl.setSpacing(12)
        info = QLabel(f"上次进行到「{stage_name}」阶段（{updated}），是否从断点继续？"
                      f"（已完成的阶段不会重跑）")
        info.setStyleSheet(f"{label_second('text')}background:transparent;")
        bl.addWidget(info, 1)
        auto_cb = QCheckBox("总是自动续跑")
        auto_cb.setChecked(bool(self.cfg.get("orch_auto_resume", True)))
        auto_cb.setStyleSheet(f"{label_second('text')}background:transparent;")
        auto_cb.setToolTip("开启后，崩溃/强杀重开 APP 会自动从断点继续，不再弹此确认")
        auto_cb.toggled.connect(lambda on: self._set_auto_resume(bool(on)))
        bl.addWidget(auto_cb)
        tid = cp.get("_task_id")
        resume_btn = QPushButton("继续 ▶")
        resume_btn.setFixedHeight(34)
        resume_btn.setStyleSheet(self._primary_btn_style())
        resume_btn.clicked.connect(lambda: self._resume_from_checkpoint(tid))
        bl.addWidget(resume_btn)
        discard_btn = QPushButton("丢弃")
        discard_btn.setFixedHeight(34)
        discard_btn.setStyleSheet(self._secondary_btn_style())
        discard_btn.clicked.connect(lambda: self._discard_resume(tid))
        bl.addWidget(discard_btn)
        self._orch_resume_banner = banner
        try:
            lay = self.orchestrate_page.layout()
            lay.insertWidget(1, banner)
        except Exception:
            pass

    def _discard_resume(self, task_id):
        try:
            task_resume.mark_done(self.cfg, task_id)
        except Exception:
            pass
        self._clear_resume_banner()

    def _set_auto_resume(self, on):
        """横幅勾选「总是自动续跑」→ 写入并持久化配置。"""
        try:
            self.cfg["orch_auto_resume"] = on
            config.save_config(self.cfg)
        except Exception:
            pass

    def _clear_resume_banner(self):
        b = getattr(self, "_orch_resume_banner", None)
        if b is not None:
            try:
                b.setParent(None)
                b.deleteLater()
            except Exception:
                pass
            self._orch_resume_banner = None

    def _cancel_orchestrate(self):
        """取消编排：唤醒所有挂起等待并请求 worker 停止。
        v4.101：取消 ≠ 丢弃——保留检查点（标记 paused），重开 APP/进编排页可继续。"""
        if getattr(self, "_orch_worker", None):
            self._orch_worker._cancelled = True
            self._orch_worker.release_locks()
        self.orch_pause_btn.setEnabled(False)
        self.orch_choice_box.setVisible(False)
        self.orch_pause_box.setVisible(False)
        self.orch_log.insertPlainText("\n⏹ 正在取消…\n")

    # ---- 选题闸门 / 中途暂停 交互 ----
    def _request_orch_pause(self):
        """请求 worker 在下一个阶段边界暂停，等待插入意见。"""
        w = getattr(self, "_orch_worker", None)
        if w and getattr(self, "_orch_running", False):
            w.request_pause()
            self.orch_log.insertPlainText("\n⏸ 已请求暂停，将在下一阶段边界挂起…\n")

    def _on_orch_need_choice(self, options, raw):
        """爆款雷达出选项：展示选项按钮让你选定（或自填）。"""
        # 清空旧按钮
        while self.orch_choice_area_lay.count():
            item = self.orch_choice_area_lay.takeAt(0)
            wgt = item.widget()
            if wgt:
                wgt.deleteLater()
        self._orch_choice_opts = list(options)
        for idx, opt in enumerate(options):
            btn = QPushButton(f"选项{idx+1}：{opt['label']}")
            btn.setStyleSheet(self._secondary_btn_style())
            btn.setFixedHeight(34)
            btn.clicked.connect(lambda _checked=False, i=idx: self._on_orch_choice(i))
            self.orch_choice_area_lay.addWidget(btn)
        self.orch_choice_box.setVisible(True)
        self.orch_pause_btn.setEnabled(False)
        self.orch_log.insertPlainText("\n🔘 请选择爆款雷达给出的切入点（或自填后点「用我的输入」）。\n")

    def _on_orch_choice(self, idx):
        w = getattr(self, "_orch_worker", None)
        if w:
            w.choose(idx)
        self.orch_choice_box.setVisible(False)
        self.orch_pause_btn.setEnabled(True)

    def _on_orch_choice_custom(self):
        text = self.orch_choice_custom.text().strip()
        if not text:
            self.orch_log.insertPlainText("⚠️ 自填内容为空，请先输入切入点方向。\n")
            return
        w = getattr(self, "_orch_worker", None)
        if w:
            w.choose_custom(text)
        self.orch_choice_box.setVisible(False)
        self.orch_pause_btn.setEnabled(True)

    def _on_orch_paused(self, label):
        """worker 在阶段边界暂停，展示反馈框。"""
        self.orch_pause_hint.setText(f"当前阶段：{label}")
        self.orch_feedback.setText("")
        self.orch_pause_box.setVisible(True)
        self.orch_pause_btn.setEnabled(False)

    def _on_orch_resume(self):
        w = getattr(self, "_orch_worker", None)
        if w:
            w.resume_with_feedback(self.orch_feedback.text())
        self.orch_pause_box.setVisible(False)
        self.orch_pause_btn.setEnabled(True)

    # ============ 生图页 ============
    def _build_image_page(self):
        # v4.152.2：幂等（同 _build_orchestrate_page）
        from theme_qss import label_body, label_second, label_title
        if getattr(self, "_image_built", False):
            return
        self._image_built = True
        page = self.image_page
        lay, _, _ = build_workspace_shell(
            page, "生图 · Agnes Image",
            f"模型：{self.cfg.get('image_gen_model','agnes-image-2.1-flash')}　尺寸可在下方选择")
        form_card, form_lay = workspace_card()
        lay.addWidget(form_card)

        # ---- 参数行：尺寸下拉 ----
        opt_row = QHBoxLayout()
        opt_row.setSpacing(12)
        size_lbl = QLabel("尺寸")
        size_lbl.setStyleSheet(label_body())
        opt_row.addWidget(size_lbl)
        self.image_size_combo = _NoWheelCombo()
        self.image_size_combo.setFixedHeight(34)
        self.image_size_combo.setMinimumWidth(150)
        for s in ["1024x1024 方形", "1024x768 横版 4:3", "768x1024 竖版 3:4",
                  "1280x720 横版 16:9", "720x1280 竖版 9:16",
                  "1536x1024 横版 3:2", "1024x1536 竖版 2:3"]:
            self.image_size_combo.addItem(s)
        cur = self.cfg.get("image_gen_size", "1024x768")
        idx = self.image_size_combo.findText(cur, Qt.MatchStartsWith)
        if idx >= 0:
            self.image_size_combo.setCurrentIndex(idx)
        self.image_size_combo.setStyleSheet(
            f"QComboBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:4px 12px;font-size:13px;color:{THEME['text']};}}"
            f"QComboBox:focus{{border:1px solid {THEME['accent']};}}"
            f"QComboBox::drop-down{{border:none;width:18px;}}"
            f"QComboBox QAbstractItemView{{background:{THEME['card']};"
            f"border:1px solid {THEME['border']};color:{THEME['text']};"
            f"selection-background-color:{THEME['accent']};}}")
        opt_row.addWidget(self.image_size_combo)
        opt_row.addStretch(1)
        form_lay.addLayout(opt_row)

        self.image_prompt = QTextEdit()
        self.image_prompt.setFixedHeight(90)
        self.image_prompt.setPlaceholderText("描述你想生成的画面…")
        self.image_prompt.setStyleSheet(
            f"QTextEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:10px;padding:12px 12px;font-size:13px;color:{THEME['text']};}}"
            f"QTextEdit:focus{{border:1px solid {THEME['accent']};}}")
        form_lay.addWidget(self.image_prompt)

        row = QHBoxLayout()
        gen = QPushButton("生成图片")
        gen.setFixedHeight(34)
        gen.setStyleSheet(self._primary_btn_style())
        gen.clicked.connect(self._gen_image)
        row.addWidget(gen)
        self.image_status = QLabel("")
        self.image_status.setStyleSheet(label_second())
        row.addWidget(self.image_status)
        row.addStretch(1)
        form_lay.addLayout(row)

        result_card, result_lay = workspace_card()
        result_top = QHBoxLayout()
        result_title = QLabel("生成结果")
        result_title.setStyleSheet(label_title())
        result_top.addWidget(result_title)
        result_top.addStretch(1)
        result_hint = QLabel("双击结果打开文件")
        result_hint.setStyleSheet(label_second())
        result_top.addWidget(result_hint)
        result_lay.addLayout(result_top)

        self._image_paths = []
        self.image_result = QListWidget()
        self.image_result.setStyleSheet(
            f"QListWidget{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:10px;padding:8px;font-size:13px;color:{THEME['text']};}}")
        self.image_result.itemDoubleClicked.connect(self._open_image_result)
        result_lay.addWidget(self.image_result, 1)
        lay.addWidget(result_card, 1)

    def _gen_image(self):
        prompt = self.image_prompt.toPlainText().strip()
        if not prompt:
            self.image_status.setText("请输入画面描述")
            return
        # 审计修复 B3：上一次生成还在跑时禁止替换 _image_thread（旧线程会被 GC → 崩溃）
        _th = getattr(self, "_image_thread", None)
        if _th is not None and _th.isRunning():
            self.image_status.setText("上一次生图仍在进行，请等待完成。")
            return
        size = self.image_size_combo.currentText().split()[0]  # "1024x768 横版 4:3" -> "1024x768"
        self.image_status.setText(f"生成中…（{size}）")
        # 可观测性：图片生成任务（跨页面也能在状态栏看到进度）
        try:
            self._task_image = task_status.begin("image", f"生图 {size}")
            task_status.progress(self._task_image, prompt[:60])
        except Exception:
            self._task_image = ""
        self._image_thread = _GenThread(tools_mod.tool_image_gen, self.cfg, APP_DIR, prompt, size)
        self._spawn_thread(self._image_thread)
        self._image_thread.result.connect(self._on_image_result)
        self._image_thread.start()

    def _on_image_result(self, res):
        # 可观测性：图片生成收口（字符串=失败原因，元组=成功产物）
        try:
            _tid = getattr(self, "_task_image", "")
            if _tid:
                if isinstance(res, str):
                    task_status.fail(_tid, res, retryable=True)
                else:
                    task_status.done(_tid, "已生成 " + str(res[2]))
                self._task_image = ""
        except Exception:
            pass
        if isinstance(res, str):
            self.image_status.setText(res)
            return
        rel, kind, name = res
        self.image_status.setText(f"已生成：{name}")
        self._image_paths.append(os.path.join(APP_DIR, rel))
        self.image_result.addItem(name)
        self.store.active().deliverables.append(
            {"rel": rel, "kind": kind, "name": name, "desc": rel})
        self.store.save()
        self._refresh_deliverables()

    def _open_image_result(self, item):
        idx = self.image_result.row(item)
        if 0 <= idx < len(self._image_paths):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._image_paths[idx]))

    # ============ 生视频页 ============
    def _build_video_page(self):
        # v4.152.2：幂等（同 _build_orchestrate_page）
        from theme_qss import label_body, label_second, label_title
        if getattr(self, "_video_built", False):
            return
        self._video_built = True
        page = self.video_page
        lay, _, _ = build_workspace_shell(
            page, "生视频 · Agnes Video",
            "文生视频 / 图生视频（Agnes 直连，免费）。生成可能需数分钟，请耐心等待。")
        form_card, form_lay = workspace_card()
        lay.addWidget(form_card)

        self.video_prompt = QTextEdit()
        self.video_prompt.setFixedHeight(90)
        # v4.229.0：不再提示「下方台词框」——那个框本就不存在（口播归数字人模块）。
        # 台词直接写在这里即可：单独一行以「台词：」开头，或用中文引号包住整句，
        # 会被识别出来交给内核配音（音画同出）。
        self.video_prompt.setPlaceholderText(
            "描述视频画面与镜头…（要口播就把台词另起一行，写成「台词：你好，欢迎来到我的直播间」"
            "或用中文引号包住整句）")
        self.video_prompt.setStyleSheet(
            f"QTextEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:10px;padding:12px 12px;font-size:13px;color:{THEME['text']};}}"
            f"QTextEdit:focus{{border:1px solid {THEME['accent']};}}")
        form_lay.addWidget(self.video_prompt)

        # ---- 选项行：时长 / 横竖 / 生成 ----
        opt = QHBoxLayout()
        self.video_duration = QSpinBox()
        # 新版 agnes-video-2.5-flash 时长合法范围 4~12 秒（旧版可到 16s），
        # UI 上限同步收窄，避免用户选了 13~16 却被静默钳到 12 而困惑。
        self.video_duration.setRange(4, 12)
        self.video_duration.setValue(6)
        self.video_duration.setSuffix(" 秒")
        self.video_duration.setFixedHeight(34)
        self.video_duration.setStyleSheet(
            f"QSpinBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}")
        opt.addWidget(self.video_duration)

        self.video_resolution = _NoWheelCombo()
        # v4.188 P2-7：预设表改为模块级 RES_PRESETS 唯一来源（与数字人/导演台共用）。
        # 预设均经 2026-08-17 实测：Agnes 视频接受任意 WxH（无白名单），至少支持到 4K；
        # 但当前内核 2.5-flash 固定 720P 输出，此选择影响的是后续合成画幅基准。
        for label, val in RES_PRESETS:
            self.video_resolution.addItem(label, val)
        self.video_resolution.setCurrentIndex(2)  # 默认竖屏 768×1152（保持原默认）
        self.video_resolution.setFixedHeight(34)
        self.video_resolution.setStyleSheet(
            f"QComboBox{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:13px;color:{THEME['text']};}}")
        opt.addWidget(self.video_resolution)

        gen = QPushButton("生成视频")
        gen.setFixedHeight(34)
        gen.setStyleSheet(self._primary_btn_style())
        gen.clicked.connect(self._gen_video)
        opt.addWidget(gen)
        form_lay.addLayout(opt)

        # ---- 首帧 / 尾帧上传（关键帧模式）----
        def _frame_row(label_text, line_edit, tooltip):
            from theme_qss import label_body
            row = QHBoxLayout()
            lbl = QLabel(label_text)
            lbl.setFixedWidth(36)
            lbl.setStyleSheet(label_body())
            row.addWidget(lbl)
            line_edit.setPlaceholderText(tooltip)
            line_edit.setFixedHeight(34)
            line_edit.setStyleSheet(
                f"QLineEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
                f"border-radius:8px;padding:0 12px;font-size:12px;color:{THEME['text']};}}")
            row.addWidget(line_edit, 1)
            browse = QPushButton("浏览…")
            browse.setFixedHeight(34)
            browse.setFixedWidth(64)
            browse.setStyleSheet(
                f"QPushButton{{background:{THEME['card']};border:1px solid {THEME['border']};"
                f"border-radius:8px;font-size:13px;color:{THEME['text']};}}"
                f"QPushButton:hover{{background:{THEME['elev']};}}")
            browse.clicked.connect(lambda _, le=line_edit: self._pick_video_frame(le))
            row.addWidget(browse)
            return row

        self.video_first = QLineEdit()
        form_lay.addLayout(_frame_row("首帧", self.video_first,
                                      "首帧图 URL，或点“浏览”选本地图（可选；仅首帧=首帧锁定）"))
        self.video_last = QLineEdit()
        form_lay.addLayout(_frame_row("尾帧", self.video_last,
                                      "尾帧图 URL，或点“浏览”选本地图（与首帧同选=首尾帧过渡）"))

        # ---- 参考图（reference 模式，最多 5 张）----
        # 2026-09-06 新增：agnes-video-2.5-flash 支持 ≤5 张参考图（内核会自动切 reference 模式），
        # 适合固定角色形象/场景/画风跨镜头一致。与首尾帧互斥（多图优先）。
        self._video_refs = []          # 元素为 data URI 或 http(s) URL
        _ref_btn_style = (
            f"QPushButton{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;font-size:13px;color:{THEME['text']};}}"
            f"QPushButton:hover{{background:{THEME['elev']};}}")
        ref_row = QHBoxLayout()
        ref_lbl = QLabel("参考图")
        ref_lbl.setFixedWidth(36)
        ref_lbl.setStyleSheet(label_body())
        ref_row.addWidget(ref_lbl)
        self.video_ref_input = QLineEdit()
        self.video_ref_input.setPlaceholderText("粘贴图片 URL 或本地路径，点“添加”加入（最多 5 张）")
        self.video_ref_input.setFixedHeight(34)
        self.video_ref_input.setStyleSheet(
            f"QLineEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:12px;color:{THEME['text']};}}")
        self.video_ref_input.returnPressed.connect(self._add_video_ref)
        ref_row.addWidget(self.video_ref_input, 1)
        ref_add = QPushButton("添加")
        ref_add.setFixedHeight(34)
        ref_add.setFixedWidth(52)
        ref_add.setStyleSheet(_ref_btn_style)
        ref_add.clicked.connect(self._add_video_ref)
        ref_row.addWidget(ref_add)
        ref_pick = QPushButton("浏览…")
        ref_pick.setFixedHeight(34)
        ref_pick.setFixedWidth(64)
        ref_pick.setStyleSheet(_ref_btn_style)
        ref_pick.clicked.connect(self._pick_video_refs)
        ref_row.addWidget(ref_pick)
        ref_clear = QPushButton("清空")
        ref_clear.setFixedHeight(34)
        ref_clear.setFixedWidth(52)
        ref_clear.setStyleSheet(_ref_btn_style)
        ref_clear.clicked.connect(self._clear_video_refs)
        ref_row.addWidget(ref_clear)
        form_lay.addLayout(ref_row)

        self.video_ref_list = QListWidget()
        self.video_ref_list.setFixedHeight(76)
        self.video_ref_list.setToolTip("已添加的参考图（最多 5 张），双击某项可移除")
        self.video_ref_list.setStyleSheet(
            f"QListWidget{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:4px;font-size:12px;color:{THEME['text']};}}")
        self.video_ref_list.itemDoubleClicked.connect(self._remove_video_ref)
        form_lay.addWidget(self.video_ref_list)

        hint = QLabel("模式：① 加了参考图→参考图模式（≤5 张，模型参考其人物/场景/画风，多图优先）"
                      "；② 只加首帧或首尾帧→关键帧模式（首帧锁定/首尾过渡）；③ 都没加→纯文生视频。\n"
                      "口播：台词另起一行写成「台词：要说的话」或用中文引号包整句，"
                      "会自动交给配音（画面里不要再重复一遍）。")
        hint.setStyleSheet(label_second())
        hint.setWordWrap(True)
        form_lay.addWidget(hint)

        self.video_status = QLabel("")
        self.video_status.setStyleSheet(label_second())
        form_lay.addWidget(self.video_status)

        result_card, result_lay = workspace_card()
        result_top = QHBoxLayout()
        result_title = QLabel("生成结果")
        result_title.setStyleSheet(label_title())
        result_top.addWidget(result_title)
        result_top.addStretch(1)
        result_hint = QLabel("双击结果播放视频")
        result_hint.setStyleSheet(label_second())
        result_top.addWidget(result_hint)
        result_lay.addLayout(result_top)

        self._video_paths = []
        self.video_result = QListWidget()
        self.video_result.setStyleSheet(
            f"QListWidget{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:10px;padding:8px;font-size:13px;color:{THEME['text']};}}")
        self.video_result.itemDoubleClicked.connect(self._open_video_result)
        result_lay.addWidget(self.video_result, 1)
        lay.addWidget(result_card, 1)

    def _gen_video(self):
        prompt = self.video_prompt.toPlainText().strip()
        if not prompt:
            self.video_status.setText("请输入视频描述")
            return
        # v4.229.0：提示词里带台词 → 拆成「画面描述」+「台词」，台词交给内核配音注入点
        # （tool_video_gen(dialogue=) → core._inject_dialogue），实现**音画同出**。
        # 此前台词整段混在 prompt 里被当画面语义处理，模型不会念 —— 面板又没有台词框，
        # 于是「写在提示词里的台词不起作用」。
        scene, dialogue = tools_mod.extract_video_dialogue(prompt)
        if dialogue and not scene:
            # 只写了台词、没写画面：给一句中性画面，避免空 prompt（模型会自由发挥）
            scene = "人物面对镜头说话的中近景画面"
        submit_prompt = scene or prompt
        res = self.video_resolution.currentData() or "768x1152"
        # 画幅从选定分辨率推导（宽>高=横版）。此前 UI 恒传 None → 永远走默认竖版，
        # 选了「横屏 1920×1080」却仍出竖版，是个静默 bug（2026-09-06 顺手修）。
        try:
            _w, _h = (int(x) for x in str(res).lower().split("x"))
            aspect = "landscape" if _w > _h else "portrait"
        except Exception:
            aspect = "portrait"
        first = self.video_first.text().strip() or None
        last = self.video_last.text().strip() or None
        refs = list(self._video_refs) if getattr(self, "_video_refs", None) else None
        mode_txt = ("参考图模式" if refs else
                    ("首尾帧模式" if (first or last) else "文生视频"))
        if dialogue:
            mode_txt += "·口播配音"
        self.video_status.setText(f"提交任务中…（{mode_txt}；可能需数分钟）")
        # 审计修复 B3：视频线程同图——运行中不得被替换
        _vt = getattr(self, "_video_thread", None)
        if _vt is not None and _vt.isRunning():
            self.video_status.setText("上一次视频仍在进行，请等待完成。")
            return
        # 可观测性：视频生成任务（耗时最长，最需要「看得到在处理」）
        try:
            self._task_video = task_status.begin("video", f"生视频 {mode_txt}")
            task_status.progress(self._task_video, f"{res} · " + prompt[:40])
        except Exception:
            self._task_video = ""
        self._video_thread = _GenThread(
            tools_mod.tool_video_gen, self.cfg, APP_DIR, submit_prompt,
            self.video_duration.value(), aspect, resolution=res,
            first_frame=first, last_frame=last, images=refs,
            dialogue=dialogue)
        self._spawn_thread(self._video_thread)
        self._video_thread.result.connect(self._on_video_result)
        self._video_thread.start()

    def _pick_video_frame(self, line_edit):
        """选择首尾帧本地图片，读成 base64 data URI 填入输入框（无需图床）。"""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择帧图片", "", "图片 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not path:
            return
        data_uri = self._file_to_datauri(path)
        if data_uri:
            line_edit.setText(data_uri)
            self.video_status.setText(f"已载入帧图：{os.path.basename(path)}")
        else:
            self.video_status.setText("图片读取失败")

    # ---------- 参考图（reference 模式，≤5 张）----------
    def _refresh_video_ref_list(self):
        """重绘参考图列表（data URI 过长，只显示体积；URL 截断显示）。"""
        self.video_ref_list.clear()
        for i, v in enumerate(self._video_refs, 1):
            if v.startswith("data:image"):
                kb = max(1, len(v) * 3 // 4 // 1024)
                label = f"{i}. 本地图（约 {kb} KB）"
            else:
                label = f"{i}. {v if len(v) <= 60 else v[:57] + '…'}"
            self.video_ref_list.addItem(label)

    def _push_video_ref(self, value):
        """加入一张参考图（URL / 本地路径 / data URI），返回 (ok, msg)。"""
        value = (value or "").strip()
        if not value:
            return False, "请输入图片 URL 或路径"
        if len(self._video_refs) >= 5:
            return False, "参考图最多 5 张（Agnes 上限）"
        if value.startswith(("data:image", "http://", "https://")):
            item = value
        else:
            p = value
            if not os.path.isabs(p):
                p2 = os.path.join(APP_DIR, p)
                if os.path.isfile(p2):
                    p = p2
            if not os.path.isfile(p):
                return False, f"找不到图片：{value}"
            item = self._file_to_datauri(p)
            if not item:
                return False, "图片读取失败"
        self._video_refs.append(item)
        self._refresh_video_ref_list()
        return True, f"已添加参考图 {len(self._video_refs)}/5"

    def _add_video_ref(self):
        ok, msg = self._push_video_ref(self.video_ref_input.text())
        if ok:
            self.video_ref_input.clear()
        self.video_status.setText(msg)

    def _pick_video_refs(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择参考图（可多选，最多 5 张）", "",
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not paths:
            return
        ok_n, last_msg = 0, ""
        for p in paths:
            ok, msg = self._push_video_ref(p)
            if ok:
                ok_n += 1
            else:
                last_msg = msg
        self.video_status.setText(
            f"已添加 {ok_n} 张参考图（共 {len(self._video_refs)}/5）" + (f"；{last_msg}" if last_msg else ""))

    def _remove_video_ref(self, item):
        row = self.video_ref_list.row(item)
        if 0 <= row < len(self._video_refs):
            self._video_refs.pop(row)
            self._refresh_video_ref_list()
            self.video_status.setText(f"已移除，当前 {len(self._video_refs)}/5 张")

    def _clear_video_refs(self):
        self._video_refs = []
        self._refresh_video_ref_list()
        self.video_status.setText("已清空参考图")

    @staticmethod
    def _file_to_datauri(path):
        """读取本地图片为 base64 data URI（优先用 PIL 缩放到最长边 1280 以减小体积）。"""
        try:
            raw = None
            mime = "image/jpeg"
            try:
                from PIL import Image
                import io
                with Image.open(path) as _im:
                    im = _im.convert("RGB")
                    w, h = im.size
                    max_edge = 1280
                    if max(w, h) > max_edge:
                        scale = max_edge / max(w, h)
                        im = im.resize((int(w * scale), int(h * scale)))
                    buf = io.BytesIO()
                    ext = os.path.splitext(path)[1].lower()
                    fmt = "PNG" if ext in (".png", ".bmp") else "JPEG"
                    im.save(buf, fmt)
                    raw = buf.getvalue()
                    mime = "image/png" if fmt == "PNG" else "image/jpeg"
            except Exception:
                with open(path, "rb") as f:
                    raw = f.read()
                mime = "image/png" if path.lower().endswith((".png", ".bmp")) else "image/jpeg"
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:{mime};base64,{b64}"
        except Exception:
            return None

    def _on_video_result(self, res):
        # 可观测性：视频生成收口（字符串=失败原因，元组=成功产物）
        try:
            _tid = getattr(self, "_task_video", "")
            if _tid:
                if isinstance(res, str):
                    task_status.fail(_tid, res, retryable=True)
                else:
                    task_status.done(_tid, "已生成 " + str(res[2]))
                self._task_video = ""
        except Exception:
            pass
        if isinstance(res, str):
            self.video_status.setText(res)
            return
        rel, kind, name = res
        self.video_status.setText(f"已生成：{name}")
        self._video_paths.append(os.path.join(APP_DIR, rel))
        self.video_result.addItem(name)
        self.store.active().deliverables.append(
            {"rel": rel, "kind": kind, "name": name, "desc": rel})
        self.store.save()
        self._refresh_deliverables()

    def _open_video_result(self, item):
        idx = self.video_result.row(item)
        if 0 <= idx < len(self._video_paths):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._video_paths[idx]))

    # ============ 数字人分身页（整合工作台）============
    def _build_twin_page(self):
        """委托给 digital_twin_panel 模块构建（懒导入，避免拖累启动与打包）。"""
        # v4.152.2：幂等（同 _build_orchestrate_page）
        if getattr(self, "_twin_built", False):
            return
        self._twin_built = True
        from digital_twin_panel import build_twin_panel
        build_twin_panel(self)

    # ============ 导演台页（整合工作台）============
    def _build_director_page(self):
        """委托给 director_panel 模块构建（懒导入）。

        v4.152：**幂等**。__init__ 现在只建页面外壳，内容改由 show 之后
        （_post_show_init）或首次切到该页时（_ensure_lazy_page）补上；
        另有验证脚本会显式再调一次 —— 重复构建会把控件二次 addWidget 到
        同一页，所以必须挡住。失败时不置位，留出重试余地。
        """
        if getattr(self, "_director_built", False):
            return
        from director_panel import build_director_panel
        build_director_panel(self)
        self._director_built = True

    # ============ Agent 军团页（v4.135.0：真内嵌）============
    def _build_legion_page(self):
        """把 legion_ui.LegionWindow 真内嵌为工作台一页（懒导入）。

        防御式（沿用军团「自己死也不拖垮主程序」的旁路底线）：模块加载/构建失败
        只显示占位提示，绝不冒泡到主窗口构造流程。构建成功则常驻本项目——左导航
        「军团」直达；_open_legion 只切页，不再新开独立窗口（避免两实例同写存档）。

        v4.152：**幂等** —— 内容构建已推迟到 show 之后（_post_show_init）或首次
        切到该页时（_ensure_lazy_page），可能被调用多次，重复构建会把军团控件
        二次 addWidget 到同一页。
        """
        if getattr(self, "_legion_built", False):
            return
        v = QVBoxLayout(self.legion_page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self._legion_embedded = None
        try:
            import legion_ui
            self._legion_embedded = legion_ui.LegionWindow(
                mw=self, parent=self.legion_page, embedded=True)
            v.addWidget(self._legion_embedded)
        except Exception as e:
            log.warning("军团页内嵌失败: %s", e)
            tip = QLabel("Agent 军团加载失败：%s" % e)
            tip.setAlignment(Qt.AlignCenter)
            tip.setWordWrap(True)
            tip.setStyleSheet(
                f"color:{THEME['danger']};font-size:{THEME['font_body']};background:transparent;padding:24px;")
            v.addWidget(tip)
        # v4.152：成功与占位都算「已构建」，防止 _post_show_init 与切页兜底重复调用
        self._legion_built = True

    # ============ 自动化任务页（v4.88）============
    def _build_automation_page(self):
        """委托给 automation_panel 模块构建（懒导入）。"""
        # v4.152.2：幂等（同 _build_orchestrate_page）
        if getattr(self, "_automation_built", False):
            return
        self._automation_built = True
        from automation_panel import build_automation_panel
        build_automation_panel(self)

    # ============ 自动化任务调度（v4.88）============
    def _reload_automation_if_changed(self):
        """Agent 工具（子线程）写 automation_tasks.json 后，主窗口按 mtime 感知并重载。

        面板与 Agent 工具都落盘到同一文件；面板操作同一 store 实例即时可见，
        Agent 工具则在子线程新开实例写文件，靠这里每秒对比 mtime 拉新，1 秒内同步。
        """
        try:
            mtime = os.path.getmtime(self.automation_store.path)
        except OSError:
            return
        if mtime == getattr(self, "_auto_mtime", None):
            return
        self._auto_mtime = mtime
        self.automation_store._load()
        # 面板若正在显示，同步刷新列表
        try:
            if hasattr(self, "_refresh_automation_list"):
                self._refresh_automation_list()
        except Exception:
            pass

    def _on_automation_tick(self):
        """每秒检查到期任务：提醒→弹窗；执行→交给 Agent 后台跑。"""
        try:
            self._reload_automation_if_changed()
            now = datetime.now()
            _grace = automation.startup_grace_blocks(
                getattr(self, "_automation_grace_started", None),
                time.monotonic())
            for t in self.automation_store.list_enabled():
                # v4.303.0：启动宽限期内只放过提醒类，执行任务稍后再补跑。
                if (_grace and t.get("action", automation.ACT_REMIND)
                        == automation.ACT_RUN):
                    continue
                if not automation.ready_to_fire(t, now):
                    continue
                action = t.get("action", automation.ACT_REMIND)
                if action == automation.ACT_REMIND:
                    automation.mark_fired(t, now)
                    self.automation_store.save()
                    self._fire_reminder(t.get("message", ""))
                else:
                    # 执行任务：App 忙则跳过，等下一 tick 重试（不标记 fired）
                    # v4.290.0（P2）：`_busy` 带 120 秒超时兜底（_busy_timeout 会把它
                    # 置回 False），长任务跑到 2 分钟后自动化任务就能趁虚而入 ——
                    # 而 `_agent_run` 起新任务前会 `request_stop()` 旧 worker，
                    # 等于把用户正在跑的任务强杀。这里补上真正的运行标志。
                    if self._busy or getattr(self, "_agent_active", False):
                        continue
                    # 同一时刻只跑一个。锁在 _fire 里同步置上，本轮其它任务等它收口。
                    if getattr(self, "_automation_lock", None):
                        continue
                    # v4.213.0：**先执行后标记**（外部审核 P1）。提交失败不标记。
                    # v4.273.0：接手也不算做完。mark_fired 只在 _finish_automation_run
                    # 判定回复真的做成之后。失败记 last_result，冷却后还能补跑。
                    if not (t.get("message") or "").strip():
                        # 任务本身坏了（指令为空），重试也没用 → 标记 fired 防每秒重试
                        log.error("自动化任务 %r 指令为空，标记已执行防止无限重试",
                                  t.get("name", ""))
                        automation.mark_fired(t, now)
                        self.automation_store.save()
                        continue
                    if self._fire_automation_run(t):
                        # 接手不等于做完：完成与否在 _finish_automation_run 里判定。
                        break
        except Exception as e:
            log.error("自动化任务调度异常: %s", e)

    def _automation_session(self, task):
        """v4.215.0：取/建自动化任务的专属会话（外部审核 P1：任务与用户聊天分流）。

        每个任务一个持久会话（sid = auto_{task_id}，folder=自动化）：
        - 不再污染用户当前聊天会话；
        - 同任务多次触发累积在同一会话里，Agent 看得见自己上次干了什么；
        - 任务上下文与用户会话完全隔离（不继承聊天历史，也不被聊天继承）。
        """
        tid = (task.get("id") or "").strip()
        if not tid:
            return None
        sid = f"{automation.SESSION_SID_PREFIX}{tid}"
        s = self.store.sessions.get(sid)
        if s is None:
            s = Session(sid, title=f"⚙️ {task.get('name') or '自动化任务'}",
                        folder="自动化")
            self.store.sessions[sid] = s
        return s

    def _restore_session_after_automation(self):
        """自动化任务收尾：把活动会话切回用户原来那个（防串台）。

        v4.290.0（2026-11-11 实测修复）：`_fire_automation_run` 为满足
        `_agent_run` 的 `store.active()` 取值，会 switch 到 `auto_{task_id}`，
        但**从不切回** —— 任务结束后 active 仍停在自动化会话，用户下一条消息
        直接写进那里，表现就是「自动化任务和普通对话串在一起」。

        只在「当前仍停在本轮自动化会话」时切回：用户中途自己点去别的会话，
        说明他在别处，不能把他拽回来。
        """
        prev = getattr(self, "_automation_prev_sid", None)
        self._automation_prev_sid = None
        if not prev:
            return
        try:
            cur = self.store.active()
            cur_sid = getattr(cur, "sid", "") if cur is not None else ""
            if not cur_sid.startswith(automation.SESSION_SID_PREFIX):
                return                      # 用户已自己切走，不打扰
            if cur_sid == prev:
                return
            if prev not in self.store.sessions:
                return                      # 原会话已被删，不硬切
            self.store.switch(prev)
            self.store.save()
            self._render_messages(force_bottom=True)
            log.info("自动化任务收尾：活动会话已切回 %s", prev)
        except Exception as e:
            log.warning("自动化任务收尾切回会话失败（已忽略）: %s", e)

    def _fire_automation_run(self, task):
        """把任务的执行指令交给 Agent 跑在**任务专属会话**里（结果在该会话流式显示）。

        v4.215.0：独立会话 + 独立工具权限（外部审核 P1）——
        - 会话：不再追加进用户当前聊天，而是 auto_{task_id} 专属会话；
        - 权限：默认受限工具集（automation.filter_tools_safe，无 EXEC/EXTERNAL/
          硬确认项，无人值守不卡确认框）；任务 full_tools=True 才放开全部。

        v4.213.0：返回 bool —— True = Agent worker 已成功启动（任务实际提交）；
        False = 提交失败，调用方**不得** mark_fired（下一 tick 自动重试）。
        失败时回滚刚追加的会话消息，防止重试时同一指令重复堆积。
        """
        appended = None
        session = None
        # v4.290.0（P2 双保险）：用户任务在跑就不抢。tick 闸门已经拦过一次，
        # 这里再拦是因为 `_fire_automation_run` 还有别的调用路径，
        # 而 `_agent_run` 会 request_stop 掉旧 worker —— 那是不可逆的打断。
        # 返回 False = 未提交（调用方不 mark_fired，下一 tick 重试）。
        if (getattr(self, "_agent_active", False)
                and not getattr(self, "_auto_task_active", None)):
            log.info("用户任务进行中，自动化任务「%s」延后到下一 tick",
                     task.get("name", ""))
            return False
        try:
            msg = (task.get("message") or "").strip()
            if not msg:
                return False
            session = self._automation_session(task)
            if session is None:
                log.error("自动化任务 %r 缺 id，无法建专属会话，跳过",
                          task.get("name", ""))
                return False
            appended = {"role": "user",
                        "content": f"{self._AUTO_TASK_PREFIX}{msg}"}
            session.messages.append(appended)
            # 专属会话成为 active（_agent_run 读 store.active()），用户的原会话
            # 完整保留在侧栏，随时点回去——分流是「可见的」，不是静默的。
            # v4.290.0：切之前先记下用户原来的会话，收尾时还回去（_on_agent_done）。
            # 原实现只 switch 不归还 → 下一条消息默认写进自动化会话 = 串台。
            try:
                _prev = self.store.active()
                _prev_sid = getattr(_prev, "sid", "") if _prev is not None else ""
                self._automation_prev_sid = (
                    _prev_sid if _prev_sid and _prev_sid != session.sid else None)
            except Exception:
                self._automation_prev_sid = None
            self.store.switch(session.sid)
            self.store.save()
            # v4.297.0：不再主动抢页。任务在专属会话里跑，跨视图 toast 会通知；
            # 用户停在哪个页面就留在哪，想看进度自己点过去。
            # v4.303.0：这里不再触发渲染。切 active 到几百条的 auto_{id} 后
            # 立刻全量重建 DOM 是启动期 AppHang 的直接来源；后台渲染统一由
            # _render_messages 的自动化分支跳过，用户点进去时再按需渲染。
            # v4.215.0：_agent_run 据此应用受限工具集（full_tools=True 除外）
            self._auto_task_active = task
            # 锁必须在 worker 启动前置上，同一次 tick 里的下一个任务才会让路。
            self._automation_lock = (task.get("id") or "").strip() or "run"
            self._automation_inflight_id = task.get("id")
            self._automation_finish_guard = None
            # v4.291.0：自动化任务也是一轮 Agent 任务，同样收进可折叠任务容器
            _start_round = getattr(self, "_start_task_round", None)
            if callable(_start_round):
                _start_round(session, task.get("name") or msg)
            self._agent_run(bound_sid=session.sid)
            return True
        except Exception as e:
            # 回滚刚追加的消息（找得到才删）：at-least-once 的重复堆积只发生在
            # 「Agent 启动成功后进程崩溃」这种极小概率窗口，普通失败不留下半条消息。
            if appended is not None and session is not None:
                try:
                    if appended in session.messages:
                        session.messages.remove(appended)
                        self.store.save()
                except Exception:
                    pass
            self._automation_lock = None
            self._automation_inflight_id = None
            # v4.290.0：启动失败没跑起来，收尾逻辑不触发 → 这里把归还标记清掉，
            # 否则下次收尾会拿着过期的 sid 去切会话。
            self._automation_prev_sid = None
            log.error("自动化任务执行失败（已回滚，将自动重试）: %s", e)
            return False

    def _finish_automation_run(self, stopped=False, stop_reason=""):
        """自动化收口：只有回复真的做成才 mark_fired，否则记失败并允许补跑。

        通知走托盘和状态栏，不依赖用户正停在任务会话里。
        """
        tid = getattr(self, "_automation_inflight_id", None)
        if not tid:
            self._automation_lock = None
            return
        if getattr(self, "_automation_finish_guard", None) == tid:
            return
        self._automation_finish_guard = tid
        self._automation_inflight_id = None
        self._automation_lock = None
        store = getattr(self, "automation_store", None)
        task = store.get(tid) if store is not None else None
        if not task:
            return
        reply = ""
        tools_ran = False
        try:
            sid = automation.SESSION_SID_PREFIX + str(tid)
            sess = self.store.sessions.get(sid)
            prefix = self._AUTO_TASK_PREFIX
            if sess is not None:
                for m in reversed(sess.messages or []):
                    if not isinstance(m, dict):
                        continue
                    if m.get("role") == "user" and str(m.get("content") or "").startswith(prefix):
                        break
                    if m.get("role") == "tool_log":
                        tools_ran = True
                    if m.get("role") == "assistant" and not reply:
                        content = m.get("content") or ""
                        reply = content if isinstance(content, str) else ""
        except Exception:
            reply = ""
            tools_ran = False
        name = (task.get("name") or "自动化任务").strip() or "自动化任务"
        ok = automation.reply_is_real_success(reply, stopped=stopped, tools_ran=tools_ran)
        if ok:
            automation.mark_fired(task)
            title, message = "任务做完了", "自动化任务「%s」做完了。" % name
        else:
            reason = automation.failure_reason(reply, stopped=stopped, stop_reason=stop_reason)
            automation.mark_failed(task, reason=reason)
            title = "任务没做完"
            message = "自动化任务「%s」没做完：%s。稍后会再试。" % (name, reason)
        try:
            store.save()
        except Exception:
            pass
        try:
            if hasattr(self, "_refresh_automation_list"):
                self._refresh_automation_list()
        except Exception:
            pass
        self._notify_task_done(title, message)
        try:  # v4.281.0：状态栏 + 跨视图 toast（任务做完/没做完都看得见）
            self.status_label.setText(message)
            toast(message, kind="success" if ok else "error",
                  detail=name + ("（已完成）" if ok else "（稍后自动重试）"))
        except Exception:
            pass

    # ============ 工具箱页 ============
    def _build_tools_page(self):
        # v4.152.2：幂等（同 _build_orchestrate_page）
        from theme_qss import label_second, scroll_transparent
        if getattr(self, "_tools_built", False):
            return
        self._tools_built = True
        page = self.tools_page
        lay, _, market_btn = build_workspace_shell(
            page, "工具箱", "点选技能后将应用到当前对话，并自动切到对话页。",
            action_text="浏览技能市场")
        market_btn.clicked.connect(self._open_skill_market)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(scroll_transparent())
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        cats = {}
        order = []
        for sk in self._skills:
            c = sk.get("category", "其他")
            cats.setdefault(c, []).append(sk)
            if c not in order:
                order.append(c)
        r = 0
        for c in order:
            cl = QLabel(c)
            cl.setStyleSheet(label_second(color_key="faint", weight="semibold"))
            grid.addWidget(cl, r, 0, 1, 3)
            r += 1
            col = 0
            for sk in cats[c]:
                btn = QPushButton(f"  {sk.get('name','')}")
                btn.setIcon(_nav_icon_qicon(_skill_icon_name(sk), THEME["accent"], 17))
                btn.setFixedHeight(64)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet(
                    f"QPushButton{{background:{THEME['card']};border:1px solid {THEME['border']};"
                    f"border-radius:10px;padding:8px 12px;font-size:13px;font-weight:500;"
                    f"color:{THEME['text']};text-align:left;}}"
                    f"QPushButton:hover{{border-color:{THEME['accent']};background:{THEME['surface']};}}")
                btn.setToolTip(sk.get("desc", ""))
                btn.clicked.connect(lambda _=False, sid=sk["id"]: self._on_tool_pick(sid))
                grid.addWidget(btn, r, col)
                col += 1
                if col >= 3:
                    col = 0
                    r += 1
            if col != 0:
                r += 1
        grid.setRowStretch(r, 1)

    def _on_tool_pick(self, sid):
        self._on_skill_pick(sid)
        self.main_stack.setCurrentIndex(1)
        self._update_nav_styles(0)

    # ============ 设置页 ============
    def _build_settings_page(self):
        # v4.152.2：幂等（同 _build_orchestrate_page）。
        # 设置页是这批里最重的（实测首次构建 431ms），但也被验证脚本直接访问
        # （_verify_ui_model_v41490 读 self.agnes_text_combo）→ 幂等是必需的。
        from theme_qss import label_body, label_second, label_title
        from theme_qss import FONT_FAMILY
        if getattr(self, "_settings_built", False):
            return
        self._settings_built = True
        page = self.settings_page
        page.setFont(QFont(FONT_FAMILY, 13))
        # 长表单继续滚动；页头、边距和正文间距改由共享工作区骨架统一。
        lay, _, _ = build_workspace_shell(
            page, "设置", "模型和密钥、干活方式、备份都在这一页，不用再开第二层。",
            scroll=True)

        info = QWidget()
        info.setObjectName("settingsInfoCard")
        info.setStyleSheet(f"QWidget#settingsInfoCard{{background:{THEME['card']};border:1px solid {THEME['border']};"
                           f"border-radius:10px;padding:16px;}}")
        il = QVBoxLayout(info)
        il.setSpacing(8)
        prof = self.cfg.get("model_profiles", {})
        cur = next((n for n, p in prof.items()
                    if p.get("base_url") == self.cfg.get("base_url")
                    and p.get("model") == self.cfg.get("model")), "")
        # v4.149.0：失配不再显示「—」（等于把真实主模型藏起来），改为亮出真实 model 名
        # 并标注「未匹配档位」。这样即便配置被谁改了，也一眼看得见主模型到底是什么。
        if not cur:
            cur = "未匹配档位 · %s" % (self.cfg.get("model") or "未设置")
        il.addWidget(self._kv("当前模型", cur))
        il.addWidget(self._kv("总是启用工具", "开" if self.cfg.get("agent_mode") else "关",
                              hold="_agent_mode_value"))
        il.addWidget(self._kv("联网搜索", "开" if self.cfg.get("search_enabled", True) else "关"))
        key = self.cfg.get("api_key", "")
        il.addWidget(self._kv("API Key",
                     ("●" * min(8, len(key)) or "未设置") + ("（已隐藏）" if key else "")))
        lay.addWidget(info)

        btn_row = QHBoxLayout()
        export_btn = QPushButton("导出当前对话")
        export_btn.setFixedHeight(34)
        export_btn.setStyleSheet(self._secondary_btn_style())
        export_btn.clicked.connect(self.export_session)
        btn_row.addWidget(export_btn)
        diag_btn = QPushButton("导出诊断包")
        diag_btn.setFixedHeight(34)
        diag_btn.setStyleSheet(self._secondary_btn_style())
        diag_btn.clicked.connect(self.export_diagnostic)
        btn_row.addWidget(diag_btn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)
        self._mount_settings_form(lay)

        # ===== v4.128：Agnes 文本模型（军团 / 导演台所有文本环节）=====
        at_card = QWidget()
        at_card.setObjectName("settingsAgnesTextCard")
        at_card.setStyleSheet(f"QWidget#settingsAgnesTextCard{{background:{THEME['card']};border:1px solid {THEME['border']};"
                              f"border-radius:10px;padding:16px;}}")
        al = QVBoxLayout(at_card)
        al.setSpacing(12)
        at_head = QLabel("Agnes 文本模型（军团 / 导演台文本环节）")
        at_head.setStyleSheet(f"{label_title()}background:transparent;")
        al.addWidget(at_head)
        at_sub = QLabel(
            "3.0 是新一代文本模型（512K 上下文 / 65K 输出，官方当前限免），主打长任务不跑偏、"
            "少空转；2.5 是现役稳定版。默认 2.5 —— 3.0 发布初期实测稳定性一般，"
            "选 3.0 时超时/5xx/流中断/空响应会自动回退 2.5。生图与生视频模型不受影响。")
        at_sub.setWordWrap(True)
        at_sub.setStyleSheet(f"{label_second()}background:transparent;")
        al.addWidget(at_sub)

        at_row = QHBoxLayout()
        at_lbl = QLabel("文本模型：")
        at_lbl.setStyleSheet(f"{label_body()}background:transparent;")
        at_row.addWidget(at_lbl)
        self.agnes_text_combo = _NoWheelCombo()
        self.agnes_text_combo.setFixedHeight(32)
        self.agnes_text_combo.setMinimumWidth(240)
        try:
            import agnes_text as _at_mod
            for _m in _at_mod.AGNES_TEXT_CANDIDATES:
                self.agnes_text_combo.addItem(_at_mod.model_label(_m), _m)
        except Exception:
            self.agnes_text_combo.addItem("agnes-2.5-flash（限免）", "agnes-2.5-flash")
            self.agnes_text_combo.addItem("agnes-3.0-flash（限免）", "agnes-3.0-flash")
        self.agnes_text_combo.setStyleSheet(f"background:{THEME['bg']};border:1px solid {THEME['border']};"
                                            f"border-radius:8px;padding:4px 8px;font-size:13px;"
                                            f"color:{THEME['text']};")
        _cur_text_model = (self.cfg.get("agnes_text_model") or "agnes-2.5-flash").strip()
        _idx = self.agnes_text_combo.findData(_cur_text_model)
        self.agnes_text_combo.setCurrentIndex(max(0, _idx))
        # v4.149.0：currentIndexChanged → activated。这个下拉的处理器会
        # `_save_agnes_text_cfg(agnes_text_model=...)` **直接落盘**，与「模型档位」同一类
        # 隐患：滚轮/键盘/程序化改动都会触发，用户零意图也能改掉 Agnes 文本模型。
        self.agnes_text_combo.activated.connect(self._on_agnes_text_model_changed)
        at_row.addWidget(self.agnes_text_combo, 1)
        al.addLayout(at_row)

        self.agnes_fallback_chk = QCheckBox("3.0 失败自动回退 2.5（超时 / 5xx / 流中断 / 空响应）")
        self.agnes_fallback_chk.setChecked(bool(self.cfg.get("agnes_text_fallback", True)))
        self.agnes_fallback_chk.setStyleSheet(f"{label_body()}background:transparent;")
        self.agnes_fallback_chk.stateChanged.connect(self._on_agnes_fallback_changed)
        al.addWidget(self.agnes_fallback_chk)

        self.agnes_thinking_chk = QCheckBox("允许 Thinking（仅 3.0 档 + PM 验收/复杂规划，思考占用输出额度）")
        self.agnes_thinking_chk.setChecked(bool(self.cfg.get("agnes_thinking_enabled", False)))
        self.agnes_thinking_chk.setStyleSheet(f"{label_body()}background:transparent;")
        self.agnes_thinking_chk.stateChanged.connect(self._on_agnes_thinking_changed)
        al.addWidget(self.agnes_thinking_chk)

        self.agnes_stats_lbl = QLabel("")
        self.agnes_stats_lbl.setWordWrap(True)
        self.agnes_stats_lbl.setStyleSheet(f"{label_second()}background:transparent;")
        al.addWidget(self.agnes_stats_lbl)
        self._refresh_agnes_stats()

        at_btns = QHBoxLayout()
        at_refresh = QPushButton("刷新回退率")
        at_refresh.setFixedHeight(32)
        at_refresh.setStyleSheet(self._secondary_btn_style())
        at_refresh.clicked.connect(self._refresh_agnes_stats)
        at_btns.addWidget(at_refresh)
        at_btns.addStretch(1)
        al.addLayout(at_btns)
        lay.addWidget(at_card)

        # ===== 我的记忆（跨对话长期记忆）=====
        mem_card = QWidget()
        mem_card.setObjectName("settingsMemCard")
        mem_card.setStyleSheet(f"QWidget#settingsMemCard{{background:{THEME['card']};border:1px solid {THEME['border']};"
                               f"border-radius:10px;padding:16px;}}")
        ml = QVBoxLayout(mem_card)
        ml.setSpacing(12)
        mhead = QLabel("我的记忆（跨对话长期记忆）")
        mhead.setStyleSheet(f"{label_title()}background:transparent;")
        ml.addWidget(mhead)
        msub = QLabel("小臭会在对话中自动记住你的稳定偏好、约定与身份，并在新对话里沿用。"
                      "可在此查看；清空会删除全部记忆（不可恢复）。")
        msub.setWordWrap(True)
        msub.setStyleSheet(f"{label_second()}background:transparent;")
        ml.addWidget(msub)
        self.mem_view = QTextEdit()
        self.mem_view.setReadOnly(True)
        self.mem_view.setMaximumHeight(150)
        self.mem_view.setStyleSheet(f"background:{THEME['bg']};border:1px solid {THEME['border']};"
                                    f"border-radius:8px;font-size:12px;color:{THEME['text']};")
        ml.addWidget(self.mem_view)
        mbtns = QHBoxLayout()
        mrefresh = QPushButton("刷新")
        mrefresh.setFixedHeight(34)
        mrefresh.setStyleSheet(self._secondary_btn_style())
        mrefresh.clicked.connect(self._refresh_memory_view)
        mclear = QPushButton("清空记忆")
        mclear.setFixedHeight(34)
        # v4.112 UI 美化：危险操作改「红描边」次级样式——警示但不抢视觉重心
        mclear.setStyleSheet(
            "QPushButton{background:transparent;color:%s;border:1px solid %s;"
            "border-radius:8px;padding:0 12px;font-size:13px;font-weight:500;}"
            "QPushButton:hover{background:%s;border-color:%s;font-weight:600;}" % (
                THEME['danger_red2'], THEME['danger_border2'], THEME['danger_bg'], THEME['danger_red2'])
        )
        mclear.clicked.connect(self._clear_memory)
        mbtns.addWidget(mrefresh)
        mbtns.addWidget(mclear)
        mbtns.addStretch(1)
        ml.addLayout(mbtns)
        lay.addWidget(mem_card)
        self._refresh_memory_view()

        # ===== 浏览器扩展（v4.103：抓取网页进对话）=====
        ext_card = QWidget()
        ext_card.setObjectName("settingsExtCard")
        ext_card.setStyleSheet(f"QWidget#settingsExtCard{{background:{THEME['card']};border:1px solid {THEME['border']};"
                               f"border-radius:10px;padding:16px;}}")
        el = QVBoxLayout(ext_card)
        el.setSpacing(12)
        ehead = QLabel("浏览器扩展（抓网页进对话）")
        ehead.setStyleSheet(f"{label_title()}background:transparent;")
        el.addWidget(ehead)
        esub = QLabel("装好「小臭抓网页」扩展后，在任意网页一键把正文/选中文字发到小臭，"
                      "让 AI 帮你总结、提取、分析。配对码只需复制一次到扩展里。")
        esub.setWordWrap(True)
        esub.setStyleSheet(f"{label_second()}background:transparent;")
        el.addWidget(esub)
        etok_row = QHBoxLayout()
        etok_lbl = QLabel("配对码：")
        etok_lbl.setStyleSheet(f"{label_second('text')}background:transparent;")
        etok_row.addWidget(etok_lbl)
        tok_val = self.cfg.get("browser_bridge_token", "")
        self.ext_token_edit = QLineEdit(tok_val)
        self.ext_token_edit.setReadOnly(True)
        self.ext_token_edit.setStyleSheet(f"background:{THEME['bg']};border:1px solid {THEME['border']};"
                                          f"border-radius:8px;padding:8px 8px;font-size:13px;"
                                          f"color:{THEME['text']};font-family:'Microsoft YaHei','ui-monospace','Menlo','Consolas',monospace;")
        etok_row.addWidget(self.ext_token_edit, 1)
        ecopy = QPushButton("复制")
        ecopy.setFixedHeight(34)
        ecopy.setStyleSheet(self._secondary_btn_style())
        ecopy.clicked.connect(self._copy_ext_token)
        etok_row.addWidget(ecopy)
        el.addLayout(etok_row)
        estatus = QLabel("桥接服务：本机 127.0.0.1:9100（已自动启动）")
        estatus.setStyleSheet(f"{label_second()}background:transparent;")
        el.addWidget(estatus)
        einstall = QPushButton("打开扩展安装说明")
        einstall.setFixedHeight(34)
        einstall.setStyleSheet(self._secondary_btn_style())
        # v4.108 M-27：优先运行目录（用户自装/自改），缺失时回退到 exe 随附的
        # 扩展副本——PyInstaller 6.x onedir 的 datas 落 _internal/ 下，开发态在仓库根。
        install_path = os.path.join(
            os.path.expanduser("~"), "Documents", "小臭玩AI", "browser_extension", "README.md")
        if not os.path.exists(install_path):
            try:
                _exe_dir = os.path.dirname(sys.executable)
                for _cand in (os.path.join(_exe_dir, "_internal", "browser_extension",
                                           "README.md"),
                              os.path.join(_exe_dir, "browser_extension", "README.md")):
                    if os.path.exists(_cand):
                        install_path = _cand
                        break
            except Exception:
                pass
        einstall.clicked.connect(lambda: self._open_path(install_path))
        el.addWidget(einstall)
        lay.addWidget(ext_card)

        lay.addStretch(1)

    def _kv(self, k, v, hold=None):
        from theme_qss import label_body
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        k_l = QLabel(k)
        k_l.setStyleSheet(f"font-size:13px;color:{THEME['dim']};background:transparent;")
        v_l = QLabel(str(v))
        v_l.setStyleSheet(label_body(weight="medium") + "background:transparent;")
        hl.addWidget(k_l)
        hl.addStretch(1)
        hl.addWidget(v_l)
        if hold:
            setattr(self, hold, v_l)
        return w

    # ============ 跨对话长期记忆（我的记忆）============
    def _refresh_memory_view(self):
        """刷新设置页的『我的记忆』面板内容。"""
        try:
            from memory_store import load_memory, memory_stats
            mem = load_memory()
            n, sz = memory_stats()
            # v4.207.0：只统一文案口径，**不接empty_state**（DESIGN §12.5 已记理由）。
            # 这是 QTextEdit 里的占位串，不是空区域 —— 记忆框本身就是内容容器，
            # 空的时候框也必须在（用户要能看到"这里有个东西在攒"）。
            # 去掉了原先的圆括号：那是"注记"语气，跟全局的主/副两级口径不一致。
            self.mem_view.setPlainText(mem if mem else "暂无长期记忆，对话中小臭会自动积累")
            self.mem_view.append(f"\n— 共 {n} 条 · {sz} 字节 —")
        except Exception as e:
            self.mem_view.setPlainText(f"读取记忆失败：{e}")

    def _clear_memory(self):
        """清空全部长期记忆（带二次确认）。"""
        dlg = ConfirmDialog(self)
        dlg.set_text("清空长期记忆", "确定要删除全部跨对话记忆吗？\n此操作不可恢复。")
        dlg.exec()
        if dlg.result():
            try:
                from memory_store import clear_memory
                if clear_memory():
                    self._refresh_memory_view()
                    self.status_label.setText("长期记忆已清空")
            except Exception as e:
                self.status_label.setText(f"清空失败：{e}")

    # ============ 自定义标题栏 ============
    def _build_title_bar(self):
        """构建顶栏(48)：Logo/应用名 + 搜索框(200~480 可伸缩) + 头像 + 系统按钮，支持拖动。"""
        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(48)
        self.title_bar.setObjectName("titleBar")
        self.title_bar.setStyleSheet(
            f"QWidget#titleBar{{background:{THEME['card']};border-bottom:1px solid {THEME['border']};}}"
        )
        tb_layout = QHBoxLayout(self.title_bar)
        tb_layout.setContentsMargins(16, 0, 12, 0)
        tb_layout.setSpacing(12)

        # v4.300：品牌只保留侧栏一处；顶栏不再重复 Logo/应用名。
        # 左右 stretch 让当前对话搜索在可用区域内居中，窗口按钮仍固定右侧。
        tb_layout.addStretch(1)

        # ---- 搜索框（可伸缩：200~480，宽屏顶满 480，窄窗不再挤爆顶栏）----
        # v4.199.0：原来是 setFixedSize(480,36)。窗口一窄，Logo/头像/三个系统按钮
        # 的必需宽度 (~320px) 加上 480 的固定搜索框就溢出了；而这条搜索框的真实
        # 作用域只是「当前对话」(见 _search_in_chat)，本不该占掉顶栏一半的死宽度。
        # 改成 FixedHeight + Min/Max + stretch：宽屏吃掉多余空间上限 480，窄屏收到 200。
        self.search_box = QLineEdit()
        self.search_box.setFixedHeight(36)
        self.search_box.setMinimumWidth(200)
        self.search_box.setMaximumWidth(480)
        # placeholder 必须说清作用域。旧文案「搜索对话、文件、工具…」承诺了三个域，
        # 实际只搜当前会话 —— 用户搜文件或工具搜不到，第一反应是「搜索坏了」。
        self.search_box.setPlaceholderText("搜索当前对话…（Enter 下一处）")
        self.search_box.setToolTip(
            "在当前对话里搜索\nEnter 下一处 · Shift+Enter 上一处 · Esc 清除")
        self.search_box.setStyleSheet(
            f"QLineEdit{{background:{THEME['bg']};border:1px solid {THEME['border']};"
            f"border-radius:18px;padding:0 16px;font-size:13px;color:{THEME['text']};}}"
            f"QLineEdit:hover{{border-color:{THEME['border_hover']};}}"
            f"QLineEdit:focus{{border:1px solid {THEME['accent']};}}")
        # stretch=1：与后面那个 addStretch(1) 对半分剩余空间，再由 min/max 收敛到 200~480。
        tb_layout.addWidget(self.search_box, 1)
        # v4.75：对话内搜索（回车搜索 / Shift+回车上一处 / Esc 清除）
        self.search_box.installEventFilter(self)

        tb_layout.addStretch(1)

        # ---- 右侧头像（v4.299.0：自定义头像，点击更换）----
        self.user_avatar = _make_avatar_label(34)
        self.user_avatar.clicked.connect(self._change_user_avatar)
        tb_layout.addWidget(self.user_avatar)

        # ---- 系统按钮 ----
        btn_base = (
            "QPushButton{{background:transparent;color:{dim};border:none;font-size:13px;}}"
            "QPushButton:hover{{background:rgba(32,33,36,0.06);color:{text};}}"
        ).format(dim=THEME["dim"], text=THEME["text"])
        close_base = (
            f"QPushButton{{background:transparent;color:{THEME['dim']};border:none;"
            f"font-size:{THEME['font_icon_btn']};}}"
            f"QPushButton:hover{{background:{THEME['danger']};color:white;}}"
        )
        btn_w, btn_h = 44, 48
        self.min_btn = QPushButton("—")
        self.min_btn.setFixedSize(btn_w, btn_h)
        self.min_btn.setStyleSheet(btn_base)
        self.min_btn.clicked.connect(self.showMinimized)
        tb_layout.addWidget(self.min_btn)
        self.max_btn = QPushButton("□")
        self.max_btn.setFixedSize(btn_w, btn_h)
        self.max_btn.setStyleSheet(btn_base)
        self.max_btn.clicked.connect(self._toggle_maximize)
        tb_layout.addWidget(self.max_btn)
        self.close_btn = QPushButton("✕")
        self.close_btn.setFixedSize(btn_w, btn_h)
        self.close_btn.setStyleSheet(close_base)
        self.close_btn.clicked.connect(self.close)
        tb_layout.addWidget(self.close_btn)

        # ---- 窗口拖动 ----
        self._drag_pos = None
        self.title_bar.mousePressEvent = self._title_bar_mouse_press
        self.title_bar.mouseMoveEvent = self._title_bar_mouse_move
        self.title_bar.mouseReleaseEvent = self._title_bar_mouse_release
        self.title_bar.mouseDoubleClickEvent = self._title_bar_double_click

    def _go_home(self):
        """点击 Logo 返回首页。"""
        self.main_stack.setCurrentIndex(0)
        self._update_nav_styles(-1)

    def _toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
            self.max_btn.setText("\u25a1")
        else:
            self.showMaximized()
            self.max_btn.setText("\u2750")

    def _title_bar_mouse_press(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint()

    def _title_bar_mouse_move(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            delta = event.globalPosition().toPoint() - self._drag_pos
            self.move(self.pos() + delta)
            self._drag_pos = event.globalPosition().toPoint()

    def _title_bar_mouse_release(self, event):
        self._drag_pos = None

    def _title_bar_double_click(self, event):
        if event.button() == Qt.LeftButton:
            self._toggle_maximize()

    # ============ 欢迎页 ============
    def _build_welcome_page(self):
        """欢迎页：居中问候 + 大输入区 + 四个轻建议；最近会话归侧栏。"""
        from theme_qss import label_body, label_second, scroll_transparent, drop_shadow
        wl = QVBoxLayout(self.welcome_page)
        wl.setContentsMargins(24, 20, 24, 20)
        wl.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet(scroll_transparent())
        scroll_content = QWidget()
        scroll_content.setStyleSheet("background:transparent;")
        scl = QVBoxLayout(scroll_content)
        scl.setContentsMargins(24, 24, 24, 24)
        scl.setSpacing(0)
        scl.addStretch(1)

        hour = datetime.now().hour
        if hour < 6:
            greeting_text = "夜深了"
        elif hour < 12:
            greeting_text = "上午好"
        elif hour < 14:
            greeting_text = "中午好"
        elif hour < 18:
            greeting_text = "下午好"
        else:
            greeting_text = "晚上好"

        badge = QLabel(f"{APP_VERSION} · 你的本地 AI 搭档")
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(
            f"color:{THEME['accent']};background:{THEME['card_blue_bg']};"
            f"border-radius:10px;padding:6px 12px;"
            + label_second(color_key="accent", weight="semibold"))
        scl.addWidget(badge, 0, Qt.AlignCenter)
        scl.addSpacing(18)

        title = QLabel(f"{greeting_text}，大哥。\n今天想做点什么？")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(
            f"font-size:32px;font-weight:700;color:{THEME['text']};"
            f"letter-spacing:-0.5px;line-height:1.3;")
        scl.addWidget(title)
        scl.addSpacing(10)
        subtitle = QLabel("写文案、对表格、生图、跑军团 —— 一句话就行。")
        subtitle.setAlignment(Qt.AlignCenter)
        subtitle.setStyleSheet(label_second() + "background:transparent;")
        scl.addWidget(subtitle)
        scl.addSpacing(28)

        # 大输入区：上行输入，下行附件/路由/发送；只保留一条真实发送链。
        quick_center = QHBoxLayout()
        quick_center.setContentsMargins(0, 0, 0, 0)
        quick_center.addStretch(1)
        quick_box = QFrame()
        quick_box.setObjectName("welcomeQuickBox")
        quick_box.setMinimumWidth(320)
        quick_box.setMaximumWidth(680)
        quick_box.setStyleSheet(
            f"QFrame#welcomeQuickBox{{background:{THEME['card']};"
            f"border:1px solid {THEME['border']};border-radius:16px;}}")
        drop_shadow(quick_box)
        qb_lay = QVBoxLayout(quick_box)
        qb_lay.setContentsMargins(18, 12, 18, 12)
        qb_lay.setSpacing(8)
        self.welcome_input = QLineEdit()
        self.welcome_input.setPlaceholderText("输入你的需求，或拖入文件…")
        self.welcome_input.setStyleSheet(
            f"QLineEdit{{background:transparent;border:none;font-size:15px;"
            f"color:{THEME['text']};padding:10px 0;}}")
        self.welcome_input.returnPressed.connect(self._welcome_quick_send)
        qb_lay.addWidget(self.welcome_input)

        quick_bar = QHBoxLayout()
        quick_bar.setSpacing(8)
        self.welcome_attach_btn = QPushButton("＋ 附件")
        self.welcome_attach_btn.setFixedHeight(32)
        self.welcome_attach_btn.setCursor(Qt.PointingHandCursor)
        self.welcome_attach_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['panel2']};color:{THEME['dim']};"
            f"border:none;border-radius:8px;padding:0 12px;font-size:{THEME['font_second']};}}"
            f"QPushButton:hover{{background:{THEME['card_blue_bg']};color:{THEME['accent']};}}")
        self.welcome_attach_btn.clicked.connect(self._on_attach_file)
        quick_bar.addWidget(self.welcome_attach_btn)
        quick_bar.addStretch(1)
        route_lbl = QLabel("Auto · 智能路由")
        route_lbl.setAlignment(Qt.AlignCenter)
        route_lbl.setStyleSheet(label_second() + "background:transparent;")
        quick_bar.addWidget(route_lbl)
        quick_send = QPushButton("↑")
        quick_send.setFixedSize(34, 34)
        quick_send.setCursor(Qt.PointingHandCursor)
        quick_send.setToolTip("发送")
        quick_send.setStyleSheet(
            f"QPushButton{{background:{THEME['accent']};color:white;border:none;"
            f"border-radius:17px;font-size:{THEME['font_icon_btn']};font-weight:600;}}"
            f"QPushButton:hover{{background:{THEME['accent_hover']};}}")
        quick_send.clicked.connect(self._welcome_quick_send)
        quick_bar.addWidget(quick_send)
        qb_lay.addLayout(quick_bar)
        # 输入卡权重 4、两侧各 1：宽屏可达到设计的 680px，
        # 不再被三个等权 stretch 挤成可用宽度的三分之一。
        quick_center.addWidget(quick_box, 4)
        quick_center.addStretch(1)
        scl.addLayout(quick_center)
        scl.addSpacing(24)

        # ---- 4 个轻建议（保留 card_data / prompts 的既有契约）----
        # v4.199.0：换掉旧的「写文章 / 写代码 / 做设计」。那三张的问题是
        # **说的事和这个产品没关系** —— 它们回答的是「AI 能干什么」这种通用问题，
        # 而这个产品真正需要首页承担的，是「能力发现」：
        #   文件对账 / 生图 / 数字人视频 / 军团编排，这几项藏得深，不摆出来等于没有。
        #   （真要写一篇文章，输入框就在下面，不需要一张卡提醒。）
        # 图标直接复用导航图标集 _NAV_ICONS，不新增绘制代码。
        cards_row = QHBoxLayout()
        cards_row.setSpacing(14)

        card_data = [
            ("blue",   "文档", "文件对账", "核对表格差异"),
            ("orange", "生图", "生成配图", "一句话出图"),
            ("purple", "数字人", "数字人视频", "照片配台词"),
            ("green",  "军团", "军团编排", "多 Agent 流水线"),
        ]

        self.welcome_cards = []
        for color_key, icon_str, card_title, card_desc in card_data:
            card = QPushButton()
            card.setMinimumSize(180, 52)
            card.setFixedHeight(52)
            card.setCursor(Qt.PointingHandCursor)
            card.setToolTip(card_title + " · " + card_desc)
            card_icon_color = THEME.get(f"card_{color_key}_icon", THEME["accent"])
            _ic = QColor(card_icon_color)
            chip_bg = (f"rgba({_ic.red()},{_ic.green()},{_ic.blue()},0.12)"
                       if _ic.isValid() else THEME["card_blue_bg"])
            card.setStyleSheet(
                f"QPushButton{{background:{THEME['card']};"
                f"border:1px solid {THEME['border']};border-radius:10px;text-align:left;}}"
                f"QPushButton:hover{{border-color:{THEME['accent']};"
                f"background:{THEME['card_blue_bg']};}}")

            card_lay = QHBoxLayout(card)
            card_lay.setContentsMargins(12, 6, 10, 6)
            card_lay.setSpacing(8)
            card_icon_lbl = QLabel()
            card_icon_lbl.setFixedSize(28, 28)
            card_icon_lbl.setAlignment(Qt.AlignCenter)
            card_icon_lbl.setPixmap(_nav_icon_pixmap(icon_str, card_icon_color, 22, device_ratio=1.0))
            card_icon_lbl.setStyleSheet(f"background:{chip_bg};border-radius:8px;border:none;")
            card_lay.addWidget(card_icon_lbl, 0, Qt.AlignVCenter)

            # 标题与短说明同一行：是轻建议，不再渲染成两行的迷你说明书。
            txt_row = QHBoxLayout()
            txt_row.setContentsMargins(0, 0, 0, 0)
            txt_row.setSpacing(6)
            title_lbl = QLabel(card_title)
            title_lbl.setStyleSheet(
                label_body(weight="semibold") + "background:transparent;border:none;")
            txt_row.addWidget(title_lbl)
            desc_lbl = QLabel("· " + card_desc)
            desc_lbl.setStyleSheet(
                f"font-size:{THEME['font_second']};color:{THEME['dim']};"
                f"background:transparent;border:none;")
            txt_row.addWidget(desc_lbl, 1)
            card_lay.addLayout(txt_row, 1)
            card.clicked.connect(self._on_welcome_card)
            self.welcome_cards.append(card)
            cards_row.addWidget(card, 1)

        scl.addLayout(cards_row)
        scl.addStretch(1)
        scroll.setWidget(scroll_content)
        wl.addWidget(scroll)

    def _filter_sidebar_sessions(self, _text=""):
        """侧栏搜索只过滤用户会话，不改当前会话，也不触发页面跳转。"""
        self._refresh_recent_on_welcome()

    def _refresh_recent_on_welcome(self):
        """刷新侧栏最近会话（方法名保留，兼容既有调用与空态判据）。"""
        from theme_qss import label_body, label_micro
        layout = getattr(self, "sidebar_session_layout", None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        query = self.sidebar_session_search.text().strip() if hasattr(
            self, "sidebar_session_search") else ""
        sessions = [s for s in self.store.all_sorted(query=query)
                    if not str(s.sid).startswith(automation.SESSION_SID_PREFIX)][:3]
        if not sessions:
            if query:
                empty = QLabel("没有匹配的对话")
                empty.setAlignment(Qt.AlignCenter)
                empty.setStyleSheet(label_micro() + "padding:12px;background:transparent;")
                layout.addWidget(empty)
            else:
                layout.addWidget(empty_state(
                    "还没有对话",
                    hint="点击下方开始你的第一条对话",
                    action="新建对话", on_action=self._new_session, icon="对话"))
            return

        for s in sessions:
            sid = s.sid
            title = s.title or "新会话"
            display = title if len(title) <= 22 else title[:21] + "…"
            active = sid == self.store.active_sid
            row = QPushButton()
            row.setFixedHeight(56)
            row.setCursor(Qt.PointingHandCursor)
            row.setContextMenuPolicy(Qt.CustomContextMenu)
            row.setToolTip("点击继续对话；右键可重命名、置顶或删除")
            row.setStyleSheet(
                f"QPushButton{{background:{THEME['card_blue_bg'] if active else 'transparent'};"
                f"border:none;border-radius:8px;text-align:left;padding:0;}}"
                f"QPushButton:hover{{background:{THEME['sidebar_hover']};}}")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 5, 10, 5)
            rl.setSpacing(0)
            txt_col = QVBoxLayout()
            txt_col.setContentsMargins(0, 0, 0, 0)
            txt_col.setSpacing(2)
            lbl = QLabel(("★ " if getattr(s, "pinned", False) else "") + display)
            lbl.setStyleSheet(
                label_body(color_key="accent" if active else "text",
                           weight="semibold" if active else "medium")
                + "background:transparent;border:none;")
            txt_col.addWidget(lbl)
            # 行内短摘要故意不接 empty_state；空会话与有摘要的会话仍保持同一行高。
            preview_lbl = QLabel(_session_preview(s) or "还没有消息")
            preview_lbl.setStyleSheet(
                f"{label_micro()}background:transparent;border:none;")
            txt_col.addWidget(preview_lbl)
            rl.addLayout(txt_col, 1)
            row.clicked.connect(lambda _, s=sid: self._switch_session(s))
            row.customContextMenuRequested.connect(
                lambda pos, s=sid: self._open_sidebar_session_menu(s, pos))
            layout.addWidget(row)

    def _open_sidebar_session_menu(self, sid, pos):
        """侧栏会话右键：复用既有重命名/置顶/删除链，不另造数据逻辑。"""
        s = self.store.sessions.get(sid)
        if s is None:
            return
        menu = QMenu(self)
        act_rename = menu.addAction("重命名对话")
        act_pin = menu.addAction("取消置顶" if getattr(s, "pinned", False) else "置顶对话")
        menu.addSeparator()
        act_delete = menu.addAction("删除对话")
        chosen = menu.exec(self.sender().mapToGlobal(pos))
        if chosen == act_rename:
            if sid != self.store.active_sid:
                self._switch_session(sid)
            self._rename_session()
        elif chosen == act_pin:
            self.store.set_pinned(sid, not getattr(s, "pinned", False))
            self._refresh_session_combo()
            self._refresh_recent_on_welcome()
        elif chosen == act_delete:
            self._request_delete_session(sid, s.title or "新会话")

    # ============ 侧边栏（新对话 + 会话 + 导航）============
    def _build_sidebar(self):
        """侧栏：Logo + 新对话 + 会话搜索/列表 + 功能导航 + 用户区。"""
        from theme_qss import label_body, label_micro, scroll_transparent
        self.sidebar = QWidget()
        self.sidebar.setFixedWidth(NAV_EXPANDED_W)
        self.sidebar.setStyleSheet(
            f"QWidget#sidebarWidget{{background:{THEME['sidebar']};border-right:1px solid {THEME['border']};}}")
        self.sidebar.setObjectName("sidebarWidget")
        sb = QVBoxLayout(self.sidebar)
        sb.setContentsMargins(12, 14, 12, 12)
        sb.setSpacing(8)

        # ---- Logo 行 ----
        logo_row = QHBoxLayout()
        logo_icon = QLabel()
        logo_icon.setFixedSize(28, 28)
        logo_icon.setScaledContents(True)
        logo_icon.setPixmap(QPixmap(resource_path("images/logo.png")).scaled(
            28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo_row.addWidget(logo_icon)
        logo_name = QLabel("小臭玩AI")
        logo_name.setStyleSheet(
            f"font-size:16px;font-weight:600;color:{THEME['text']};padding-left:8px;background:transparent;")
        logo_name.setCursor(Qt.PointingHandCursor)
        logo_name.setToolTip("返回欢迎页")
        logo_name.mousePressEvent = lambda e: self._go_home()
        logo_row.addWidget(logo_name, 1)
        sb.addLayout(logo_row)
        sb.addSpacing(12)
        # v4.198.0：折叠态要藏掉文字，留引用（详见 _set_sidebar_collapsed）
        self._sidebar_logo_name = logo_name

        self.sidebar_new_btn = QPushButton("＋ 新对话")
        self.sidebar_new_btn.setFixedHeight(40)
        self.sidebar_new_btn.setCursor(Qt.PointingHandCursor)
        self.sidebar_new_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['accent']};color:{THEME['white']};"
            f"border:none;border-radius:10px;font-size:{THEME['font_body']};font-weight:600;}}"
            f"QPushButton:hover{{background:{THEME['accent_hover']};}}")
        self.sidebar_new_btn.clicked.connect(self._new_session)
        sb.addWidget(self.sidebar_new_btn)

        self.sidebar_session_search = QLineEdit()
        self.sidebar_session_search.setFixedHeight(34)
        self.sidebar_session_search.setPlaceholderText("搜索对话…")
        self.sidebar_session_search.setClearButtonEnabled(True)
        self.sidebar_session_search.setStyleSheet(
            f"QLineEdit{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 10px;color:{THEME['text']};"
            f"font-size:{THEME['font_second']};}}"
            f"QLineEdit:focus{{border-color:{THEME['accent']};}}")
        self.sidebar_session_search.textChanged.connect(self._filter_sidebar_sessions)
        sb.addWidget(self.sidebar_session_search)

        self.sidebar_recent_header = QWidget()
        recent_head = QHBoxLayout(self.sidebar_recent_header)
        recent_head.setContentsMargins(4, 2, 0, 0)
        recent_head.setSpacing(4)
        recent_title = QLabel("最近对话")
        recent_title.setStyleSheet(label_micro() + "background:transparent;font-weight:600;")
        recent_head.addWidget(recent_title, 1)
        all_btn = QPushButton("全部")
        all_btn.setFixedHeight(32)
        all_btn.setCursor(Qt.PointingHandCursor)
        all_btn.setToolTip("打开完整会话管理")
        all_btn.setStyleSheet(
            f"QPushButton{{background:transparent;border:none;color:{THEME['accent']};"
            f"font-size:{THEME['font_second']};padding:0 6px;}}"
            f"QPushButton:hover{{color:{THEME['accent_hover']};}}")
        all_btn.clicked.connect(self._open_session_manager)
        recent_head.addWidget(all_btn)
        sb.addWidget(self.sidebar_recent_header)

        self.sidebar_session_container = QWidget()
        self.sidebar_session_container.setStyleSheet("background:transparent;")
        self.sidebar_session_layout = QVBoxLayout(self.sidebar_session_container)
        self.sidebar_session_layout.setContentsMargins(0, 0, 0, 0)
        self.sidebar_session_layout.setSpacing(3)
        sb.addWidget(self.sidebar_session_container)

        # ---- 功能导航（下标与 main_stack 保持一一对应）----
        self.nav_buttons = []
        self._nav_group_labels = []   # v4.198.0：组标题（折叠时隐藏）
        # 面板挂载范式（整合工作台）：
        #   nav_defs 顺序 == main_stack 页面顺序（首页占 index 0，不在 nav 中）。
        #   新增面板只需：① 在此按序插入 (label, icon)；② 在 _init_ui 的 main_stack
        #   中按同一相对位置 addWidget 一个 QWidget 并调用其 _build_*_page；
        #   ③ _build_*_page 内懒导入对应面板模块（如 digital_twin_panel）委托构建。
        #   _switch_nav(idx) -> main_stack.setCurrentIndex(idx+1) 自动保持同步。
        # v4.114：icon 字段改为 _NAV_ICONS 的中文 key（SVG 渲染），不再用 emoji
        nav_defs = [
            ("对话", "对话"),
            ("编排", "编排"),
            ("军团", "军团"),
            ("生图", "生图"),
            ("生视频", "生视频"),
            ("数字人", "数字人"),
            ("导演台", "导演台"),
            ("工具", "工具"),
            ("任务", "任务"),
            ("设置", "设置"),
        ]
        nav_container = QWidget()
        nav_lay = QVBoxLayout(nav_container)
        nav_lay.setContentsMargins(0, 0, 0, 0)
        nav_lay.setSpacing(4)
        # v4.198.0：分组只决定「在哪一项前面插一条组标题」，
        # 不参与 enumerate —— i 仍然严格等于 nav_defs 的下标，页面栈绑定不动。
        _group_of = {}
        for _gname, _members in NAV_GROUPS:
            for _m in _members:
                _group_of[_m] = _gname
        self._nav_group_of = dict(_group_of)
        self._nav_index_by_label = {}
        # v4.300：默认展示完整功能导航；保留「收起」作为用户主动精简的出口。
        self._nav_more_open = True
        self._nav_more_wrap = None
        self._nav_more_btn = None
        _cur_group = None
        _more_lay = None
        for i, (label, icon) in enumerate(nav_defs):
            _g = _group_of.get(label)
            self._nav_index_by_label[label] = i
            _in_more = _g in NAV_MORE_GROUPS
            if _in_more and self._nav_more_wrap is None:
                more_btn = QPushButton()
                more_btn.setFixedHeight(38)
                more_btn.setCursor(Qt.PointingHandCursor)
                mbox = QWidget(more_btn)
                mbox.setStyleSheet("background:transparent;")
                mil = QHBoxLayout(mbox)
                mil.setContentsMargins(12, 0, 8, 0)
                mil.setSpacing(8)
                m_text = QLabel("收起")
                from theme_qss import label_body as _label_body
                m_text.setStyleSheet(
                    _label_body(color_key="dim", weight="medium") + "background:transparent;")
                mil.addWidget(m_text, 1)
                mbl = QVBoxLayout(more_btn)
                mbl.setContentsMargins(0, 0, 0, 0)
                mbl.addWidget(mbox)
                more_btn.setProperty("textLbl", m_text)
                more_btn.setProperty("iconBox", mbox)
                more_btn.setStyleSheet(
                    f"QPushButton{{background:transparent;color:{THEME['dim']};border:none;"
                    f"border-radius:8px;}}"
                    f"QPushButton:hover{{background:{THEME['blue_hover']};color:{THEME['text']};}}")
                more_btn.clicked.connect(self._toggle_nav_more)
                # v4.288.3：不再在此处 addWidget——「收起/更多」开关挪到导航列表
                # 底部（nav_container 挂入后补挂），原先插在「对话」pill 正下方，
                # 开合控件卡在导航流最顶上截断了「对话→协作」的视觉顺序。
                self._nav_more_btn = more_btn
                self._nav_more_wrap = QWidget()
                _more_lay = QVBoxLayout(self._nav_more_wrap)
                _more_lay.setContentsMargins(0, 0, 0, 0)
                _more_lay.setSpacing(4)
                self._nav_more_wrap.setVisible(True)
                nav_lay.addWidget(self._nav_more_wrap)
            target = _more_lay if _in_more else nav_lay
            if _g is not None and _g != _cur_group:
                _cur_group = _g
                # 「对话」本身就是主导航，不再加一条同名组标题
                if _g != "对话":
                    if self._nav_group_labels:
                        # v4.288.3：10→16——组与组之间原来只隔 10px，
                        # 「协作/创作/系统」标题和项目挤在一起没有呼吸感。
                        target.addSpacing(12)
                    _gl = QLabel(_g)
                    _gl.setStyleSheet(
                        f"color:{THEME['faint']};font-size:{THEME['font_micro']};"
                        f"padding-left:12px;padding-top:2px;background:transparent;")
                    target.addWidget(_gl)
                    self._nav_group_labels.append(_gl)
            # v4.114：SVG 线性图标替代 emoji——矢量描边风格统一，基线天然齐平，
            # 选中态由 _update_nav_styles 重新渲染为白色
            btn = QPushButton()
            box = QWidget(btn)
            box.setStyleSheet("background:transparent;")
            il = QHBoxLayout(box)
            il.setContentsMargins(12, 0, 8, 0)
            il.setSpacing(8)
            icon_lbl = QLabel()
            icon_lbl.setFixedSize(18, 18)
            icon_lbl.setAlignment(Qt.AlignCenter)
            icon_lbl.setStyleSheet("background:transparent;")
            icon_lbl.setPixmap(_nav_icon_pixmap(icon, THEME["dim"], 18))
            text_lbl = QLabel(label)
            text_lbl.setStyleSheet(
                label_body(color_key="dim", weight="medium") + "background:transparent;")
            il.addWidget(icon_lbl)
            il.addWidget(text_lbl, 1)
            bl = QVBoxLayout(btn)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.addWidget(box)
            btn.setProperty("iconLbl", icon_lbl)
            btn.setProperty("textLbl", text_lbl)
            btn.setProperty("navIcon", icon)
            btn.setProperty("iconBox", box)   # v4.198.0：折叠时改它的内边距让图标居中
            btn.setProperty("navMore", _in_more)
            btn.setFixedHeight(38)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _, idx=i: self._switch_nav(idx))
            target.addWidget(btn)
            self.nav_buttons.append(btn)
            # v4.135.0：记住「军团」的导航下标（避免在别处写死数字，插入新项不串页）
            if label == "军团":
                self._legion_nav_idx = i
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav_scroll.setFrameShape(QFrame.NoFrame)
        nav_scroll.setStyleSheet(scroll_transparent())
        nav_scroll.setWidget(nav_container)
        sb.addWidget(nav_scroll, 1)
        self._sidebar_nav_scroll = nav_scroll

        # v4.288.3：「收起/更多」开关补挂到导航列表底部——wrap（折叠组容器）
        # 仍在「对话」之后原位，只挪开关本身；开关贴着列表末尾、User 区之前，
        # 符合「先看完所有入口，最后才是开合」的阅读顺序。
        if self._nav_more_btn is not None:
            nav_lay.addWidget(self._nav_more_btn)

        # ---- 用户区（固定底部；v4.299.0：自定义头像，点击更换）----
        user_row = QHBoxLayout()
        avatar = _make_avatar_label(34)
        self._sidebar_avatar = avatar
        avatar.clicked.connect(self._change_user_avatar)
        user_row.addWidget(avatar)
        uname = QLabel("大哥")
        uname.setStyleSheet(
            label_body(weight="medium") + "background:transparent;")
        user_row.addWidget(uname, 1)
        online = QLabel("本地模式")
        online.setStyleSheet(label_micro() + "background:transparent;")
        user_row.addWidget(online)
        sb.addLayout(user_row)
        self._sidebar_uname = uname      # v4.198.0：折叠时隐藏
        self._sidebar_online = online
        self._nav_collapsed = False      # 初始为展开（宽度由 _init_ui 决定，见 resizeEvent）

        self._update_nav_styles(-1)

    def _change_user_avatar(self):
        """v4.299.0：点击用户头像 → 弹出「更换 / 恢复默认」菜单。"""
        import ui_avatar
        from PySide6.QtGui import QCursor
        menu = QMenu(self)
        act_change = menu.addAction("更换头像…")
        act_reset = menu.addAction("恢复默认头像")
        act_reset.setEnabled(ui_avatar.has_custom_avatar())
        chosen = menu.exec(QCursor.pos())
        if chosen == act_change:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择头像图片", "",
                "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp)")
            if not path:
                return
            ok, msg = ui_avatar.set_custom_avatar(path)
            if not ok:
                QMessageBox.warning(self, "更换头像", msg)
            self._refresh_user_avatars()
        elif chosen == act_reset:
            ui_avatar.clear_custom_avatar()
            self._refresh_user_avatars()

    def _refresh_user_avatars(self):
        """更换/恢复后，同步刷新顶栏与侧栏两处头像。"""
        for lbl in (getattr(self, "user_avatar", None),
                    getattr(self, "_sidebar_avatar", None)):
            if lbl is not None and hasattr(lbl, "refresh"):
                lbl.refresh()

    def _set_sidebar_collapsed(self, collapsed):
        """v4.198.0：侧栏展开/折叠切换（纯视觉，不动页面栈、不动导航下标）。

        折叠态只留 64px 图标栏：文字（组标题/导航文字/Logo 名/用户名）隐藏，
        图标内边距改为居中。**短路是必须的** —— resizeEvent 每帧都来，
        没有 `== collapsed` 判断的话拖动窗口边框会疯狂重排。

        为什么不做成手动折叠按钮：DESIGN.md §8 的诉求是「窄屏别占地方」，
        加按钮反而多一个要学的控件；自动折叠用户不用管。
        """
        if getattr(self, "_nav_collapsed", None) == collapsed:
            return
        if not hasattr(self, "sidebar") or self.sidebar is None:
            return
        self._nav_collapsed = collapsed
        self.sidebar.setFixedWidth(NAV_COLLAPSED_W if collapsed else NAV_EXPANDED_W)
        try:
            if getattr(self, "_sidebar_logo_name", None) is not None:
                self._sidebar_logo_name.setVisible(not collapsed)
            if getattr(self, "sidebar_new_btn", None) is not None:
                self.sidebar_new_btn.setText("＋" if collapsed else "＋ 新对话")
            for _w in (getattr(self, "sidebar_session_search", None),
                       getattr(self, "sidebar_recent_header", None),
                       getattr(self, "sidebar_session_container", None)):
                if _w is not None:
                    _w.setVisible(not collapsed)
            for _lbl in getattr(self, "_nav_group_labels", []) or []:
                _lbl.setVisible(not collapsed)
            _extra = []
            if getattr(self, "_nav_more_btn", None) is not None:
                _extra.append(self._nav_more_btn)
            for _btn in (getattr(self, "nav_buttons", []) or []) + _extra:
                _tl = _btn.property("textLbl")
                if _tl is not None:
                    _tl.setVisible(not collapsed)
                _box = _btn.property("iconBox")
                if _box is not None:
                    # 展开：图标距左 16px；折叠：64px 宽里居中（(64-18)/2 = 23）
                    _box.layout().setContentsMargins(
                        23 if collapsed else 16, 0, 23 if collapsed else 8, 0)
            for _w in (getattr(self, "_sidebar_uname", None),
                       getattr(self, "_sidebar_online", None)):
                if _w is not None:
                    _w.setVisible(not collapsed)
        except Exception:
            pass

    def resizeEvent(self, event):
        """v4.198.0：窄屏自动折叠侧栏（DESIGN.md §8 此前只写在规范里，代码没做）。"""
        try:
            self._set_sidebar_collapsed(self.width() < NAV_COLLAPSE_WIDTH)
        except Exception:
            pass
        try:
            super().resizeEvent(event)
        except Exception:
            pass

    def _update_nav_styles(self, active):
        """导航选中态：浅蓝底 + 蓝色文字/图标；active=-1 表示欢迎页。"""
        from theme_qss import label_body
        for i, btn in enumerate(self.nav_buttons):
            text_lbl = btn.property("textLbl")
            icon_lbl = btn.property("iconLbl")
            icon_name = btn.property("navIcon")
            if i == active:
                btn.setStyleSheet(
                    f"QPushButton{{background:{THEME['card_blue_bg']};color:{THEME['accent']};"
                    f"border:none;border-radius:8px;}}"
                    f"QPushButton:hover{{background:{THEME['sidebar_hover']};}}")
                if text_lbl:
                    text_lbl.setStyleSheet(
                        label_body(color_key="accent", weight="semibold") + "background:transparent;")
                if icon_lbl and icon_name:
                    icon_lbl.setPixmap(_nav_icon_pixmap(icon_name, THEME["accent"], 18))
            else:
                btn.setStyleSheet(
                    f"QPushButton{{background:transparent;color:{THEME['dim']};border:none;"
                    f"border-radius:8px;}}"
                    f"QPushButton:hover{{background:{THEME['blue_hover']};color:{THEME['text']};}}")
                if text_lbl:
                    text_lbl.setStyleSheet(
                        label_body(color_key="dim", weight="medium") + "background:transparent;")
                if icon_lbl and icon_name:
                    icon_lbl.setPixmap(_nav_icon_pixmap(icon_name, THEME["dim"], 18))

    def _toggle_nav_more(self):
        self._set_nav_more_open(not getattr(self, "_nav_more_open", False))

    def _set_nav_more_open(self, open_):
        """展开/收起「更多」。深链进专用页时也会打开，避免高亮藏在折叠里。"""
        self._nav_more_open = bool(open_)
        wrap = getattr(self, "_nav_more_wrap", None)
        if wrap is not None:
            wrap.setVisible(self._nav_more_open)
        btn = getattr(self, "_nav_more_btn", None)
        if btn is not None and not getattr(self, "_nav_collapsed", False):
            tl = btn.property("textLbl")
            if tl is not None:
                tl.setText("收起" if self._nav_more_open else "更多")

    def _open_nav_label(self, label):
        """欢迎卡 / 深链按导航名进专用页，不要求用户先自己点开「更多」。"""
        idx = getattr(self, "_nav_index_by_label", {}).get(label)
        if idx is None:
            return
        self._switch_nav(idx)

    def _switch_nav(self, index):
        """导航切换：nav 序号 -> 主栈页面(nav+1，首页占0)。"""
        try:
            btn = self.nav_buttons[index]
            if btn.property("navMore"):
                self._set_nav_more_open(True)
        except Exception:
            pass
        _si = index + 1
        self._ensure_lazy_page(_si)      # v4.152：内容延迟构建的兜底（见下）
        self.main_stack.setCurrentIndex(_si)
        self._update_nav_styles(index)

    def _ensure_lazy_page(self, stack_index):
        """v4.152：把「内容构建推迟到 show 之后」的页面按需补建。

        v4.152：军团页 / 导演台推迟到 show 之后（_post_show_heavy 预热）。
        v4.152.2：其余 7 个非首屏页（编排/生图/生视频/数字人/工具/自动化/设置）
        也改成**首次切页时才建** —— 真实 GUI 口径实测，这些页面的 widget 挂载
        全都在付「样式匹配」成本（addWidget 331 次里 195ms 分摊 + 3 次慢调用 363ms），
        而首屏只用得到 welcome(0) 与 chat(1)，不点就是纯浪费。

        三个要点（LEARNINGS L084 的教训）：
        1. 用**控件对象比对**而不是硬编码下标 —— 页面增删不会静默错位；
        2. 用 `_lazy_built` 集合去重 —— `_switch_nav` **每次切页都会进来**；
        3. 失败不置位，留重试余地。
        """
        try:
            w = self.main_stack.widget(stack_index)
        except Exception:
            return
        for page, builder, name in (
                (getattr(self, "legion_page", None), self._build_legion_page, "legion"),
                (getattr(self, "director_page", None), self._build_director_page, "director"),
                (getattr(self, "orchestrate_page", None), self._build_orchestrate_page, "orchestrate"),
                (getattr(self, "image_page", None), self._build_image_page, "image"),
                (getattr(self, "video_page", None), self._build_video_page, "video"),
                (getattr(self, "twin_page", None), self._build_twin_page, "twin"),
                (getattr(self, "tools_page", None), self._build_tools_page, "tools"),
                (getattr(self, "automation_page", None), self._build_automation_page, "automation"),
                (getattr(self, "settings_page", None), self._build_settings_page, "settings")):
            if page is None or w is not page:
                continue
            if name in self._lazy_built:
                return
            self._lazy_built.add(name)
            try:
                builder()
            except Exception:
                self._lazy_built.discard(name)      # 失败可重试
                raise
            return

    def _open_session_manager(self):
        """v4.79：打开会话管理对话框（置顶/分组/批量删除/筛选）。"""
        try:
            dlg = SessionManagerDialog(self)
            dlg.exec()
        except Exception as e:
            log.warning("打开会话管理失败: %s", e)
        self._refresh_session_combo()
        self._refresh_recent_on_welcome()

    # ============ 欢迎页卡片点击 ============
    def _welcome_quick_send(self):
        """欢迎页大输入框：回车 / 点 ↑ → 填入对话页输入框、切到对话页并发送。"""
        text = self.welcome_input.text().strip()
        if not text:
            return
        self.input_box.setPlainText(text)
        self.welcome_input.clear()
        self._switch_nav(0)   # 对话页
        self.send()

    def _on_welcome_card(self):
        sender = self.sender()
        if not sender:
            return
        # 通过卡片索引确定
        idx = -1
        for i, card in enumerate(self.welcome_cards):
            if card is sender:
                idx = i
                break
        # ⚠️ 这里的 prompts 必须与上面 card_data 严格同序、等长：
        # 按下标取值，多一个少一个都不会报错（越界那条点了没反应），
        # 属于典型的**静默失真**，已由 tests/test_welcome_ia_199.py A1 条钉死。
        prompts = [
            "（先在输入框左侧添加文件）帮我核对这两份文件的差异，输出报告：",
            "帮我生成一张配图，画面是",
            "帮我做一条数字人口播视频，内容是",
            "用军团编排完成这个任务：",
        ]
        if 0 <= idx < len(prompts):
            text = prompts[idx]
            self.input_box.setPlainText(text)
            # v4.300.0：建议卡在欢迎页直接可见地回填，不再写进隐藏输入框假装有反馈。
            self.welcome_input.setText(text)
            self.welcome_input.setCursorPosition(len(text))
        self.welcome_input.setFocus()

    def _on_attach_file(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择文件")
        if not paths:
            return
        for p in paths:
            self._ingest_attachment(p)
        # 欢迎页选择附件后，文件标记也要在欢迎输入区可见，不能藏到对话页。
        if hasattr(self, "welcome_input") and self.main_stack.currentWidget() is self.welcome_page:
            self.welcome_input.setText(self.input_box.toPlainText().strip())
            self.welcome_input.setFocus()

    def _ingest_attachment(self, p):
        """v4.189：附件入口统一（加号选择 / 窗口拖拽共用）。
        音频走 ASR 转写（_attach_audio），其余复制进 incoming/ 并插标记。"""
        ext = os.path.splitext(p)[1].lower()
        if ext in (".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"):
            self._attach_audio(p)
        else:
            # v4.66：把附件复制进工作区 incoming/ 目录，并把相对路径写进消息，
            # 这样 read_file 能按相对路径直接找到它。否则只剩文件名，模型会去
            # dist 目录瞎找 → "文件不存在"，进而用 run_command 反复搜、刷屏。
            # v4.102 hotfix：Windows 文件名禁止 \ / : * ? " < > | 等字符，用户原
            # 文件名（如「涉密岗用AI | 一定要死守的3道脱敏底线✅.png」含竖线）会
            # 导致 shutil.copy2 抛非法字符异常、复制失败、图根本没进 incoming，
            # 标记指向不存在的文件 → 视觉模型收不到图、静默无响应。复制前先清洗
            # 非法字符，并重名去重避免覆盖；标记里用清洗后的名字，保证能对应上。
            # v4.164.0：附件落 WORKSPACE_DIR（工作区），不再落 APP_DIR（dist）
            inc_dir = os.path.join(WORKSPACE_DIR, "incoming")
            try:
                os.makedirs(inc_dir, exist_ok=True)
            except Exception:
                pass
            raw_base = os.path.basename(p)
            base = _sanitize_filename(raw_base) or "file"
            dst = os.path.join(inc_dir, base)
            # 重名去重：避免不同原文件清洗后同名互相覆盖
            if os.path.exists(dst):
                stem, sufx = os.path.splitext(base)
                i = 1
                while os.path.exists(dst):
                    dst = os.path.join(inc_dir, f"{stem}_{i}{sufx}")
                    i += 1
                base = os.path.basename(dst)
            try:
                import shutil
                shutil.copy2(p, dst)
            except Exception as e:
                self.input_box.insertPlainText(
                    f"\n[文件: {base}]（复制失败：{e}，请确认文件可访问）\n")
                self._on_input_changed()
                return
            self.input_box.insertPlainText(f"\n[文件: incoming/{base}]\n")
            self._on_input_changed()

    # ---- v4.189：窗口级拖拽添加附件（此前只有加号按钮，拖拽从未实现过） ----
    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasUrls() or md.hasText():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasUrls():
            files = [u.toLocalFile() for u in md.urls()]
            files = [f for f in files if f and os.path.isfile(f)]
            if files:
                e.acceptProposedAction()
                for f in files:
                    self._ingest_attachment(f)
                return
        if md.hasText():
            # 拖入的是文本（input_box 已关 acceptDrops，由窗口统一收）→ 原样插入
            self.input_box.insertPlainText(md.text())
            self._on_input_changed()
            e.acceptProposedAction()
            return
        e.ignore()

    def _attach_audio(self, path):
        """用户添加音频文件：自动 ASR 转写并填入输入框（复用 _ASRWorker）。"""
        sf = self.cfg.get("siliconflow", {})
        if not sf or not sf.get("api_key"):
            self.input_box.insertPlainText(
                f"\n[音频文件: {os.path.basename(path)}]"
                f"（未配置硅基流动 key，无法自动转写，请在设置填写后重试）\n"
            )
            self._on_input_changed()
            return
        self.status_label.setText(f"🎧 音频识别中：{os.path.basename(path)}")
        worker = _ASRWorker(path, sf)
        self._spawn_thread(worker)  # 审计修复 B2：局部 QThread 必须持有到 finished
        worker.sig_text.connect(
            lambda txt, p=path: self._on_attach_asr_done(p, txt)
        )
        worker.sig_error.connect(
            lambda msg, p=path: self._on_attach_asr_error(p, msg)
        )
        worker.start()

    def _on_attach_asr_done(self, path, text):
        base = os.path.basename(path)
        if not text:
            self.input_box.insertPlainText(f"\n[音频文件: {base}]（未识别出语音内容）\n")
            self.status_label.setText("音频未识别出内容")
        else:
            self.input_box.insertPlainText(f"\n[音频转写: {base}]\n{text}\n")
            self.status_label.setText("音频已转写，可直接发送")
        self._on_input_changed()

    def _on_attach_asr_error(self, path, msg):
        self.input_box.insertPlainText(
            f"\n[音频文件: {os.path.basename(path)}]（转写失败：{msg}）\n"
        )
        self.status_label.setText("音频转写失败")
        self._on_input_changed()

    # ============ 会话切换 ============
    def _sync_product_context(self):
        """v4.129：把当前会话标题同步给 product_layout 当「项目名」。

        落盘发生在工具调用时，tools.py 是纯函数拿不到窗口对象，只能靠这份
        模块级上下文。军团跑起来时由 legion_ui 覆盖成军团项目名（更明确）。
        """
        try:
            import product_layout
            s = self.store.active()
            product_layout.set_context(session_title=(getattr(s, "title", "") or ""))
        except Exception:
            pass

    def _reset_session_trust(self):
        """清空「本次会话信任」（v4.169.0 审查 P0-6）。

        `permission_engine` 只在窗口初始化时构造**一次**（见 `__init__`），
        而 `session_allow` / `session_trusted` 是**引擎实例上的状态**。
        原实现的切会话 / 新建会话 / 关闭会话都不清它 ——
        于是会话 A 里信任过 `run_python`，新建会话 B 仍然免确认，
        与弹窗上写的"本次会话"完全对不上（信任跨了会话边界）。

        三个入口都调用本方法：`_switch_session` / `_new_session` / `_close_session`。
        """
        try:
            pe = getattr(self, "permission_engine", None)
            if pe is not None:
                pe.session_allow.clear()
                pe.session_trusted = False
        except Exception:
            pass
        self.session_trusted = False
        try:
            self._sync_trust_badge()
        except Exception:
            pass

    def _switch_session(self, sid):
        self._reset_session_trust()   # v4.169.0 P0-6：信任不跨会话
        self.store.switch(sid)
        self._sync_product_context()   # v4.129
        self._rendered_msg_count = 0  # v4.60：切换会话重置增量渲染计数
        self._refresh_session_combo()
        self._render_messages(force_bottom=True)
        self._refresh_skill_buttons()
        self._update_skill_bar()
        self._refresh_deliverables()
        self._refresh_recent_on_welcome()
        # 跳转到对话页并高亮导航
        self.main_stack.setCurrentIndex(1)
        self._update_nav_styles(0)
        self.input_box.setFocus()
        self._scan_agent_resume()  # v4.101：切到有暂停任务的会话时提示「继续」

    def _delete_active_session(self):
        """删除当前对话：先确认，避免误删历史。"""
        sid = self.store.active_sid
        s = self.store.sessions.get(sid)
        if not s:
            return
        if self._busy:
            toast("正在处理，稍后再删除对话", kind="warn")
            return
        title = s.title or "新会话"
        n = len(self.store.sessions)
        extra = "（这是最后一个对话，将清空内容而非删除）" if n <= 1 else ""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("删除对话")
        box.setText(f"确定删除「{title}」吗？{extra}\n删除后不可恢复。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        # 中文按钮
        yes_btn = box.button(QMessageBox.Yes)
        no_btn = box.button(QMessageBox.No)
        if yes_btn:
            yes_btn.setText("删除")
        if no_btn:
            no_btn.setText("取消")
        if box.exec() == QMessageBox.Yes:
            self._close_session(sid)
            # v4.205.0：删除结果是一次性确认（确认框本身已经打断过一次了）→ toast。
            toast(f"已删除「{title}」", kind="success")

    def _request_delete_session(self, sid, title):
        """删除指定对话（欢迎页最近列表用）：先确认。"""
        if self._busy:
            toast("正在处理，稍后再删除对话", kind="warn")
            return
        if not sid or sid not in self.store.sessions:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("删除对话")
        box.setText(f"确定删除「{title}」吗？\n删除后不可恢复。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        yes_btn = box.button(QMessageBox.Yes)
        no_btn = box.button(QMessageBox.No)
        if yes_btn:
            yes_btn.setText("删除")
        if no_btn:
            no_btn.setText("取消")
        if box.exec() == QMessageBox.Yes:
            self._close_session(sid)
            # v4.205.0：删除结果是一次性确认（确认框本身已经打断过一次了）→ toast。
            toast(f"已删除「{title}」", kind="success")

    def _rename_session(self):
        sid = self.store.active_sid
        s = self.store.sessions.get(sid)
        if not s:
            return
        dlg = RenameDialog(self)
        cur = s.title if s.title and s.title != "新会话" else ""
        dlg._edit.setText(cur)
        if dlg.exec():
            new_title = dlg.text_value()
            if new_title:
                s.title = new_title[:40]
                self.store.save()
                self._refresh_session_combo()
                self._refresh_recent_on_welcome()
                self.status_label.setText(f"已重命名为「{s.title}」")

    # ============ v4.75：对话内搜索 / 单条重生成 / 改写问题 ============
    def _on_anchor_clicked(self, url):
        """v4.75：处理气泡内的 regen:/edit: 链接；其余（http 等）交给系统浏览器。
        v4.108 H-06 修复：QWebEngineView 的链接信号传 str（QTextBrowser 时代是 QUrl），
        统一按 str 处理，恢复「重新生成/改写/👍/👎」四个气泡按钮。"""
        s = url if isinstance(url, str) else url.toString()
        if s.startswith("copy:"):
            # v4.288.3：气泡「复制」——取 store 里的消息原文（Markdown 源）进剪贴板，
            # 不走渲染后 HTML；content 非 str（历史脏数据）兜底 _extract_text。
            try:
                i = int(s[len("copy:"):])
                msgs = self.store.active().messages
                if 0 <= i < len(msgs):
                    raw = msgs[i].get("content")
                    if not isinstance(raw, str):
                        raw = self._extract_text(msgs[i])
                    QGuiApplication.clipboard().setText(raw or "")
                    toast("已复制到剪贴板", kind="success")
            except Exception:
                pass
            return
        if s.startswith("regen:"):
            try:
                self._regen_message(int(s[len("regen:"):]))
            except Exception:
                pass
            return
        if s.startswith("edit:"):
            try:
                self._edit_message(int(s[len("edit:"):]))
            except Exception:
                pass
            return
        if s.startswith("fb_up:"):
            try:
                self._on_feedback(int(s[len("fb_up:"):]), True)
            except Exception:
                pass
            return
        if s.startswith("fb_down:"):
            try:
                self._on_feedback(int(s[len("fb_down:"):]), False)
            except Exception:
                pass
            return
        if s.startswith("openfile:"):
            self._open_artifact(urllib.parse.unquote(s[len("openfile:"):]), reveal=False)
            return
        if s.startswith("reveal:"):
            self._open_artifact(urllib.parse.unquote(s[len("reveal:"):]), reveal=True)
            return
        if s.startswith("restore:"):  # v4.332.0：文件芯片「恢复上一版」
            self._restore_artifact(urllib.parse.unquote(s[len("restore:"):]))
            return
        QDesktopServices.openUrl(QUrl(s) if isinstance(s, str) else url)

    def _regen_message(self, idx):
        """v4.75：重新生成 idx 处的 assistant 回复。截断该条及之后所有消息，按原上文路由重跑。"""
        session = self.store.active()
        msgs = session.messages
        if not (0 <= idx < len(msgs)) or msgs[idx].get("role") != "assistant":
            return
        if self._busy:
            self.status_label.setText("上一条还在处理，稍等…")
            return
        prompt_idx = idx - 1
        while prompt_idx >= 0 and msgs[prompt_idx].get("role") != "user":
            prompt_idx -= 1
        if prompt_idx < 0:
            self.status_label.setText("找不到对应的上文，无法重生成")
            return
        del msgs[idx:]
        self.store.save()
        self._rendered_msg_count = 0
        self._render_messages(follow_nav=True)
        self._run_for_trigger(self._extract_text(msgs[prompt_idx]), "重新生成")

    def _edit_message(self, idx):
        """v4.75：改写 idx 处的用户问题。原文载入输入框并标记编辑目标，改完回车即重开该分支。"""
        session = self.store.active()
        msgs = session.messages
        if not (0 <= idx < len(msgs)) or msgs[idx].get("role") != "user":
            return
        if self._busy:
            self.status_label.setText("上一条还在处理，稍等…")
            return
        self._edit_target_idx = idx
        self.input_box.setPlainText(self._extract_text(msgs[idx]))
        self.input_box.setFocus()
        self._on_input_changed()
        self.status_label.setText("已载入该问题到输入框，修改后回车即重新生成此分支")

    # ============ v4.76：反馈闭环（👍/👎） ============
    def _feedback_path(self):
        return os.path.join(os.path.expanduser("~/Documents"), "小臭玩AI", "feedback.jsonl")

    def _record_feedback(self, idx, positive, reason=None):
        import json
        try:
            fp = self._feedback_path()
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            sid = getattr(self.store.active(), "id", "")
            entry = {
                "ts": datetime.now().isoformat(timespec="seconds"),
                "session_id": sid,
                "idx": idx,
                "rating": "up" if positive else "down",
                "reason": reason or "",
            }
            with open(fp, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            log.warning("记录反馈失败: %s", e)

    def _refresh_feedback_count(self):
        import json
        try:
            fp = self._feedback_path()
            if not os.path.exists(fp):
                return
            up = down = 0
            with open(fp, encoding="utf-8") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                        if d.get("rating") == "up":
                            up += 1
                        elif d.get("rating") == "down":
                            down += 1
                    except Exception:
                        pass
            self.status_label.setText(f"反馈统计：👍 {up} · 👎 {down}")
        except Exception:
            pass

    def _on_feedback(self, idx, positive):
        """v4.76：记录用户对某条助手回复的反馈，形成闭环。👎 可补充原因并记入长期偏好。"""
        session = self.store.active()
        msgs = session.messages
        if not (0 <= idx < len(msgs)):
            return
        snippet = self._extract_text(msgs[idx])[:40].replace("\n", " ")
        self._record_feedback(idx, positive)
        if positive:
            self.status_label.setText(f"👍 已记录你的喜欢（{snippet}…）")
        else:
            from PySide6.QtWidgets import QInputDialog
            reason, ok = QInputDialog.getText(
                self, "不太满意？",
                "可补充一句原因（选填），将记入长期偏好以改进后续回复：")
            if ok and reason.strip():
                self._record_feedback(idx, positive, reason.strip())
                try:
                    from memory_store import append_memory
                    append_memory(
                        f"[反馈偏好] 用户不喜欢：{reason.strip()}",
                        topic="用户反馈偏好", category="feedback")
                except Exception:
                    pass
                self.status_label.setText(f"👎 已记录，并记入偏好：{reason.strip()}")
            else:
                self.status_label.setText("👎 已记录，谢谢反馈")
        self._refresh_feedback_count()

    def _run_for_trigger(self, trigger, tag=""):
        """v4.75：复用 send() 的自动路由，用触发词触发一次生成（不新增 user 消息）。"""
        use_agent = self.agent_mode or self._message_needs_agent(trigger)
        if getattr(self, "permission_mode", "") == "discuss":
            use_agent = False
        advice_only = self._message_is_advice_only(trigger)
        if use_agent and advice_only:
            use_agent = False
        statement_only = self._message_is_statement_only(trigger)
        topic_only = self._message_is_topic_only(trigger)
        self._busy = True
        self.send_btn.setEnabled(False)
        self._busy_timeout.start(120000)
        tag_suf = f"·{tag}" if tag else ""
        if use_agent and not statement_only:
            self.status_label.setText(f"Agent 启动…{tag_suf}")
            self._agent_run()
        elif statement_only:
            self.status_label.setText(f"（日常闲聊）{tag_suf}")
            self._start_stream(trigger, None)
        elif advice_only:
            self.status_label.setText(f"（给建议中…）{tag_suf}")
            self._start_stream(trigger, None)
        elif topic_only:
            self.status_label.setText(f"选题生成中…（用 AI 常识列方向）{tag_suf}")
            self._start_stream(trigger, None)
        elif self.cfg.get("search_enabled", True) and self._needs_web_search(trigger):
            # v4.169.0（P0-1）：与主发送入口同一口径 —— 允许搜索 ≠ 默认搜索
            self.status_label.setText(f"搜索中…{tag_suf}")
            self._do_search(trigger)
        else:
            self._start_stream(trigger, None)

    def _search_in_chat(self):
        """v4.75：对话内搜索——高亮全部匹配并跳到首个。
        v4.104：高亮由页面内 JS 完成（jsHighlight 遍历文本节点包 <mark>），
        无需再重渲染整个对话。"""
        q = self.search_box.text().strip()
        self._search_query = q
        self.chat_view.highlight(q)  # JS 侧高亮/清除，不重建 DOM
        if not q:
            self._search_matches = []
            self._search_pos = -1
            self.status_label.setText("")
            return
        ql = q.lower()
        session = self.store.active()
        matches = [i for i, m in enumerate(session.messages)
                   if ql in self._extract_text(m).lower()]
        self._search_matches = matches
        if matches:
            self._jump_to_match(0)
        else:
            self._search_pos = -1
            self.status_label.setText(f"未找到「{q}」")

    def _jump_to_match(self, pos):
        if not self._search_matches:
            return
        n = len(self._search_matches)
        pos %= n
        self._search_pos = pos
        self.chat_view.scroll_to(self._search_matches[pos])
        self.status_label.setText(
            f"找到 {n} 处匹配（{pos + 1}/{n}）")

    def _search_nav(self, delta):
        if not self._search_matches:
            self._search_in_chat()
            return
        self._jump_to_match(self._search_pos + delta)

    def _save_enc_passphrase(self):
        """v4.75：设置/修改/关闭记忆加密口令，并迁移已有记忆。"""
        pw = self.enc_pw_edit.text()
        prev = self.cfg.get("memory_encryption_passphrase", "")
        self.cfg["memory_encryption_passphrase"] = pw
        self._save_cfg()
        try:
            from memory_store import encrypt_existing, decrypt_existing, set_encryption
            if pw:
                if prev:
                    decrypt_existing()  # 改口令：先用旧密钥解密
                encrypt_existing(pw)
                set_encryption(pw)
                self.status_label.setText(
                    "记忆加密已开启" + ("（口令已更新）" if prev else "，已有记忆已加密迁移"))
            else:
                if prev:
                    decrypt_existing()
                    set_encryption("")
                    self.status_label.setText("记忆加密已关闭，已解密为明文")
                else:
                    self.status_label.setText("记忆加密未启用（未填写口令）")
        except Exception as e:
            self.status_label.setText(f"加密操作失败：{e}")

    # ============ v4.76：自动备份 / 版本更新 处理器 ============
    def _async_job(self, fn, on_done, busy_msg=""):
        """审计修复 D1：子线程跑阻塞 fn，结果经信号回主线程 on_done(res)。
        线程引用挂在 _spawn_thread graveyard，跑完自动摘除，规避提前析构崩溃。"""
        if busy_msg:
            self.status_label.setText(busy_msg)
        w = GuiAsyncJob(fn)
        w.result.connect(on_done)
        self._spawn_thread(w)
        w.start()
        return w

    def _save_autobackup_settings(self):
        """保存自动备份计划：写入 config（本地即时），schtasks 调用转后台线程。"""
        import subprocess
        freq = self.ab_freq_combo.currentData()
        t = self.ab_time_edit.time().toString("HH:mm")
        self.cfg["autobackup_freq"] = freq
        self.cfg["autobackup_time"] = t
        self._save_cfg()
        exe = sys.executable
        task = "小臭玩AI自动备份"

        def _status(res):
            # D1：统一回投处理器——成功显示子线程返回文案，异常显示错误
            self.status_label.setText(
                res["data"] if res.get("ok") else f"自动备份操作失败：{res.get('error')}")

        if not freq:
            def _del(_task=task, _sub=subprocess):
                try:
                    _sub.run(["schtasks", "/Delete", "/TN", _task, "/F"],
                             capture_output=True, text=True, timeout=20,
                             creationflags=_NO_WINDOW)
                except Exception:
                    pass  # 任务本就不存在/无权限：状态文案照旧
                return "已关闭自动备份（系统计划任务已移除）"
            self._async_job(_del, _status, "正在移除计划任务…")
            return
        cmd = f'"{exe}" --autobackup'

        def _create(_task=task, _cmd=cmd, _freq=freq, _t=t, _sub=subprocess):
            try:
                r = _sub.run(
                    ["schtasks", "/Create", "/TN", _task, "/TR", _cmd,
                     "/SC", _freq.upper(), "/ST", _t, "/F", "/RL", "HIGHEST"],
                    capture_output=True, text=True, timeout=30,
                    creationflags=_NO_WINDOW)
                ok = r.returncode == 0
                msg = (r.stdout or r.stderr or "").strip()
            except Exception as e:
                ok, msg = False, str(e)
            if ok:
                return f"自动备份已设置：{_freq} {_t}（系统任务计划程序）"
            return f"自动备份设置失败：{msg}"
        self._async_job(_create, _status, "正在创建计划任务…")

    def _run_backup_now(self):
        """立即执行一次备份（整目录 copytree 可长达分钟级——审计修复 D1：转后台线程）。"""
        import subprocess

        def _do(_sub=subprocess):
            r = _sub.run([sys.executable, "--autobackup"],
                         capture_output=True, text=True, timeout=600,
                         creationflags=_NO_WINDOW)
            return (r.stdout or r.stderr or "备份完成").strip()

        def _done(res):
            msg = res["data"] if res.get("ok") else f"备份失败：{res.get('error')}"
            _bk_kind = "error" if (not res.get("ok") or "失败" in str(msg)) else "success"
            toast(str(msg)[:120], kind=_bk_kind, detail=str(msg))
            self.status_label.setText(str(msg)[:180])

        self._async_job(_do, _done, "正在后台备份（大目录可能需较长时间，界面可正常操作）…")

    def _check_update(self):
        """v4.76：检查更新——本地构建说明 或 访问 update_check_url 比对版本。
        审计修复 D1：网络请求转后台线程，失败/超时不再冻结 GUI 8 秒。"""
        import json
        from config import APP_VERSION, APP_BUILD_DATE, UPDATE_CHECK_URL
        url = self.cfg.get("update_check_url", "") or UPDATE_CHECK_URL
        if not url:
            toast(
                "当前 %s，本地构建无在线更新通道" % APP_VERSION,
                kind="info",
                detail="构建 %s。如需更新，请联系构建者重新打包。" % APP_BUILD_DATE)
            return

        def _fetch(_url=url):
            import urllib.request
            req = urllib.request.Request(_url, headers={"User-Agent": "小臭玩AI"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                return json.loads(resp.read().decode("utf-8"))

        def _done(res):
            if not res.get("ok"):
                QMessageBox.warning(
                    self, "检查更新",
                    f"检查失败：{res.get('error')}\n（网络受限时属正常，本地构建无需在线更新）")
                return
            data = res.get("data") or {}
            latest = data.get("version", "")
            if not latest or latest == APP_VERSION:
                # v4.205.0："已是最新"只是一句结论，不值得为它打断操作 → toast。
                toast("已是最新版本", kind="info", detail=APP_VERSION)
            else:
                dlg = QMessageBox(self)
                dlg.setWindowTitle("发现新版本")
                dlg.setText(f"发现新版本：{latest}\n当前：{APP_VERSION}\n\n"
                           f"{data.get('notes', '')}")
                dlg.setInformativeText("是否打开下载页？")
                dlg.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
                if dlg.exec() == QMessageBox.Yes and data.get("url"):
                    QDesktopServices.openUrl(QUrl(data["url"]))

        self._async_job(_fetch, _done, "正在检查更新…")

    def _run_perf(self, save_baseline=False):
        """v4.78：后台跑性能基线，避免阻塞 UI。"""
        if getattr(self, "_perf_worker", None) and self._perf_worker.isRunning():
            return
        w = PerfWorker(save_baseline=save_baseline)
        w.done.connect(self._on_perf_done)
        self._perf_worker = w
        w.start()

    def _on_perf_done(self, res):
        """v4.78：性能基线结果弹窗（标注 REGRESSION / IMPROVED）。"""
        from PySide6.QtWidgets import QMessageBox
        self._perf_worker = None
        if res.get("error"):
            QMessageBox.warning(self, "性能基线", "运行失败：%s" % res["error"])
            return
        m = res["metrics"]; cmp = res["comparison"]; verdict = res["verdict"]
        lines = []
        if res.get("saved_baseline"):
            lines.append("已保存为新基线")
        lines.append("判定：%s" % verdict)
        lines.append("")
        for k, v in m.items():
            if k in ("ts", "frozen"):
                continue
            lines.append("%s = %s" % (k, v))
        if cmp:
            lines.append("")
            lines.append("— 与基线比对 —")
            for k, c in cmp.items():
                if c.get("status") == "n/a":
                    lines.append("%s：%s（无基线值）" % (k, c.get("value")))
                else:
                    lines.append("%s：%s (%+g%%) %s" % (k, c["value"], c.get("delta_pct") or 0, c["status"]))
        else:
            lines.append("")
            lines.append("（无基线可比对，建议先『设为当前基线』）")
        lines.append("")
        lines.append("记录：%s" % res.get("run_path", ""))
        QMessageBox.information(self, "性能基线报告", "\n".join(lines))

    def _ensure_avatars(self):
        """v4.97：生成 26×26 圆形头像 PNG 到 APP_DIR/avatars/。AI=🤖蓝紫、User=👤灰。
        气泡 HTML 用 <img> 引用。文件已存在且版本标记匹配则跳过；版本升级时强制刷新。
        生成失败不抛异常（降级到无头像）。"""
        try:
            # v4.164.0：头像缓存属运行数据，落 WORKSPACE_DIR（不再落 dist）
            d = os.path.join(WORKSPACE_DIR, "avatars")
            os.makedirs(d, exist_ok=True)
            ver_file = os.path.join(d, ".version")
            # 版本升级时强制删除旧头像重新生成
            if os.path.isfile(ver_file):
                with open(ver_file, "r", encoding="utf-8") as f:
                    cached_ver = f.read().strip()
            else:
                cached_ver = ""
            if cached_ver != APP_VERSION:
                for old in ("avatar_ai.png", "avatar_user.png"):
                    p = os.path.join(d, old)
                    if os.path.isfile(p):
                        os.remove(p)
                with open(ver_file, "w", encoding="utf-8") as f:
                    f.write(APP_VERSION)
            ai_path = os.path.join(d, "avatar_ai.png")
            user_path = os.path.join(d, "avatar_user.png")
            if os.path.isfile(ai_path) and os.path.isfile(user_path):
                return
            for path, bg, label in (
                (ai_path, THEME["tpl_marker_ai"], "🤖"),   # Indigo 柔和蓝紫
                (user_path, THEME["tpl_marker_user"], "👤"),  # 现代灰
            ):
                if os.path.isfile(path):
                    continue
                pm = QPixmap(26, 26)
                pm.fill(Qt.transparent)
                p = QPainter(pm)
                p.setRenderHint(QPainter.Antialiasing)
                p.setBrush(QColor(bg))
                p.setPen(Qt.NoPen)
                # v4.97：正圆（半径=13，刚好 26×26）
                p.drawEllipse(0, 0, 26, 26)
                p.setPen(QColor(THEME["white"]))
                font = QFont("Segoe UI Emoji", 14)
                # fallback：如果 Segoe UI Emoji 不可用，用默认字体
                if not QFont("Segoe UI Emoji").exactMatch():
                    font = QFont()
                    font.setPixelSize(14)
                p.setFont(font)
                p.drawText(QRect(0, 0, 26, 26), Qt.AlignCenter, label)
                p.end()
                pm.save(path, "PNG")
        except Exception as e:
            log.warning("生成头像 PNG 失败：%s", e)

    def _avatar_img_html(self, who):
        """生成头像 <img> 标签 HTML。who='ai'|'user'。文件不存在返回空串（降级无头像）。"""
        name = "avatar_ai.png" if who == "ai" else "avatar_user.png"
        p = os.path.join(WORKSPACE_DIR, "avatars", name)
        if not os.path.isfile(p):
            return ""
        return ('<img src="file:///' + p.replace(os.sep, "/") + '" '
                'width="26" height="26" '
                'style="vertical-align:top;border-radius:13px;display:block;">')

    def _on_scroll_changed(self, _value):
        """v4.104：滚动跟随已迁移到页面内 JS（scroll 监听 + 粘性 stick），
        此方法保留为空实现以防旧引用；Python 侧不再维护滚动条哨兵。"""
        pass

    def _on_chat_page_reloaded(self):
        """v4.104：聊天页意外重载后 DOM 已清空 → 重置计数全量重渲染。"""
        panel = getattr(self, "_chat_fail_panel", None)
        if panel is not None:
            panel.hide()
        view = getattr(self, "chat_view", None)
        if view is not None:
            view.show()
        self._rendered_msg_count = 0
        self._render_messages()

    def _on_chat_load_gave_up(self):
        """聊天页反复加载失败：不要留一片空白，给出重试。"""
        self._ensure_chat_fail_panel()
        view = getattr(self, "chat_view", None)
        panel = getattr(self, "_chat_fail_panel", None)
        if view is not None:
            view.hide()
        if panel is not None:
            panel.show()

    def _ensure_chat_fail_panel(self):
        if getattr(self, "_chat_fail_panel", None) is not None:
            return
        title, hint, action = ui_focus.chat_load_failure_copy()
        panel = empty_state(
            title, hint=hint, action=action,
            on_action=self._retry_chat_load, icon="对话")
        panel.hide()
        lay = getattr(self, "chat_col_lay", None)
        view = getattr(self, "chat_view", None)
        if lay is not None and view is not None:
            idx = lay.indexOf(view)
            lay.insertWidget(idx + 1 if idx >= 0 else lay.count(), panel, 1)
        self._chat_fail_panel = panel

    def _retry_chat_load(self):
        panel = getattr(self, "_chat_fail_panel", None)
        view = getattr(self, "chat_view", None)
        if panel is not None:
            panel.hide()
        if view is None:
            return
        view.show()
        view.retry_from_user()

    def _request_scroll_bottom(self):
        """v4.104：滚底走 JS（jsForceBottom：置跟随 + 滚底一次到位），
        Chromium 布局同步完成，不再需要 Qt 异步 layout 的四次重试。"""
        if not self._follow_bottom:
            return
        self.chat_view.force_bottom()

    def _render_throttled(self, force_bottom=False):
        """v4.58：节流版渲染——50ms 内多次调用合并为一次，防工具调用/流式渲染风暴。"""
        self._pending_render_force = self._pending_render_force or force_bottom
        if not self._render_timer.isActive():
            self._render_timer.start(50)

    def _on_render_tick(self):
        """节流定时器触发的实际渲染。"""
        self._render_messages(self._pending_render_force)
        self._pending_render_force = False

    def _flush_render(self):
        """v4.60o：冲刷可能仍在排队的节流渲染，并保证末条消息不漏渲染、不重复。

        根因：_render_throttled 把实际渲染推迟到 50ms 后的 QTimer，而 _on_agent_done /
        _on_stream_finished 又同步调用 _render_messages。若最后一次节流还没触发、
        _rendered_msg_count 滞后，最终同步渲染会把末 1~2 条消息重复插入 —— 表现为
        同一个回答气泡出现两三次。
        处理：① 若有待触发定时器，停掉并立即 tick（渲染全部新消息、更新计数）；
        ② 兜底：若仍有未渲染消息（如 _on_stream_finished 刚追加的末条），补一次
        增量渲染。两步都按 _rendered_msg_count 增量提交，不重复、不遗漏。
        """
        if self._render_timer.isActive():
            self._render_timer.stop()
            self._on_render_tick()
        if self._rendered_msg_count < len(self.store.active().messages):
            self._render_messages()

    def _save_throttled(self):
        """v4.58：节流版 store.save——1 秒内多次触发合并为一次磁盘写入。"""
        if not self._save_timer.isActive():
            self._save_timer.start(1000)

    def _do_save(self):
        """批量保存定时器触发的实际写入。"""
        try:
            self.store.save()
        except Exception as e:
            # v4.125 P3：存盘失败必须留痕——静默吞掉等于对话丢失无提示。
            import logging as _lg
            _lg.getLogger("dsdesktop").error("会话存盘失败（对话可能未保存！）: %s", e)

    def _render_messages(self, force_bottom=False, follow_nav=False):
        session = self.store.active()
        # v4.303.0：后台自动化任务运行期间，任何后台渲染（过程气泡 / 工具卡 /
        # 流式 delta）都直接跳过 —— 否则每次都会拿 auto_{id} 几百条长证据
        # 全量重建 DOM，把 WebEngine 渲染进程拖到 AppHang。用户主动点进该
        # 会话时 follow_nav=True，仍照常渲染，随时可看进度。
        if (not follow_nav
                and getattr(self, "_auto_task_active", None) is not None
                and str(getattr(session, "sid", "") or "").startswith(
                    automation.SESSION_SID_PREFIX)):
            return
        # v4.297.0：切页决策抽到 ui_focus.page_after_render。后台渲染（过程气泡 /
        # 工具卡 / 流式 delta / 自动化收尾）一律不抢焦点；只有用户主动动作
        # 显式 follow_nav=True 才按老规矩切页（有内容→对话页 / 空会话→首页）。
        _target = ui_focus.page_after_render(
            bool(session.messages) or self._streaming,
            self.main_stack.currentIndex(), follow_nav)
        if _target is not None:
            self.main_stack.setCurrentIndex(_target)

        # v4.156.1 修复：ChatWebView 已延迟到 show() 之后创建（见 _build_chat_view），
        # 构造期（_init_ui 行 ~2029 首屏渲染）访问 self.chat_view 会 AttributeError 崩溃。
        # 这里 chat_view 尚未创建时直接返回——首屏历史渲染由 _build_chat_view 之后的
        # ready 信号（_on_chat_page_reloaded，v4.120.2 权威全量重渲染）兜底，幂等无副作用。
        if getattr(self, "chat_view", None) is None:
            return

        # v4.104：WebEngine 增量渲染——新消息 insertAdjacentHTML 追加（零重排），
        # 流式只替换 #stream-bubble 的 innerHTML；全量重建仅在会话切换/重生成时发生。
        msgs = session.messages
        rendered = getattr(self, "_rendered_msg_count", 0)
        if rendered == 0 or not msgs or rendered > len(msgs):
            # 首次渲染 / 会话切换 / 重生成 → 全量重建
            # v4.120：全量重建只渲染最近 MAX_RENDERED_MSGS 条——长会话（1000+ 条）
            # 一次性塞进 DOM 会把渲染进程撑到 OOM 崩溃（白屏真凶）。增量追加不受限，
            # idx 保持原消息序号（对话内搜索跳转定位不错位）。
            _limit = automation.render_limit_for_sid(
                getattr(session, "sid", ""), MAX_RENDERED_MSGS)
            if len(msgs) > _limit:
                _skipped = len(msgs) - _limit
                parts = [
                    f'<div class="trim-note" data-hidden="{_skipped}" '
                    f'style="text-align:center;color:{THEME["faint"]};'
                    f'font-size:12px;margin:12px 0;">'
                    f'—— 更早的 {_skipped} 条消息已折叠（仅渲染最近 '
                    f'{_limit} 条，保护渲染进程）——</div>'
                ]
                parts += self._build_parts(msgs[-_limit:],
                                           start_idx=_skipped)
            else:
                parts = self._build_parts(msgs)
            # v4.104 fix：全量重建也要带上流式内容，否则流式首帧（count=0 时）
            # 不显示，等第一帧文本来了才冒出来，观感突兀。
            if self._streaming and self._streaming_text:
                # v4.108 M-25：流式部件带 #stream-bubble id（与 jsStream 创建结构一致），
                # commit 后 end_stream 能移除——否则无 id 残留与增量 append 正文形成
                # 同段双气泡（pageReloaded 自愈路径曾触发）。
                parts.append(
                    '<div class="msg-row ai" id="stream-bubble">'
                    + self._fmt_bubble("assistant", self._streaming_text)
                    + '</div>')
            self.chat_view.render_all("".join(parts))
            self._rendered_msg_count = len(msgs)
            # v4.108 M-25：jsRenderAll 清空了 DOM，live 工具卡（不进 messages）随之消失。
            # Agent 仍运行（页面自愈/切换回会话的全量重建）时按台账恢复 running/done 卡，
            # 否则 replace_live 找不到目标、工具过程在界面上直接蒸发。
            if (getattr(self, "_agent_active", False)
                    and getattr(self, "_live_tools", None)
                    and self._show_tool_details()):
                for _rec in sorted(self._live_tools.values(),
                                   key=lambda r: r.get("ui_seq", 0)):
                    if _rec.get("status") == "done":
                        self.chat_view.append(self._tool_card_html(
                            _rec["ui_seq"], _rec.get("display_name", ""),
                            done=True, result_preview=_rec.get("result", "")))
                    else:
                        self.chat_view.append(self._tool_card_html(
                            _rec["ui_seq"], _rec.get("display_name", ""),
                            _rec.get("args_preview", "")))
        else:
            # 增量追加：只渲染渲染计数之后的新消息
            new_msgs = msgs[rendered:]
            if new_msgs:
                agent_live = getattr(self, "_agent_active", False)
                for i, m in enumerate(new_msgs, start=rendered):
                    # Agent 运行期间 tool_log 不从消息管线渲染——实时 running/done 卡
                    # 由 _on_tool_started/_on_tool_finished 直接注入（带动画），
                    # 避免同一工具调用出现 2~3 张重复卡（旧 UI 的视觉噪音来源之一）。
                    if agent_live and m.get("role") == "tool_log":
                        continue
                    bubble = self._fmt_single_message(m, i)
                    if bubble:
                        self.chat_view.append(bubble)
                self._rendered_msg_count = len(msgs)
            # 流式文本：只更新流式气泡
            if self._streaming:
                self._replace_last_streaming()
            else:
                # v4.104 fix：增量路径必须清残留流式气泡——否则「流式结束走早退分支
                # / agent 收尾 flush」等 count 未重置场景下，最终回答气泡 + #stream-bubble
                # 残留 = 同一段话重复 2 个气泡。
                self.chat_view.end_stream()

        if force_bottom:
            self._follow_bottom = True
        if self._follow_bottom:
            self._request_scroll_bottom()

    def _render_director_redirect(self, text):
        """v4.107：主对话框里的导演指令不进主控 Agent、不写主会话（零交集），
        只在聊天区渲染一条引导气泡，提示去导演台底部「导演对话」条下指令。
        该气泡不入库——下次渲染主会话会从 session 重建，引导自然消失（一次性提示）。"""
        bubble = self._fmt_bubble(
            "assistant",
            "🎬 这条像给导演台的指令（「%s」）。导演台已独立出来，请在"
            "**导演台底部「导演对话」条**里直接下指令；主对话框不处理导演相关操作。"
            % text)
        if self.main_stack.currentIndex() != 1:
            self.main_stack.setCurrentIndex(1)
        self.chat_view.append(bubble)
        self._request_scroll_bottom()

    def _replace_last_streaming(self):
        """v4.104：流式更新——只替换 #stream-bubble 的 innerHTML（页面内局部重排），
        其余消息 DOM 不动。旧 QTextBrowser 时代需 setHtml 全量重建 + 滚动比例恢复，
        是「越聊越卡 + 滚动条跳动」的根因，现已根治。"""
        if not self._streaming_text:
            return
        bubble = self._fmt_bubble("assistant", self._streaming_text)
        self.chat_view.update_stream(bubble)

    # ============ 交付物面板 (260px) ============
    def _build_deliverables(self):
        from theme_qss import scroll_transparent
        from theme_qss import label_title
        self.deliverables = QWidget()
        self.deliverables.setFixedWidth(260)
        self.deliverables.setStyleSheet(
            f"QWidget#dvWidget{{background-color:{THEME['sidebar']};border:none;}}")
        self.deliverables.setObjectName("dvWidget")

        dv = QVBoxLayout(self.deliverables)
        dv.setContentsMargins(20, 20, 20, 12)
        dv.setSpacing(12)

        # 标题行
        head = QHBoxLayout()
        title = QLabel("交付物")
        title.setStyleSheet(
            f"{label_title()}background:transparent;")
        head.addWidget(title)
        head.addStretch(1)
        self.dv_count_label = QLabel("0")
        ut = THEME["user_text"]
        ac = THEME["accent"]
        self.dv_count_label.setStyleSheet(
            f"font-size:12px;color:{ut};background:{ac};"
            f"border-radius:10px;padding:4px 8px;font-weight:500;")
        head.addWidget(self.dv_count_label)
        dv.addLayout(head)

        # 分隔
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet(f"QFrame{{color:{THEME['separator']};max-height:1px;}}")
        dv.addWidget(sep)

        # 列表
        self.dv_scroll = QScrollArea()
        self.dv_scroll.setWidgetResizable(True)
        self.dv_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.dv_scroll.setStyleSheet(scroll_transparent())
        self.dv_list = QWidget()
        self.dv_list.setStyleSheet("background:transparent;")
        self.dv_list_layout = QVBoxLayout(self.dv_list)
        self.dv_list_layout.setContentsMargins(0, 0, 0, 0)
        self.dv_list_layout.setSpacing(8)
        self.dv_list_layout.addStretch(1)
        self.dv_scroll.setWidget(self.dv_list)
        dv.addWidget(self.dv_scroll, 1)

        self.dv_empty_hint = QLabel("工具生成的文件会出现在这里\n（生图 / 写文件 / 跑代码产出等）")
        self.dv_empty_hint.setStyleSheet(
            f"color:{THEME['faint']};font-size:{THEME['font_micro']};line-height:1.5;padding:8px 4px 20px 4px;"
            f"background:transparent;")
        self.dv_empty_hint.setWordWrap(True)
        dv.addWidget(self.dv_empty_hint)
        dv.addSpacing(8)

        # 底部按钮（参考设计稿 .right-actions）
        # v4.86 修复：打开「真正的产物文件夹」= config.PRODUCTS_DIR
        # （~/Documents/小臭玩AI/产物，图片/截图/视频/workspace 统一落点），
        # 而非小臭程序目录 APP_DIR。
        open_dir_btn = QPushButton("打开产物文件夹")
        open_dir_btn.setFixedHeight(38)
        open_dir_btn.setStyleSheet(
            f"QPushButton{{"
            f"background:transparent;"
            f"border:1.5px solid {THEME['border']};"
            f"border-radius:10px;"
            f"color:{THEME['dim']};font-size:13px;font-weight:500;"
            f"padding:0 12px;text-align:left;"
            f"}}"
            f"QPushButton:hover{{background:{THEME['panel2']};color:{THEME['text']};"
            f"border-color:{THEME['border_highlight']};}}"
        )
        open_dir_btn.clicked.connect(self._on_open_products_dir)
        dv.addWidget(open_dir_btn)

        # v4.162.x：产物分叉入口——军团报告(LEGION_DIR)与图表(charts/)不在统一产物目录，
        # 此前从 UI 找不到；补一个下拉，从交付物面板直接打开这两类产物。
        other_dir_btn = QPushButton("打开军团 / 图表目录 ▾")
        other_dir_btn.setFixedHeight(38)
        other_dir_btn.setStyleSheet(
            f"QPushButton{{"
            f"background:transparent;"
            f"border:1.5px solid {THEME['border']};"
            f"border-radius:10px;"
            f"color:{THEME['dim']};font-size:13px;font-weight:500;"
            f"padding:0 12px;text-align:left;"
            f"}}"
            f"QPushButton:hover{{background:{THEME['panel2']};color:{THEME['text']};"
            f"border-color:{THEME['border_highlight']};}}"
        )
        other_dir_btn.clicked.connect(self._on_open_other_products_menu)
        dv.addWidget(other_dir_btn)

        # v4.129：把根目录散落的旧产物按「日期/项目」归档（只读预览 → 勾选确认 → 才动）
        archive_btn = QPushButton("归档旧产物")
        archive_btn.setFixedHeight(38)
        archive_btn.setStyleSheet(
            f"QPushButton{{"
            f"background:transparent;"
            f"border:1.5px solid {THEME['border']};"
            f"border-radius:10px;"
            f"color:{THEME['dim']};font-size:13px;font-weight:500;"
            f"padding:0 12px;text-align:left;"
            f"}}"
            f"QPushButton:hover{{background:{THEME['panel2']};color:{THEME['text']};"
            f"border-color:{THEME['border_highlight']};}}"
        )
        archive_btn.setToolTip("把产物根目录里散落的旧文件/目录，按修改日期归到 产物/YYYY-MM-DD/<项目>/ 下")
        archive_btn.clicked.connect(self._on_archive_products)
        dv.addWidget(archive_btn)

        clear_btn = QPushButton("清空")
        clear_btn.setFixedHeight(38)
        # v4.116：描边式降视觉权重——浅红细描边 + 红字，hover 才升满红
        clear_btn.setStyleSheet(
            f"QPushButton{{"
            f"background:transparent;"
            f"border:1px solid rgba(239,68,68,0.35);"
            f"border-radius:10px;"
            f"color:{THEME['danger']};font-size:13px;font-weight:500;"
            f"padding:0 12px;text-align:left;"
            f"}}"
            f"QPushButton:hover{{background:rgba(239,68,68,0.06);"
            f"border-color:{THEME['danger']};}}"
        )
        clear_btn.clicked.connect(self._on_deliverables_clear)
        dv.addWidget(clear_btn)

        # 收起按钮
        collapse_btn = QPushButton("收起面板")
        collapse_btn.setFixedHeight(28)
        collapse_btn.setStyleSheet(
            f"QPushButton{{color:{THEME['faint']};font-size:{THEME['font_micro']};"
            f"border:none;border-radius:6px;background:transparent;}}"
            f"QPushButton:hover{{background:{THEME['sidebar_hover']};color:{THEME['text']};}}")
        collapse_btn.clicked.connect(self._toggle_deliverables)
        dv.addWidget(collapse_btn)

    def _toggle_sidebar(self):
        if not hasattr(self, "sb_expand_btn"):
            return
        visible = self.sidebar.isVisible()
        self.sidebar.setVisible(not visible)
        self.sb_expand_btn.setVisible(visible)

    def _toggle_deliverables(self):
        visible = self.deliverables.isVisible()
        self.deliverables.setVisible(not visible)
        self.dv_expand_btn.setVisible(visible)

    def _refresh_deliverables(self):
        """v4.129：按「日期 → 项目」两级分组渲染，各级可点击折叠。

        老会话的 deliverables 没有 date/project 字段 → 统一归到「更早 / 未分类」，
        不会出现空白组或报错。
        """
        while self.dv_list_layout.count() > 1:
            item = self.dv_list_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        items = self.store.active().deliverables
        self.dv_count_label.setText(str(len(items)))
        self.dv_empty_hint.setVisible(len(items) == 0)
        if not hasattr(self, "_dv_collapsed"):
            self._dv_collapsed = set()
        if not items:
            return

        # ---- 分组：日期倒序（新的在上）；项目按本组内首次出现顺序 ----
        by_date = {}
        for d in items:
            ds = str(d.get("date") or "")
            pj = str(d.get("project") or "")
            if not ds or not pj:
                # 老数据/其他面板直写的条目没有分组字段 → 从路径反推（找不到的留空，
                # 落成「更早 / 未分类」，绝不把老产物误标成今天）
                _id, _ip = self._dv_meta_from_rel(d.get("rel", ""),
                                                   d.get("kind", ""), strict=True)
                d["date"] = ds or _id
                d["project"] = pj or _ip
                ds, pj = d["date"], d["project"]
            by_date.setdefault(ds, []).append(d)
        groups = []
        for ds in sorted(by_date.keys(), reverse=True):
            proj_order, by_proj = [], {}
            for d in by_date[ds]:
                p = str(d.get("project") or "") or "未分类"
                if p not in proj_order:
                    proj_order.append(p)
                by_proj.setdefault(p, []).append(d)
            groups.append((ds, [(p, by_proj[p]) for p in proj_order]))

        def _ins(w):
            self.dv_list_layout.insertWidget(self.dv_list_layout.count() - 1, w)

        for ds, projs in groups:
            dkey = "d::" + ds
            n_total = sum(len(v) for _, v in projs)
            _ins(self._dv_group_header(self._dv_date_label(ds), n_total, dkey, big=True))
            if dkey in self._dv_collapsed:
                continue
            for pj, ditems in projs:
                # 项目小标题：本日期下有多个项目、或项目名已知（非「未分类」）时才显示
                pkey = dkey + "::p::" + pj
                if len(projs) > 1 or (pj and pj != "未分类"):
                    _ins(self._dv_group_header(pj, len(ditems), pkey, big=False))
                    if pkey in self._dv_collapsed:
                        continue
                for d in ditems:
                    _ins(self._dv_make_card(d))

    def _dv_group_header(self, label, count, key, big=True):
        """分组标题行（可点击折叠）。big=日期级，否则项目级。"""
        collapsed = key in getattr(self, "_dv_collapsed", set())
        btn = QPushButton()
        btn.setCursor(Qt.PointingHandCursor)
        arrow = "▸" if collapsed else "▾"
        btn.setText(f"{arrow}  {label}   · {count}")
        if big:
            btn.setStyleSheet(
                f"QPushButton{{text-align:left;border:none;background:transparent;"
                f"color:{THEME['text']};font-size:12px;font-weight:700;"
                f"padding:8px 4px 4px 4px;}}"
                f"QPushButton:hover{{color:{THEME['accent']};}}")
        else:
            btn.setStyleSheet(
                f"QPushButton{{text-align:left;border:none;background:transparent;"
                f"color:{THEME['dim']};font-size:{THEME['font_micro']};font-weight:600;"
                f"padding:4px 4px 4px 12px;}}"
                f"QPushButton:hover{{color:{THEME['text']};}}")
        btn.clicked.connect(lambda _=False, k=key: self._dv_toggle_group(k))
        return btn

    def _dv_toggle_group(self, key):
        if not hasattr(self, "_dv_collapsed"):
            self._dv_collapsed = set()
        if key in self._dv_collapsed:
            self._dv_collapsed.discard(key)
        else:
            self._dv_collapsed.add(key)
        self._refresh_deliverables()

    def _dv_make_card(self, d):
        """单个交付物卡片（原 _refresh_deliverables 内联逻辑抽出来复用）。"""
        from theme_qss import label_body, label_micro
        rel = d.get("rel", "")
        kind = d.get("kind", "file")
        name = d.get("name", os.path.basename(rel))
        desc = d.get("desc", rel)

        tag_bg, tag_fg = DELIVERY_TAG_STYLES.get(kind, DELIVERY_TAG_FALLBACK)
        border_color = tag_fg

        card_item = QWidget()
        card_item.setCursor(Qt.PointingHandCursor)
        card_item.setStyleSheet(
            f"QWidget#dvCard{{"
            f"background:{THEME['surface_raised']};"
            f"border-radius:10px;"
            f"border-left:3px solid {border_color};"
            f"}}"
            f"QWidget#dvCard:hover{{"
            f"background:{THEME['blue_hover']};"
            f"}}"
            f"QToolTip{{"
            f"background:{THEME['card']};color:{THEME['text']};"
            f"border:1px solid {THEME['border']};border-radius:8px;"
            f"padding:8px 12px;font-size:12px;"
            f"}}")
        card_item.setObjectName("dvCard")

        ci_lay = QVBoxLayout(card_item)
        ci_lay.setContentsMargins(12, 12, 12, 12)
        ci_lay.setSpacing(4)

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(f"background:{border_color};border-radius:4px;")
        name_row.addWidget(dot)
        name_lbl = QLabel(name if len(name) <= 24 else name[:23] + "…")
        name_lbl.setStyleSheet(
            label_body(weight="semibold") + "background:transparent;")
        name_row.addWidget(name_lbl, 1)
        ci_lay.addLayout(name_row)

        if desc:
            desc_text = desc if len(desc) <= 40 else desc[:39] + "…"
            desc_lbl = QLabel(desc_text)
            desc_lbl.setWordWrap(True)
            desc_lbl.setStyleSheet(
                f"font-size:12px;color:{THEME['dim']};line-height:1.4;background:transparent;")
            ci_lay.addWidget(desc_lbl)

        tag_text = kind.upper() if len(kind) <= 8 else kind[:7].upper()
        tag_wrap = QWidget()
        tag_wrap_lay = QHBoxLayout(tag_wrap)
        tag_wrap_lay.setContentsMargins(0, 0, 0, 0)
        tag_wrap_lay.setSpacing(4)
        tag_wrap_lay.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        tag_icon_name = DELIVERY_ICONS.get(kind, DELIVERY_ICON_FALLBACK)
        tag_icon_lbl = QLabel()
        tag_icon_lbl.setFixedSize(11, 11)
        tag_icon_lbl.setPixmap(_nav_icon_pixmap(tag_icon_name, tag_fg, 11))
        tag_icon_lbl.setStyleSheet("background:transparent;")
        tag_wrap_lay.addWidget(tag_icon_lbl)
        tag_lbl = QLabel(tag_text)
        tag_lbl.setStyleSheet(
            f"font-size:{THEME['font_micro']};font-weight:600;color:{tag_fg};background:{tag_bg};"
            f"border-radius:8px;padding:4px 8px;")
        tag_lbl.setFixedHeight(18)
        tag_wrap_lay.addWidget(tag_lbl)
        # v4.129：时间小字（同组都是同一天，只显示 HH:MM 就够定位）
        t = str(d.get("time") or "")
        if t:
            t_lbl = QLabel(t[:5])
            t_lbl.setStyleSheet(
                f"{label_micro()}background:transparent;")
            tag_wrap_lay.addWidget(t_lbl)
        tag_wrap_lay.addStretch()
        ci_lay.addWidget(tag_wrap)

        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        open_btn = QPushButton("打开")
        open_btn.setFixedHeight(32)
        open_btn.setCursor(Qt.PointingHandCursor)
        folder_btn = QPushButton("在文件夹显示")
        folder_btn.setFixedHeight(32)
        folder_btn.setCursor(Qt.PointingHandCursor)
        _chip_qss = (
            f"QPushButton{{background:{THEME['card']};border:1px solid {THEME['border']};"
            f"border-radius:8px;color:{THEME['accent']};font-size:12px;padding:0 8px;}}"
            f"QPushButton:hover{{border-color:{THEME['accent']};}}")
        open_btn.setStyleSheet(_chip_qss)
        folder_btn.setStyleSheet(_chip_qss)
        open_btn.clicked.connect(lambda _, r=rel: self._open_artifact(r, reveal=False))
        folder_btn.clicked.connect(lambda _, r=rel: self._open_artifact(r, reveal=True))
        chip_row.addWidget(open_btn)
        chip_row.addWidget(folder_btn)
        chip_row.addStretch(1)
        ci_lay.addLayout(chip_row)

        card_item.setToolTip(f"{rel}\n{name}")
        card_item.mousePressEvent = lambda e, r=rel: self._on_deliverable_open(r)
        return card_item

    # ---- v4.129：交付物分组（日期 + 项目）----
    _DV_DATE_IN_REL = re.compile(r"(\d{4}-\d{2}-\d{2})[\\/]+([^\\/]+)")

    def _dv_meta_from_rel(self, rel, kind="", strict=False):
        """从产物路径反推 (日期, 项目)。

        分层目录形如 产物/2026-09-09/<项目>/<类型>/文件。
        - strict=False（新产物入列）：命中不到时回退「今天 + 当前项目上下文」。
        - strict=True（渲染老数据兜底）：命中不到返回 ("", "")，由调用方落成
          「更早 / 未分类」——不能把 2026-08 的老产物标成今天。
        """
        today_s = datetime.now().strftime("%Y-%m-%d")
        proj = ""
        try:
            import product_layout
            proj = product_layout.current_project()
        except Exception:
            proj = ""
        m = self._DV_DATE_IN_REL.search(str(rel or "").replace("\\", "/"))
        if not m:
            return ("", "") if strict else (today_s, (proj or "未分类"))
        date_s, first = m.group(1), m.group(2)
        # 第二段是类型目录（图片/视频/…）时说明没有项目层 → 用上下文项目
        try:
            import product_layout as _pl
            if first in set(_pl.KNOWN_KIND_DIRS):
                return date_s, (("" if strict else proj) or "")
        except Exception:
            pass
        return date_s, first

    def _dv_date_label(self, date_s):
        """YYYY-MM-DD → 今天 / 昨天 / 日期原文 / 更早"""
        if not date_s:
            return "更早"
        today_s = datetime.now().strftime("%Y-%m-%d")
        if date_s == today_s:
            return "今天"
        try:
            y = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        except Exception:
            y = ""
        if y and date_s == y:
            return "昨天"
        return date_s

    def _on_deliverable_added(self, rel, kind, name, worker=None):
        if not _worker_event_is_current(self, worker):
            return
        sess = self._agent_write_session(worker)
        if any(d.get("rel") == rel for d in sess.deliverables):
            return
        _d, _p = self._dv_meta_from_rel(rel, kind)
        sess.deliverables.append({
            "rel": rel, "kind": kind, "name": name,
            "time": datetime.now().strftime("%H:%M:%S"),
            # v4.129：分组字段（老数据没有这两个键 → 落到「更早 / 未分类」）
            "date": _d, "project": _p,
        })
        self.store.save()
        self._refresh_deliverables()
        self._append_live_artifact_chip(rel)

    def _on_deliverable_open(self, rel):
        abs_path = os.path.abspath(os.path.join(APP_DIR, rel))
        if os.path.exists(abs_path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(abs_path))
        else:
            self.status_label.setText(f"文件不存在：{abs_path}")

    def _on_deliverables_clear(self):
        if self._busy:
            self.status_label.setText("正在处理，稍后再清空")
            return
        sess = self.store.active()
        if not sess.deliverables:
            return
        sess.deliverables = []
        self.store.save()
        self._refresh_deliverables()

    def _on_open_products_dir(self):
        """v4.86 修复：打开真正的产物文件夹 PRODUCTS_DIR
        （~/Documents/小臭玩AI/产物），而非 APP_DIR。
        生成类工具（生图/截图/视频/跑代码）统一落此目录。"""
        pdir = getattr(config, "PRODUCTS_DIR", None) or os.path.join(
            os.path.expanduser("~"), "Documents", "小臭玩AI", "产物")
        try:
            os.makedirs(pdir, exist_ok=True)
        except Exception:
            pass
        if os.path.exists(pdir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(pdir))
        else:
            self.status_label.setText(f"产物目录不可用：{pdir}")

    def _on_open_other_products_menu(self):
        """v4.162.x：产物分叉入口——弹出菜单打开军团产物目录 / 图表目录。
        这两类不在统一产物目录（军团报告在 LEGION_DIR，图表在 charts/），
        此前从 UI 找不到；补入口便于直接打开。底层目录不动（不迁移）。"""
        from PySide6.QtWidgets import QMenu
        from PySide6.QtCore import QPoint
        menu = QMenu(self)
        items = []  # (显示名, 绝对路径)

        # 军团产物目录（LEGION_DIR，受 XC_LEGION_DIR 改道；含 legion_reports 等）
        try:
            import legion
            _ld = getattr(legion, "LEGION_DIR", None)
        except Exception:
            _ld = None
        if _ld:
            items.append(("军团产物目录", _ld))

        # 图表目录（chart_generator._charts_dir 同款路径）
        _cd = os.path.join(os.path.expanduser("~"), "Documents", "小臭玩AI", "charts")
        items.append(("图表目录", _cd))

        if not items:
            return
        for name, path in items:
            a = menu.addAction(name)
            a.setData(path)
        btn = self.sender()
        pos = btn.mapToGlobal(QPoint(0, btn.height())) if btn else \
            self.mapToGlobal(self.rect().bottomLeft())
        picked = menu.exec(pos)
        if picked:
            path = picked.data()
            try:
                os.makedirs(path, exist_ok=True)
            except Exception:
                pass
            if os.path.exists(path):
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            else:
                self.status_label.setText(f"目录不可用：{path}")

    # ==================== v4.129：旧产物归档 ====================
    # 安全边界（个人文件铁律）：只读扫描 → 弹窗逐项列「源 → 目标」并勾选确认
    # → 执行前写完整映射清单（可回溯/还原）→ 同盘 os.replace 原子改名，失败即停。

    def _scan_archive_plan(self, pdir):
        """只读扫描产物根目录，返回归档计划列表（不移动任何文件）。

        每项：{"src": 绝对路径, "name": 显示名, "date": YYYY-MM-DD,
               "kind": 目标类型目录（整目录搬时为空）, "is_dir": bool}
        """
        plan = []
        try:
            import product_layout
        except Exception:
            return plan
        try:
            entries = sorted(os.listdir(pdir))
        except Exception:
            return plan
        for n in entries:
            if n.startswith("_归档记录") or n.startswith("."):
                continue
            src = os.path.join(pdir, n)
            # 已经是日期目录 → 说明分过层了，跳过
            if os.path.isdir(src) and re.match(r"^\d{4}-\d{2}-\d{2}$", n):
                continue
            try:
                mt = os.path.getmtime(src)
            except Exception:
                continue
            date_s = datetime.fromtimestamp(mt).strftime("%Y-%m-%d")
            if os.path.isdir(src):
                # 顶层类型目录（图片/视频/…）→ 内容并入 <date>/<项目>/<类型>；
                # 其余目录（canvas-design / _frames_tmp 等）整体搬过去。
                _kd = product_layout.kind_dir_cn(n)
                is_kind = bool(_kd)
                plan.append({"src": src, "name": n, "date": date_s,
                             "kind": _kd, "is_dir": True, "kind_dir": is_kind})
            else:
                ext = os.path.splitext(n)[1].lstrip(".").lower()
                plan.append({"src": src, "name": n, "date": date_s,
                             "kind": product_layout.kind_dir(ext), "is_dir": False,
                             "kind_dir": False})
        return plan

    def _archive_target(self, pdir, plan_item, project):
        """算出归档目标路径（只算不建）。"""
        try:
            import product_layout
            _slug = product_layout.slugify(project) or "历史归档"
        except Exception:
            _slug = re.sub(r'[\\/:*?"<>|]', "", str(project or "")).strip() or "历史归档"
        base = os.path.join(pdir, plan_item["date"], _slug)
        if plan_item.get("kind_dir"):
            # 顶层类型目录（图片/视频/…）→ 内容并入 <date>/<项目>/<类型>
            return os.path.join(base, plan_item["kind"])
        if plan_item["is_dir"]:
            return os.path.join(base, plan_item["name"])
        return os.path.join(base, plan_item["kind"], plan_item["name"])

    def _on_archive_products(self):
        from theme_qss import label_second
        if self._busy:
            self.status_label.setText("正在处理，稍后再归档")
            return
        pdir = getattr(config, "PRODUCTS_DIR", "")
        if not pdir or not os.path.isdir(pdir):
            self.status_label.setText("产物目录不存在，无法归档")
            return
        plan = self._scan_archive_plan(pdir)
        if not plan:
            # v4.210.0（BUG 审核 P2-1）：句式对齐 §13.2 口径一；括号改句号分段（口径二）。
            # 这处是"点了归档 → 发现没东西可归档"的回执，属于 §13 的管辖范围。
            self.status_label.setText(
                "产物根目录还没有需要归档的内容。文件已按日期分层放好，不用再归档。")
            return

        from PySide6.QtWidgets import QListWidgetItem
        dlg = QDialog(self)
        dlg.setWindowTitle("归档旧产物")
        clamp_dialog_to_screen(dlg, want_w=720, want_h=520)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(12)
        tip = QLabel(
            f"扫描到 {len(plan)} 项待归档。默认归到「历史归档」项目下，可改项目名；\n"
            f"取消勾选 = 保持原样不动。点「开始归档」后才会真正移动文件，"
            f"移动记录会写入 产物/_归档记录/ 便于回溯。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"{label_second()}background:transparent;")
        lay.addWidget(tip)

        row = QHBoxLayout()
        row.addWidget(QLabel("项目名："))
        proj_edit = QLineEdit("历史归档")
        proj_edit.setFixedHeight(30)
        row.addWidget(proj_edit, 1)
        lay.addLayout(row)

        btns_row = QHBoxLayout()
        sel_all = QPushButton("全选")
        sel_none = QPushButton("全不选")
        for b in (sel_all, sel_none):
            b.setFixedHeight(28)
            b.setStyleSheet(
                f"QPushButton{{border:1px solid {THEME['border']};border-radius:6px;"
                f"color:{THEME['dim']};font-size:12px;padding:0 12px;background:transparent;}}"
                f"QPushButton:hover{{color:{THEME['text']};}}")
        btns_row.addWidget(sel_all)
        btns_row.addWidget(sel_none)
        btns_row.addStretch(1)
        lay.addLayout(btns_row)

        lst = QListWidget()
        lst.setStyleSheet(
            f"QListWidget{{background:{THEME['panel2']};border:1px solid {THEME['border']};"
            f"border-radius:8px;color:{THEME['text']};font-size:12px;}}")
        lay.addWidget(lst, 1)

        def _refresh_list():
            proj = proj_edit.text().strip() or "历史归档"
            lst.clear()
            for it in plan:
                tgt = self._archive_target(pdir, it, proj)
                try:
                    rel = os.path.relpath(tgt, pdir).replace("\\", "/")
                except Exception:
                    rel = tgt
                item = QListWidgetItem(f"{it['name']}    →    {rel}")
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked)
                lst.addItem(item)
        _refresh_list()
        proj_edit.textChanged.connect(_refresh_list)
        sel_all.clicked.connect(lambda: _set_all(True))
        sel_none.clicked.connect(lambda: _set_all(False))

        def _set_all(on):
            st = Qt.Checked if on else Qt.Unchecked
            for i in range(lst.count()):
                lst.item(i).setCheckState(st)

        act_row = QHBoxLayout()
        act_row.addStretch(1)
        cancel_btn = QPushButton("取消")
        ok_btn = QPushButton("开始归档")
        ok_btn.setFixedHeight(34)
        cancel_btn.setFixedHeight(34)
        ok_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['accent']};color:{THEME['user_text']};"
            f"border:none;border-radius:8px;font-size:13px;font-weight:600;padding:0 16px;}}")
        cancel_btn.setStyleSheet(
            f"QPushButton{{background:transparent;color:{THEME['dim']};"
            f"border:1px solid {THEME['border']};border-radius:8px;font-size:13px;padding:0 16px;}}")
        act_row.addWidget(cancel_btn)
        act_row.addWidget(ok_btn)
        lay.addLayout(act_row)
        cancel_btn.clicked.connect(dlg.reject)
        ok_btn.clicked.connect(dlg.accept)

        if dlg.exec() != QDialog.Accepted:
            return
        chosen = [plan[i] for i in range(lst.count())
                  if lst.item(i).checkState() == Qt.Checked]
        if not chosen:
            # v4.210.0：勾选是用户接下来能做的事 → 待办语义，按 §13.5 用「还没有」
            self.status_label.setText("还没有勾选任何项，未做改动")
            return
        self._do_archive(pdir, chosen, proj_edit.text().strip() or "历史归档")

    def _do_archive(self, pdir, chosen, project):
        """执行归档：先写清单，再逐项移动，失败即停。"""
        import shutil
        rec_dir = os.path.join(pdir, "_归档记录")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        rec_path = os.path.join(rec_dir, f"归档_{stamp}.json")
        moves = []
        ok_n, fail_n = 0, 0
        first_err = ""
        for it in chosen:
            tgt = self._archive_target(pdir, it, project)
            try:
                os.makedirs(os.path.dirname(tgt), exist_ok=True)
                src = it["src"]
                if os.path.isdir(src) and os.path.isdir(tgt):
                    # 目标目录已存在（重复归档）：合并内容，绝不整目录覆盖。
                    # os.replace 到已存在目录在 Windows 上会 OSError，必须逐文件搬。
                    for fn in sorted(os.listdir(src)):
                        s2 = os.path.join(src, fn)
                        t2 = os.path.join(tgt, fn)
                        if os.path.exists(t2):
                            b2, e2 = os.path.splitext(t2)
                            t2 = f"{b2}_{stamp}{e2}"
                        os.replace(s2, t2)
                        moves.append({"from": s2, "to": t2})
                    try:
                        os.rmdir(src)      # 搬空了才删，非空会抛（安全）
                    except Exception:
                        pass
                    ok_n += 1
                    continue
                if os.path.exists(tgt):
                    # 撞名：加时间戳后缀，绝不覆盖
                    base, ext = os.path.splitext(tgt)
                    tgt = f"{base}_{stamp}{ext}"
                os.replace(src, tgt)
                moves.append({"from": src, "to": tgt})
                ok_n += 1
            except Exception as e:
                fail_n += 1
                if not first_err:
                    first_err = f"{os.path.basename(it['src'])}: {e}"
                break     # 失败即停，避免连续出错扩大损失
        try:
            os.makedirs(rec_dir, exist_ok=True)
            with open(rec_path, "w", encoding="utf-8") as f:
                json.dump({"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                           "project": project, "planned": len(chosen),
                           "moved": moves}, f, ensure_ascii=False, indent=2)
        except Exception:
            rec_path = ""
        msg = f"归档完成：移动 {ok_n} 项" + (f"，失败 {fail_n} 项（{first_err}）" if fail_n else "")
        if rec_path:
            msg += f"；记录：{os.path.basename(rec_path)}"
        try:
            self.status_label.setText(msg)
        except Exception:
            print("[归档] " + msg)
        try:
            self._refresh_deliverables()
        except Exception:
            pass

    # ============ 弹层构建 ============
    def _popup_base(self, width, scroll_fixed_h=None):
        """v4.181.1：弹层统一包一层 QScrollArea —— 内容再长也不会把弹层撑出屏幕。

        病根：v4.180.0 修的是 QDialog 类弹窗（走 `clamp_dialog_to_screen`），
        但「设置」「技能库」这两个是 `Qt.Popup` 内嵌弹层，走的是
        `_show_popup → move(pos) + show()` —— **既不限高也不钳位**。
        设置弹层有 5 个分组，内容总高轻松过 700px，而笔记本 @150% 缩放
        可用高度可能只有 472px → 大哥实测「设置弹层向下突出屏幕」。

        改造点（只加一层滚动容器，不动任何业务内容与配色）：
          1. 内容全部进 scroll 的内层 widget，外层只留 16px 边距；
          2. `scroll_fixed_h` 给了就固定滚动区高（技能库沿用原 360），
             不给则由外层限高后自适应；
          3. 真正的高度上限与屏幕钳制交给 `clamp_popup_to_screen`（在 `_show_popup`）。
        """
        from theme_qss import label_second, scroll_transparent
        popup = QWidget(self, Qt.Popup | Qt.FramelessWindowHint)
        popup.setFixedWidth(width)
        popup.setStyleSheet(
            f"QWidget{{background:{THEME['card']};"
            f"border:1px solid {THEME['border_highlight']};border-radius:10px;}}"
            f"QLabel{{color:{THEME['text']};background:transparent;}}"
            f"QPushButton{{border:none;background:transparent;color:{THEME['text']};}}"
            f"QPushButton:hover{{background:rgba(10,10,12,0.04);}}"
            f"{scroll_transparent()}"
            f"QComboBox{{background:{THEME['elev']};border:none;border-radius:6px;"
            f"padding:8px 8px;font-size:12px;color:{THEME['text']};}}"
            f"QComboBox QAbstractItemView{{background:{THEME['card']};border:none;"
            f"color:{THEME['text']};selection-background-color:{THEME['accent']};}}"
            f"QLineEdit{{background:{THEME['elev']};border:1px solid {THEME['border']};"
            f"border-radius:6px;padding:8px 8px;color:{THEME['text']};font-size:12px;}}"
            f"QLineEdit:focus{{border-color:{THEME['accent']};}}"
            f"QCheckBox{{{label_second()}}}"
            f"QCheckBox::indicator{{width:16px;height:16px;}}")
        outer = QVBoxLayout(popup)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 让滚轮事件能穿透到滚动区（内层 widget 默认会吞掉 wheel）
        if scroll_fixed_h:
            scroll.setFixedHeight(scroll_fixed_h)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        popup._popup_scroll = scroll
        return popup, layout

    def _popup_title(self, layout, text):
        from theme_qss import label_title
        t = QLabel(text)
        t.setStyleSheet(
            label_title(weight="bold") + "padding-bottom:4px;")
        layout.addWidget(t)

    def _build_skill_popup(self):
        # v4.181.1：滚动容器已由 _popup_base 统一提供（scroll_fixed_h=360 沿用原行为），
        # 这里不再自建 QScrollArea —— 否则两层滚动区嵌套会互相抢滚轮事件。
        popup, layout = self._popup_base(260, scroll_fixed_h=360)
        self._popup_title(layout, "技能库")
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(0, 0, 0, 0)
        inner_layout.setSpacing(4)
        layout.addWidget(inner)
        return popup, inner_layout

    def _build_settings_popup(self):
        # v4.148.8：宽度 300 → 360。原因（实测「设置页挤成一团」）：
        # 下面 model_combo 的 setMinimumWidth(260) + popup 边距 16×2 + 分组内边距 12×2
        # = 316 > 300 —— 容器比子控件的最小宽度还窄，Qt 只能强行压缩/重叠，
        # 视觉上就是「挤成一团」。这里给足宽度，并同时把 combo 的最小宽度降到 200。
        from theme_qss import label_body, label_micro, label_second
        popup, layout = self._popup_base(360)
        self._popup_title(layout, "模型与连接")

        # v4.112 P2：弹层组卡片统一风格（与设置页 info card 对齐：radius 10 + padding 16）
        group_style = (
            f"QFrame{{background:{THEME['elev']};border:1px solid {THEME['border']};"
            f"border-radius:10px;padding:16px;}}")

        # ---- 模型组 ----
        group_model = QFrame()
        group_model.setStyleSheet(group_style)
        gml = QVBoxLayout(group_model)
        gml.setContentsMargins(12, 12, 12, 12)
        gml.setSpacing(8)

        gmt = QLabel("模型选择")
        gmt.setStyleSheet(label_second(color_key="text", weight="semibold"))
        gml.addWidget(gmt)
        gmd = QLabel("切换 API 后端与模型")
        gmd.setStyleSheet(label_micro())
        gml.addWidget(gmd)

        # v4.148.8：改 _NoWheelCombo（滚轮不再切档）；最小宽度 260 → 200
        # （260 会让弹窗可用宽度不足，是「挤成一团」的一半原因）
        self.model_combo = _NoWheelCombo()
        self.model_combo.setMinimumWidth(200)
        gml.addWidget(self.model_combo)
        layout.addWidget(group_model)

        # ---- API Key 组 ----
        group_apikey = QFrame()
        group_apikey.setStyleSheet(
            f"QFrame{{background:{THEME['elev']};border:1px solid {THEME['border']};border-radius:10px;padding:16px;}}")
        gakl = QVBoxLayout(group_apikey)
        gakl.setContentsMargins(12, 12, 12, 12)
        gakl.setSpacing(8)

        gakt = QLabel("API Key")
        gakt.setStyleSheet(label_second(color_key="text", weight="semibold"))
        gakl.addWidget(gakt)
        gakd = QLabel("用于认证的密钥，回车保存")
        gakd.setStyleSheet(label_micro())
        gakl.addWidget(gakd)

        api_row = QHBoxLayout()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.Password)
        self.api_key_edit.setPlaceholderText("输入 API Key 后回车保存")
        self.api_key_edit.setText(self.cfg.get("api_key", ""))
        self.api_key_edit.returnPressed.connect(self._save_api_key)
        api_row.addWidget(self.api_key_edit, 1)

        self.api_key_toggle = QPushButton("◉")
        # v4.210.3：30→32 命中区（UI_QA §8）。
        self.api_key_toggle.setFixedSize(32, 32)
        self.api_key_toggle.setToolTip("显示/隐藏")
        self.api_key_toggle.setStyleSheet(
            f"QPushButton{{background:transparent;border:none;color:{THEME['dim']};"
            f"font-size:16px;border-radius:6px;}}"
            f"QPushButton:hover{{background:{THEME['sidebar_hover']};color:{THEME['text']};}}")
        self.api_key_toggle.setCheckable(True)
        self.api_key_toggle.clicked.connect(self._toggle_api_key_visible)
        api_row.addWidget(self.api_key_toggle)
        gakl.addLayout(api_row)
        layout.addWidget(group_apikey)

        # ---- 记忆加密（v4.75） ----
        group_enc = QFrame()
        group_enc.setStyleSheet(
            f"QFrame{{background:{THEME['elev']};border:1px solid {THEME['border']};border-radius:10px;padding:16px;}}")
        encl = QVBoxLayout(group_enc)
        encl.setContentsMargins(12, 12, 12, 12)
        encl.setSpacing(8)
        enct = QLabel("记忆加密口令")
        enct.setStyleSheet(label_second(color_key="text", weight="semibold"))
        encl.addWidget(enct)
        encd = QLabel("启用后聊天记录与长期记忆以 Fernet 加密落盘（.enc），明文不残留；"
                      "口令经 PBKDF2 派生，salt 存于本地。留空=关闭加密。")
        encd.setWordWrap(True)
        encd.setStyleSheet(label_micro())
        encl.addWidget(encd)
        enc_row = QHBoxLayout()
        self.enc_pw_edit = QLineEdit()
        self.enc_pw_edit.setEchoMode(QLineEdit.Password)
        self.enc_pw_edit.setPlaceholderText("设置口令后回车保存（留空则关闭）")
        self.enc_pw_edit.setText(self.cfg.get("memory_encryption_passphrase", ""))
        self.enc_pw_edit.returnPressed.connect(self._save_enc_passphrase)
        enc_row.addWidget(self.enc_pw_edit, 1)
        enc_save = QPushButton("保存")
        enc_save.setFixedHeight(32)
        enc_save.setStyleSheet(
            f"QPushButton{{background:{THEME['accent']};border:none;border-radius:8px;"
            f"padding:0 12px;font-size:12px;color:#fff;}}"
            f"QPushButton:hover{{background:{THEME['accent_hover']};}}")
        enc_save.clicked.connect(self._save_enc_passphrase)
        enc_row.addWidget(enc_save)
        encl.addLayout(enc_row)
        layout.addWidget(group_enc)

        # ---- 功能开关组 ----
        group_toggles = QFrame()
        group_toggles.setStyleSheet(
            f"QFrame{{background:{THEME['elev']};border:1px solid {THEME['border']};border-radius:10px;padding:16px;}}")
        gtl = QVBoxLayout(group_toggles)
        gtl.setContentsMargins(12, 12, 12, 12)
        gtl.setSpacing(8)

        gtt = QLabel("功能开关")
        gtt.setStyleSheet(label_second(color_key="text", weight="semibold"))
        gtl.addWidget(gtt)

        def _toggle_row(title, desc, var_name, checked, color=None):
            from theme_qss import label_second
            row_w = QWidget()
            rl = QVBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(4)

            cb = QCheckBox(title)
            cb.setChecked(checked)
            if color:
                cb.setStyleSheet(f"color:{color};font-size:12px;")
            else:
                cb.setStyleSheet(label_second())
            rl.addWidget(cb)

            dl = QLabel(desc)
            dl.setStyleSheet(f"font-size:{THEME['font_micro']};color:{THEME['faint']};padding-left:20px;")
            rl.addWidget(dl)

            if var_name == "search":
                cb.stateChanged.connect(self._on_search_toggle)
                self.search_toggle = cb
            elif var_name == "agent":
                cb.stateChanged.connect(self._on_agent_toggle)
                self.agent_toggle = cb
            elif var_name == "skip_confirm":
                cb.stateChanged.connect(self._on_skip_confirm_toggle)
                self.skip_confirm_toggle = cb
            return row_w

        gtl.addWidget(_toggle_row("联网搜索", "搜索失败自动降级为纯模型回答",
                                   "search", self.cfg.get("search_enabled", True)))
        _agent_row = _toggle_row(
            "总是启用工具",
            "高级。打开后每句话都按能动手来处理。平时用上面的三档即可，不必单独开。",
            "agent", self.cfg.get("agent_mode", False),
            THEME["ok"])

        # v4.264.0：人话三档映射现有 agent_mode + permission_mode，五档收进折叠。
        _persona_label = QLabel("怎么干活")
        _persona_label.setStyleSheet(label_body(weight="semibold") + "padding-top:8px;")
        gtl.addWidget(_persona_label)
        self.settings_persona_combo = _NoWheelCombo()
        self.settings_persona_combo.setFixedHeight(32)
        self._fill_persona_combo(self.settings_persona_combo)
        self.settings_persona_combo.activated.connect(self._on_persona_picked)
        gtl.addWidget(self.settings_persona_combo)
        _persona_hint = QLabel("只聊天：不调用工具。助手做事：需要时才动手并先问。尽量自己做：能做的尽量自己做。")
        _persona_hint.setWordWrap(True)
        _persona_hint.setStyleSheet(
            f"font-size:{THEME['font_micro']};color:{THEME['faint']};padding-left:4px;")
        gtl.addWidget(_persona_hint)

        _adv_hint = QLabel("日常用上面三档就够。下面是细调，包括五档执行模式和「总是启用工具」。")
        _adv_hint.setWordWrap(True)
        _adv_hint.setStyleSheet(
            f"font-size:{THEME['font_micro']};color:{THEME['faint']};padding-left:4px;")
        gtl.addWidget(_adv_hint)
        self._perm_advanced_btn = QPushButton("高级选项：五档执行 / 总是启用工具")
        self._perm_advanced_btn.setCheckable(True)
        self._perm_advanced_btn.setFixedHeight(32)
        self._perm_advanced_btn.setCursor(Qt.PointingHandCursor)
        self._perm_advanced_btn.setStyleSheet(
            f"QPushButton{{background:transparent;border:none;color:{THEME['dim']};"
            f"font-size:12px;text-align:left;padding:0 4px;}}"
            f"QPushButton:hover{{color:{THEME['text']};}}")
        gtl.addWidget(self._perm_advanced_btn)
        self._perm_advanced = QWidget()
        _adv_lay = QVBoxLayout(self._perm_advanced)
        _adv_lay.setContentsMargins(0, 0, 0, 0)
        _adv_lay.setSpacing(6)
        _adv_lay.addWidget(_agent_row)
        _mode_label = QLabel("执行模式")
        _mode_label.setStyleSheet(label_body(weight="semibold") + "padding-top:4px;")
        _adv_lay.addWidget(_mode_label)
        self.permission_mode_combo = _NoWheelCombo()
        self.permission_mode_combo.setStyleSheet(
            f"font-size:12px;color:{THEME['text']};padding:4px;")
        for _m, _t in MODES.items():
            self.permission_mode_combo.addItem(_t, _m)
        _idx = self.permission_mode_combo.findData(self.permission_engine.mode)
        if _idx >= 0:
            self.permission_mode_combo.setCurrentIndex(_idx)
        # v4.149.0：activated 只在用户真选时发出，避免滚轮静默改安全档。
        self.permission_mode_combo.activated.connect(self._on_mode_change)
        _adv_lay.addWidget(self.permission_mode_combo)
        _mode_hint = QLabel("交互：危险操作逐个问 ｜ 规划：只做只读 ｜ 自动：只读与半自主直行，手动档仍确认 ｜ 仅讨论：不执行 ｜ 自定义：仅白名单免确认")
        _mode_hint.setWordWrap(True)
        _mode_hint.setStyleSheet(
            f"font-size:{THEME['font_micro']};color:{THEME['faint']};padding-left:4px;padding-bottom:4px;")
        _adv_lay.addWidget(_mode_hint)
        _route_hint = QLabel(
            "route_complex_v1 是费钱的调试回退：config.json 里写成 true 时，"
            "复杂任务改走旧判定。日常不要开。")
        _route_hint.setWordWrap(True)
        _route_hint.setStyleSheet(
            f"font-size:{THEME['font_micro']};color:{THEME['faint']};padding-left:4px;")
        _adv_lay.addWidget(_route_hint)
        self._perm_advanced.setVisible(False)
        self._perm_advanced_btn.toggled.connect(self._perm_advanced.setVisible)
        gtl.addWidget(self._perm_advanced)

        self._trust_settings_lbl = QLabel("会话信任：会逐项询问。少问之后，对话输入区的徽章可以收回。")
        self._trust_settings_lbl.setWordWrap(True)
        self._trust_settings_lbl.setStyleSheet(
            f"font-size:{THEME['font_micro']};color:{THEME['faint']};padding-left:4px;")
        gtl.addWidget(self._trust_settings_lbl)
        self.trust_revoke_btn = QPushButton("收回少问")
        self.trust_revoke_btn.setFixedHeight(32)
        self.trust_revoke_btn.setVisible(False)
        self.trust_revoke_btn.setCursor(Qt.PointingHandCursor)
        self.trust_revoke_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['elev']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:12px;color:{THEME['text']};text-align:left;}}"
            f"QPushButton:hover{{border-color:{THEME['danger']};color:{THEME['danger']};}}")
        self.trust_revoke_btn.clicked.connect(self._revoke_session_trust)
        gtl.addWidget(self.trust_revoke_btn)

        _detail_row = QCheckBox("在对话显示工具细节")
        _detail_row.setChecked(bool(self.cfg.get(ui_focus.SHOW_TOOL_DETAILS_KEY, False)))
        _detail_row.setStyleSheet(label_second())
        _detail_row.stateChanged.connect(self._on_show_tool_details_toggle)
        gtl.addWidget(_detail_row)
        _detail_hint = QLabel("默认关。关掉时，工具过程只出现在输入框上方的一行进度里。")
        _detail_hint.setWordWrap(True)
        _detail_hint.setStyleSheet(
            f"font-size:{THEME['font_micro']};color:{THEME['faint']};padding-left:20px;")
        gtl.addWidget(_detail_hint)
        layout.addWidget(group_toggles)
        self._sync_persona_widgets()
        self._sync_trust_badge()

        # ---- 自动备份（v4.76，OS 级任务计划程序） ----
        group_backup = QFrame()
        group_backup.setStyleSheet(
            f"QFrame{{background:{THEME['elev']};border:1px solid {THEME['border']};border-radius:10px;padding:16px;}}")
        bkl = QVBoxLayout(group_backup)
        bkl.setContentsMargins(12, 12, 12, 12)
        bkl.setSpacing(8)
        bkt = QLabel("自动备份（系统级）")
        bkt.setStyleSheet(label_second(color_key="text", weight="semibold"))
        bkl.addWidget(bkt)
        bkd = QLabel("定时把 ~/Documents/小臭玩AI（记忆/配置/反馈）备份到 backups/。"
                     "由 Windows 任务计划程序执行，关程序也能跑。")
        bkd.setWordWrap(True)
        bkd.setStyleSheet(label_micro())
        bkl.addWidget(bkd)
        bk_row = QHBoxLayout()
        self.ab_freq_combo = _NoWheelCombo()
        self.ab_freq_combo.addItem("关闭", "")
        self.ab_freq_combo.addItem("每日", "daily")
        self.ab_freq_combo.addItem("每周", "weekly")
        _cur_freq = self.cfg.get("autobackup_freq", "")
        _fi = self.ab_freq_combo.findData(_cur_freq)
        if _fi >= 0:
            self.ab_freq_combo.setCurrentIndex(_fi)
        bk_row.addWidget(self.ab_freq_combo)
        self.ab_time_edit = QTimeEdit()
        self.ab_time_edit.setDisplayFormat("HH:mm")
        try:
            self.ab_time_edit.setTime(
                datetime.strptime(self.cfg.get("autobackup_time", "03:00"), "%H:%M").time())
        except Exception:
            self.ab_time_edit.setTime(datetime.strptime("03:00", "%H:%M").time())
        bk_row.addWidget(self.ab_time_edit)
        bkl.addLayout(bk_row)
        bk_btn_row = QHBoxLayout()
        ab_apply = QPushButton("应用计划")
        ab_apply.setFixedHeight(32)
        ab_apply.setStyleSheet(
            f"QPushButton{{background:{THEME['accent']};border:none;border-radius:8px;"
            f"padding:0 12px;font-size:12px;color:#fff;}}"
            f"QPushButton:hover{{background:{THEME['accent_hover']};}}")
        ab_apply.clicked.connect(self._save_autobackup_settings)
        bk_btn_row.addWidget(ab_apply)
        ab_now = QPushButton("立即备份")
        ab_now.setFixedHeight(32)
        ab_now.setStyleSheet(
            f"QPushButton{{background:{THEME['elev']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:12px;color:{THEME['text']};}}"
            f"QPushButton:hover{{background:{THEME['border_highlight']};}}")
        ab_now.clicked.connect(self._run_backup_now)
        bk_btn_row.addWidget(ab_now)
        bk_btn_row.addStretch(1)
        bkl.addLayout(bk_btn_row)
        layout.addWidget(group_backup)

        # ---- 版本 / 更新（v4.76） ----
        group_ver = QFrame()
        group_ver.setStyleSheet(
            f"QFrame{{background:{THEME['elev']};border:1px solid {THEME['border']};border-radius:10px;padding:16px;}}")
        vl = QVBoxLayout(group_ver)
        vl.setContentsMargins(12, 12, 12, 12)
        vl.setSpacing(8)
        vt = QLabel("版本与更新")
        vt.setStyleSheet(label_second(color_key="text", weight="semibold"))
        vl.addWidget(vt)
        from config import APP_VERSION, APP_BUILD_DATE, UPDATE_CHECK_URL
        vinfo = QLabel(f"当前版本：{APP_VERSION}　构建日期：{APP_BUILD_DATE}")
        vinfo.setStyleSheet(label_micro())
        vl.addWidget(vinfo)
        vrow = QHBoxLayout()
        chk_btn = QPushButton("检查更新")
        chk_btn.setFixedHeight(32)
        chk_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['elev']};border:1px solid {THEME['border']};"
            f"border-radius:8px;padding:0 12px;font-size:12px;color:{THEME['text']};}}"
            f"QPushButton:hover{{background:{THEME['border_highlight']};}}")
        chk_btn.clicked.connect(self._check_update)
        vrow.addWidget(chk_btn)
        if not (self.cfg.get("update_check_url", "") or UPDATE_CHECK_URL):
            note = QLabel("（本地构建，无在线更新通道）")
            note.setStyleSheet(label_micro())
            vrow.addWidget(note)
        vrow.addStretch(1)
        vl.addLayout(vrow)
        layout.addWidget(group_ver)

        # ---- 性能基线（v4.78） ----
        try:
            import perf_baseline as _pb
            group_perf = QFrame()
            group_perf.setStyleSheet(
                f"QFrame{{background:{THEME['elev']};border:1px solid {THEME['border']};border-radius:10px;padding:16px;}}")
            pl = QVBoxLayout(group_perf)
            pl.setContentsMargins(12, 12, 12, 12)
            pl.setSpacing(8)
            pt = QLabel("性能基线")
            pt.setStyleSheet(label_second(color_key="text", weight="semibold"))
            pl.addWidget(pt)
            # 最近一次冷启动耗时分解
            su = _pb.last_startup()
            if su:
                parts = ["最近冷启动 %.2fs" % (su.get("total") or 0)]
                for s in su.get("stages", [])[-6:]:
                    parts.append("%s %.2fs" % (s.get("stage"), s.get("dt") or 0))
                sl = QLabel("  ·  ".join(parts))
            else:
                sl = QLabel("尚未采集到启动耗时（启动后才会记录）")
            sl.setWordWrap(True)
            sl.setStyleSheet(label_micro())
            pl.addWidget(sl)
            # 按钮行：跑基线 / 设为基线
            prow = QHBoxLayout()
            btn_style = (
                f"QPushButton{{background:{THEME['elev']};border:1px solid {THEME['border']};"
                f"border-radius:8px;padding:0 12px;font-size:12px;color:{THEME['text']};}}"
                f"QPushButton:hover{{background:{THEME['border_highlight']};}}")
            run_btn = QPushButton("跑性能基线")
            run_btn.setFixedHeight(32)
            run_btn.setStyleSheet(btn_style)
            run_btn.clicked.connect(lambda: self._run_perf(False))
            set_btn = QPushButton("设为当前基线")
            set_btn.setFixedHeight(32)
            set_btn.setStyleSheet(btn_style)
            set_btn.clicked.connect(lambda: self._run_perf(True))
            prow.addWidget(run_btn)
            prow.addWidget(set_btn)
            prow.addStretch(1)
            pl.addLayout(prow)
            layout.addWidget(group_perf)
        except Exception:
            pass

        # ---- 导出 ----
        export_btn = QPushButton("导出当前对话")
        export_btn.setFixedHeight(32)
        export_btn.setStyleSheet(
            f"QPushButton{{background:{THEME['elev']};border:none;border-radius:8px;"
            f"padding:8px 8px;font-size:13px;color:{THEME['text']};text-align:left;}}"
            f"QPushButton:hover{{background:{THEME['border_highlight']};}}")
        export_btn.clicked.connect(self.export_session)
        layout.addWidget(export_btn)

        return popup

    def _mount_settings_form(self, lay):
        """把原来弹层里的表单嵌进设置页。控件身份不变，只换父级。"""
        popup = getattr(self, "_settings_popup", None)
        scroll = getattr(popup, "_popup_scroll", None) if popup is not None else None
        inner = None
        if scroll is not None:
            try:
                inner = scroll.takeWidget()
            except Exception:
                inner = None
        if inner is None:
            return
        try:
            popup.hide()
        except Exception:
            pass
        self._settings_form_host = inner
        lay.addWidget(inner)

    def _show_popup(self, popup):
        if popup is getattr(self, "_settings_popup", None):
            idx = getattr(self, "_nav_index_by_label", {}).get("设置")
            if idx is not None:
                self._switch_nav(idx)
            return
        if popup.isVisible():
            popup.hide()
            return
        for p in (self._skill_popup, self._settings_popup):
            if p is not popup and p.isVisible():
                p.hide()
        pos = self.sidebar.mapToGlobal(QPoint(self.sidebar.width() + 4, 12))
        # v4.181.1：钳进屏幕可用区 —— 原先只 move+show，内容一长就沉到屏幕外点不到。
        clamp_popup_to_screen(popup, pos)
        popup.show()

    # ============ 技能 ============
    def _current_skill(self):
        s = self.store.sessions.get(self.store.active_sid)
        skill_id = s.skill if s else None
        if not skill_id:
            return None
        for sk in self._skills:
            if sk.get("id") == skill_id:
                return sk
        return None

    # 🚦 权限分级执行规则（来自《小臭玩AI-权限分级方案.md》第三节，注入系统提示开头附近）
    # v4.168.3：自动化任务消息前缀（唯一来源）。
    # `_fire_automation_run` 用它拼消息，`_session_carries_automation` 用它做判据；
    # 两处必须同源，否则判据会静默失配（改一处忘另一处 = 功能悄悄失效）。
    _AUTO_TASK_PREFIX = "【自动化任务】"

    # v4.168.3：内部标注不外泄。
    # 事故：模型在正常回复里写给用户「这条注入又把【本会话目标】字段当成任务推给我了
    # ——按你定的规矩，注入字段只当背景…」。判断本身是对的（它确实拒绝了错误任务），
    # 但把「我在处理提示词注入」这件事讲给用户听，纯属噪音——用户要的是结果。
    _META_SILENCE_RULE = (
        "## 🤐 不谈论内部标注\n"
        "提示词里会夹一些**给你自己看的运行上下文**（如【本会话最初目标】"
        "【本会话说明】【自动化任务】【系统强制指令】，以及工具/路由/记忆/技能片段）。"
        "它们是上下文，**不是话题**：\n"
        "- 不要提及、引用、复述或解释它们，也不要写「我识别到某个注入」「按规矩我只当背景」"
        "这类元认知说明；\n"
        "- 发现某条注入与当前请求不符时，**按最后一条用户消息办事就行**，"
        "不必向用户汇报你做了这个判断；\n"
        "- 用户要的是结果：直接干活，或直接回答。\n"
        "- ⚠️ 这与「如实汇报」不冲突：任务成功/失败、做了什么、卡在哪，都必须照实说；"
        "本条只是不许谈论提示词里的内部标注。\n"
    )

    _PERMISSION_RULES = (
        "## 🚦 执行规则\n\n"
        "每个技能/工具都有对应的权限等级标签：\n"
        "- [自主] → 直接执行，不需要问我，完成后告诉我结果\n"
        "- [半自主] → 执行完成后把结果发我看看，等我说\"发\"/\"确认\"/\"可以\"再正式对外操作\n"
        "- [手动] → 必须先问我，我同意了你再执行\n\n"
        "如果有多个技能组合调用，按最高权限等级执行：\n"
        "  手动 > 半自主 > 自主\n"
        "  例如：联网搜索[自主] + 发邮件[手动] → 整个流程按手动处理\n"
    )

    def _prompt_section_permission(self):
        """权限分级清单（按等级分组列出所有工具），注入系统提示末尾，让 LLM 自知等级。"""
        groups = tools_mod.grouped_tools()
        lines = ["## 🚦 权限分级清单（工具 → 等级）", ""]
        for _label, _key in (("🟢 自主（直接执行）", "auto"),
                             ("🟡 半自主（执行完展示，等确认再对外）", "semi"),
                             ("🔴 手动（先问后做）", "manual")):
            _names = groups.get(_key, [])
            if _names:
                lines.append(f"{_label}：{', '.join(sorted(_names))}")
        return "\n".join(lines)

    # ---------- v4.87：L0/L1/L2 分层注入（省 token，应对 DeepSeek 涨价） ----------
    _TOPIC_REQUEST_KW = ("选题", "方向", "盘点", "爆款", "写什么", "列几个",
                         "赛道", "建议", "做什么内容", "内容方向", "给我一些")

    def _recent_user_query(self):
        """取最近一条用户消息文本，用于按需注入判断（L2 触发）。"""
        try:
            msgs = self.store.active().messages if self.store else []
            for m in reversed(msgs):
                if isinstance(m, dict) and m.get("role") == "user":
                    c = m.get("content")
                    if isinstance(c, str):
                        return c
                    if isinstance(c, list):  # 多模态（含图片/文本）
                        for p in c:
                            if isinstance(p, dict) and p.get("type") == "text":
                                return p.get("text", "")
        except Exception:
            pass
        return ""

    def _last_user_intent_is_action(self):
        """本轮用户消息是否表达了「执行意图」（v4.169.0 P0-3 来源闸用）。

        与 `_stream_once` 取"最后一句"同一纪律：**跳过框架注入的 `_internal` 消息**
        （强制指令 / nudge / 撒谎检测都不是"用户的话"，且都含"不要"等词，
        拿它们判意图会把结果带偏）。

        判不了就返回 True（保守）：宁可少拦，也不要让正常任务每步都弹确认 ——
        来源闸的定位是"补最后一道网"，不是"把所有操作都变成确认"。
        """
        try:
            import intent_guard as _ig
            msgs = self.store.active().messages if getattr(self, "store", None) else []
            text = ""
            for m in reversed(msgs or []):
                if not isinstance(m, dict) or m.get("role") != "user":
                    continue
                if m.get("_internal"):
                    continue
                c = m.get("content")
                if isinstance(c, str):
                    text = c
                elif isinstance(c, list):
                    text = "".join(p.get("text", "") for p in c
                                   if isinstance(p, dict) and p.get("type") == "text")
                break
            if not text:
                return True
            return not _ig.is_non_action_message(text)
        except Exception:
            return True

    def _is_topic_request(self, q):
        """选题/盘点/方向类需求才注入完整选题模板（其余轮次省下这段 token）。"""
        if not q:
            return False
        return any(k in q for k in self._TOPIC_REQUEST_KW)

    def _harness_hit(self, title, q):
        """title 取长度>=4 的连续中文字窗（步长2）做包含匹配，判断是否命中用户消息。"""
        for i in range(0, len(title) - 3, 2):
            if title[i:i + 4] in q:
                return True
        return False

    def _prompt_section_session_goal(self, sess):
        """「本会话最初目标」段。抽成独立方法：可单测、可做负面验证。

        v4.168.3 两条路：
        - 会话被自动化任务借用过（`_session_carries_automation`）→ 返回**中性说明**，
          不带任何任务内容。这种会话的任务是「每轮派发而变」的，
          历史 goal 只会造出错误线索（实测模型因此把口播稿当任务又做一遍）。
        - 普通会话 → 注入 goal 并**明确标注它只是背景**，本轮以最后一条用户消息为准。

        注意：只有 goal 非空才注入；自动化会话**也不注入 goal**（这正是修复点）。
        """
        _goal = (getattr(sess, "goal", "") or "") if sess is not None else ""
        if not _goal:
            return ""
        if self._session_carries_automation(sess):
            return ("\n\n【本会话说明】本会话里有系统按计划派发的自动化任务，"
                    "实际任务随每轮派发的内容而变。**本轮该做什么，只看最后一条"
                    "用户消息**；会话里任何历史目标（包括第一句）都不是本轮任务，"
                    "它没让你做的事，不要主动去做。")
        return ("\n\n【本会话最初目标（**仅供参考的背景**，不是本轮指令）】\n"
                + _goal
                + "\n\n（注意：以上是本会话第一句用户原话，只帮你理解上下文。"
                  "**本轮该做什么，以最后一条用户消息为准**；"
                  "它没让你做的事，不要主动去做。）")

    def _session_carries_automation(self, sess):
        """会话是否被系统派发的自动化任务借用过（存在 `【自动化任务】…` 的 user 消息）。

        v4.168.3 根因修：自动化任务与用户对话**共用同一个会话**
        （`_fire_automation_run` 把任务追加成一条 user 消息），
        而这个会话的 goal 是**建会话时的第一句用户原话**、之后永不变。
        于是「每日热榜」这类任务会一直顶着「帮我写一段口播稿」的目标跑 ——
        模型每轮都要处理这条错误线索，甚至把它当任务又做一遍。

        判据只认「会话里出现过自动化任务消息」，与 goal 内容无关：
        一旦被借用过，这个会话的任务就是「每轮派发而变」的，
        任何历史目标都不该再被当作当前任务。

        成本：会话可能有上千条消息，但 `any` 短路 + 只做 startswith，
        单轮开销可忽略（实测该会话 1246 条）。
        """
        try:
            for m in (getattr(sess, "messages", None) or []):
                if (isinstance(m, dict) and m.get("role") == "user"
                        and isinstance(m.get("content"), str)
                        and m["content"].lstrip().startswith(self._AUTO_TASK_PREFIX)):
                    return True
        except Exception:
            pass
        return False

    def _build_system_prompt(self):
        """整段提示。发给模型时用 `_split_system_prompt`，别把当轮背景放进开头。"""
        stable, dynamic = self._split_system_prompt()
        if dynamic:
            return stable + "\n\n" + dynamic
        return stable

    def _split_system_prompt(self):
        """(稳定前缀, 当轮背景)。前缀不含时间、日期、记忆和当轮状态。"""
        base = self.cfg["system_prompt"]
        base += "\n\n" + self._PERMISSION_RULES
        base += "\n\n" + self._META_SILENCE_RULE
        try:
            sess = self.store.active() if hasattr(self, "store") else None
            base += self._prompt_section_session_goal(sess)
        except Exception:
            pass
        user_query = self._recent_user_query()
        sk_section = self._prompt_section_skill()
        agent = getattr(self, "_agent_active", False)
        if agent:
            base += AGENT_SYS_APPEND
            base += self._build_tool_overview()
        else:
            base += (
                "\n\n【模式说明：当前为「普通对话模式」，你无法直接调用任何工具】\n"
                "· 若下方消息中包含【联网搜索结果】，请直接基于它作答；不要声称自己会去搜索或调用 web_search。\n"
                "· 若没有提供搜索结果，请基于自身知识简明回答，并说明『未检索到联网资料』。\n"
                "· 需要写文件/执行代码/生成图片/实际操作等任务时，请明确提示用户：「请切到『助手做事』让我执行」，不要假装已完成，也不要提「Agent 模式」。\n"
                "· 禁止输出「我现在去搜索/马上执行/下一步」之类的承诺性文字却不真正行动。\n"
                "· 覆盖说明：上方系统提示里的「命中路由表关键词必须调工具」「事实问题必须 web_search」两条约束，"
                "在普通对话模式下不适用，请以本【模式说明】为准。"
            )
        base += load_dynamic_skills(compact=True)
        rules = self._prompt_section_rules()
        if rules:
            base += "\n\n" + rules
        base += "\n\n" + self._prompt_section_permission()
        base += "\n\n" + self._prompt_section_harness("")
        dyn_parts = []
        if sk_section:
            dyn_parts.append(sk_section)
        if agent:
            _pd = self._prompt_section_products_dir()
            if _pd:
                dyn_parts.append(_pd)
        mem = self._prompt_section_memory()
        if mem:
            dyn_parts.append(mem)
        hits = self._harness_hits_block(user_query)
        if hits:
            dyn_parts.append(hits)
        facts = self._prompt_section_facts()
        if facts:
            dyn_parts.append(facts)
        if self._is_topic_request(user_query):
            try:
                from config import TOPIC_IDEA_TEMPLATE
                dyn_parts.append(TOPIC_IDEA_TEMPLATE)
            except Exception:
                pass
        return base, "\n\n".join(dyn_parts)

    def _prompt_section_skill(self):
        """当前技能 prompt（普通/Agent 模式都注入）。"""
        sk = self._current_skill()
        if not sk:
            return ""
        return f'【当前技能：{sk.get("name", "")}】\n{sk.get("prompt", "")}'

    def _prompt_section_products_dir(self):
        """v4.129：把「当前产物落盘目录」告诉模型。

        只在 Agent 模式 + dated 分层开启时注入（普通模式没工具，注入纯浪费 token）。
        目的是让 write_file / 报告类产物也进 产物/YYYY-MM-DD/<项目>/，
        而不是继续散落在产物根目录（实测根目录堆了 20+ 个散落 md/html/png）。
        """
        try:
            import product_layout
            if not product_layout.is_dated_layout_enabled(self.cfg):
                return ""
            pj = product_layout.current_project()
            base_dir = product_layout.product_dir(
                config.PRODUCTS_DIR, kind="md", project=pj,
                layout="dated", make=False)
            return (
                f"【产物落盘目录（v4.129 分层）】\n"
                f"· 今天日期：{product_layout.today()}；当前项目：{pj}\n"
                f"· 文档类产物请写到：{base_dir}\n"
                f"· 其他类型把上面路径末尾的「文档」换成对应目录：图片 / 视频 / 截图 / 脚本 / 网页 / 音频 / 表格\n"
                f"· 生成类工具（image_gen / video_gen / screenshot）已自动落位，你无需指定路径。\n"
                f"· 用户明确指定了路径时，以用户指定为准。"
            )
        except Exception:
            return ""

    def _prompt_section_rules(self):
        """行为规范 agent_rules.md（根目录找不到回退 _internal/，文件缺失静默跳过）。"""
        _ar = os.path.join(APP_DIR, "agent_rules.md")
        if not os.path.exists(_ar):
            _ar2 = os.path.join(APP_DIR, "_internal", "agent_rules.md")
            if os.path.exists(_ar2):
                _ar = _ar2
        if not os.path.exists(_ar):
            return ""
        try:
            with open(_ar, encoding="utf-8") as _f:
                return "【行为规范 agent_rules.md】\n" + _f.read()[:3000]
        except Exception:
            return ""

    def _prompt_section_memory(self):
        """v4.73：跨对话长期记忆——语义召回（钉住核心画像 + 相关记忆 top-k）。

        用当前会话最近的用户消息作查询，召回相关长期记忆；核心画像无条件注入。
        替换旧版 load_recent 尾部平铺（无论聊什么都灌末尾 4KB，且早期重要记忆会被滚动淘汰冲掉）。
        """
        try:
            from memory_store import recall_memory
            msgs = []
            try:
                msgs = self.store.active().messages if self.store else []
            except Exception:
                msgs = []
            # 取最近 3 条用户消息作为召回查询
            qparts = []
            for m in msgs[-8:]:
                if isinstance(m, dict) and m.get("role") == "user":
                    c = m.get("content")
                    if isinstance(c, str):
                        qparts.append(c)
            query = "\n".join(qparts[-3:])
            from memory_store import format_recall_note
            mem = recall_memory(query, limit=8, max_chars=3000)
            if mem:
                # v4.320.0 P3-2：带来源标注的隐藏注记；本段会作为 dynamic 背景
                # 经 prompt_cache 的 CONTEXT_MARK 附到历史末尾，不进 system prompt。
                return format_recall_note(mem, max_chars=3000)
        except Exception:
            pass
        return ""

    def _prompt_section_facts(self):
        """v4.60：系统事实锚点——注入运行时真实数据，防止自检时模型瞎猜。"""
        import os
        lines = ["【系统事实（自检时以此为准，不要猜测）】"]
        data_dir = os.path.expanduser("~/Documents/小臭玩AI")
        lines.append(f"- 数据目录：{data_dir}")
        lines.append("- 记忆库：memory.md + memory.db (SQLite FTS5)")
        ov = self.cfg.get("obsidian_vault_path", "")
        lines.append(f"- Obsidian Vault：{'未配置' if not ov else ov}")
        # v4.236.0：rag_data 属运行数据，真实默认值就是 WORKSPACE_DIR（config 里
        # 已这么归口），这里的 APP_DIR 兜底是 v4.164.0 迁移时的漏改残留。
        rd = self.cfg.get("rag_data_dir", "") or os.path.join(WORKSPACE_DIR, "rag_data")
        lines.append(f"- RAG 目录：{rd}")
        try:
            import sqlite3
            for db, label in [("xiaochou.db", "应用库"), ("agent_log.db", "日志库")]:
                dp = os.path.join(data_dir, db)
                if os.path.exists(dp):
                    conn = sqlite3.connect(dp)
                    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    conn.close()
                    tl = ", ".join(t[0] for t in tables)
                    lines.append(f"- {label} ({db})：{len(tables)} 表（{tl}）")
                else:
                    lines.append(f"- {label} ({db})：不存在")
        except Exception:
            lines.append("- 数据库状态：读取失败")
        try:
            dyn = config.load_dynamic_skills()
            dyn_count = dyn.count("name: ") if dyn else 0
            lines.append(f"- 技能：14 工具栏(SKILL.md) + ~{dyn_count} 动态加载")
        except Exception:
            lines.append("- 技能：14 工具栏(SKILL.md)")
        return "\n".join(lines)

    def _prompt_section_harness(self, user_query=""):
        """v4.80/87：操作经验库 harness_notes 补充节（不改动基础系统提示）。

        L1 概览：标题列表常驻（让模型知道有哪些经验）；
        L2 按需：user_query 命中某 note 标题时，展开该 note 完整铁律（不命中只列标题，省 token）。
        基础系统提示锁死，操作经验作为可检索、可版本化、可回滚的 supplemental 状态层。
        文件缺失/损坏时静默跳过，绝不拖垮主程序。
        缓存前缀只取标题（user_query 传空）；命中展开走 `_harness_hits_block`。
        """
        try:
            import harness
            base = harness.harness_section_text(self.cfg, compact=True)
            hits = self._harness_hits_block(user_query)
            if hits:
                base += "\n\n" + hits
            return base
        except Exception:
            return ""

    def _harness_hits_block(self, user_query):
        """本轮用户的话命中了哪些经验。空查询或没有命中时返回空串。"""
        if not user_query:
            return ""
        try:
            import harness
            data = harness.load_harness_notes(self.cfg)
            hits = []
            for e in data.get("entries", []):
                title = e.get("title", "")
                body = e.get("body", "")
                if title and self._harness_hit(title, user_query):
                    hits.append("- %s：%s" % (title, body))
            if not hits:
                return ""
            return "【命中操作经验详情（按需展开）】\n" + "\n".join(hits)
        except Exception:
            return ""

    def _build_tool_overview(self):
        """构建 Agent 模式下的工具能力概览文本。

        从 config.get_all_tools(cfg) 提取每个工具的 name + description 首行，
        格式化为列表，注入到系统提示中，让 LLM 对自己有什么能力有完整认知。
        """
        try:
            tools = config.get_all_tools(self.cfg)
        except Exception as e:
            log.warning("工具概览生成失败: %s", e)
            return "\n\n【工具能力概览】生成失败，请重试。\n"
        if not tools:
            return "\n\n【工具能力概览】暂无可用工具。\n"
        tools = prompt_cache.order_tool_schemas(tools)
        # v4.225（P3 统一意图）：工具路由段从 intent.ROUTE_REGISTRY **自动生成**，
        # 替代此前 agent.py 里手写的「跑代码用 run_python、搜索用 web_search、
        # 生图用 image_gen」那句 —— 以前加新工具要记得手改，忘了模型就不知道有这工具。
        # 现在加工具 = 在 ROUTE_REGISTRY 加一行，本段自动跟着变。
        try:
            import intent as _intent_mod
            base = "\n\n" + _intent_mod._route_hint_text() + "\n"
        except Exception as e:
            log.warning("工具路由段生成失败（不影响工具概览）: %s", e)
            base = ""
        lines = [base.rstrip("\n"), ""]
        for t in tools:
            fn = t.get("function", {}) if isinstance(t, dict) else {}
            name = fn.get("name", "")
            desc = (fn.get("description", "") or "").strip().split("\n")[0][:120]
            if name:
                lines.append(f"- {name}: {desc}")
        return "\n".join(lines) + "\n"

    @staticmethod
    def _skill_btn_style(active):
        if active:
            return (f"QPushButton{{background:{THEME['sidebar_active']};border:none;"
                    f"border-radius:8px;padding:8px 12px;font-size:12px;"
                    f"color:{THEME['user_text']};font-weight:600;text-align:left;}}")
        return (f"QPushButton{{background:rgba(10,10,12,0.05);border:none;"
                f"border-radius:8px;padding:8px 12px;font-size:12px;"
                f"color:{THEME['dim']};text-align:left;}}"
                f"QPushButton:hover{{background:rgba(10,10,12,0.09);color:{THEME['text']};}}")

    def _on_skill_pick(self, skill_id):
        s = self.store.active()
        s.skill = None if s.skill == skill_id else skill_id
        self.store.save()
        self._refresh_skill_buttons()
        self._update_skill_bar()
        sk = self._current_skill()
        # v4.110 旁路埋点：只在「选中」时记一次，取消选中不算一次使用
        if sk:
            try:
                route_log.log_skill(sk.get("name") or skill_id, "manual")
            except Exception:
                pass
        self.status_label.setText(f"已切换技能：{sk['name']}" if sk else "已切换为通用模式")

    def _clear_skill(self):
        s = self.store.active()
        s.skill = None
        self.store.save()
        self._refresh_skill_buttons()
        self._update_skill_bar()
        self.status_label.setText("已切换为通用模式")

    def _refresh_skill_buttons(self):
        cur = self.store.active().skill
        for sid, btn in getattr(self, "skill_buttons", {}).items():
            btn.setStyleSheet(self._skill_btn_style(sid == cur))

    def _update_skill_bar(self):
        bar = getattr(self, "skill_bar", None)
        if bar is None:
            return
        sk = self._current_skill()
        if sk:
            self.skill_name_label.setText(f"当前技能：{sk.get('name', '')}")
            bar.setVisible(True)
        else:
            bar.setVisible(False)

    def _populate_skill_lib(self, layout):
        from theme_qss import label_second
        cats = {}
        order = []
        for sk in self._skills:
            cat = sk.get("category", "其他")
            if cat not in cats:
                cats[cat] = []
                order.append(cat)
            cats[cat].append(sk)
        for cat in order:
            cat_lbl = QLabel(cat)
            cat_lbl.setStyleSheet(
                label_second(color_key="faint", weight="semibold") + "padding-left:4px;margin-top:4px;background:transparent;")
            layout.addWidget(cat_lbl)
            for sk in cats[cat]:
                btn = QPushButton(f'  {sk.get("name", "")}')
                btn.setIcon(_nav_icon_qicon(_skill_icon_name(sk), THEME["dim"], 14))
                btn.setFixedHeight(32)
                btn.setStyleSheet(self._skill_btn_style(False))
                btn.setToolTip(sk.get("desc", ""))
                btn.clicked.connect(lambda _=False, sid=sk["id"]: self._on_skill_pick(sid))
                self.skill_buttons[sk["id"]] = btn
                layout.addWidget(btn)
        layout.addStretch(1)

    # ============ v4.84 技能审核队列（软自进化·人工闸门）============
    def _refresh_skill_review_label(self):
        """刷新托盘「技能审核」菜单项的待审数量徽标。"""
        try:
            import skill_review
            n = skill_review.count_pending(self.cfg)
            tray = getattr(self, "tray_app", None)
            action = getattr(tray, "_skill_review_action", None) if tray else None
            if action is not None:
                action.setText(f"技能审核 ({n})" if n else "技能审核")
        except Exception:
            pass

    def _scan_skill_review(self):
        """启动扫描：有待审核技能则弹系统托盘提示，引导用户去审核。"""
        try:
            import skill_review
            n = skill_review.count_pending(self.cfg)
        except Exception:
            return
        self._refresh_skill_review_label()
        if n > 0:
            try:
                self.tray_app.tray.showMessage(
                    "技能审核",
                    f"有 {n} 个模型自动创建的技能待你审核，右键托盘→「技能审核」查看。",
                    QSystemTrayIcon.Information, 8000)
            except Exception:
                pass

    def _reload_skill_lib(self):
        """审核通过/拒绝后热重载技能库（弹层 + 侧栏按钮）。"""
        try:
            layout = self.skill_inner_layout
            while layout.count():
                item = layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
            self._skills = load_skills()
            self._populate_skill_lib(layout)
            self._refresh_skill_buttons()
        except Exception as e:
            log.warning("重载技能库失败: %s", e)

    def _open_skill_review_dialog(self):
        """弹出技能审核对话框：列出待审核技能，逐条「通过 / 拒绝」。"""
        from theme_qss import label_body, label_micro
        try:
            import skill_review
        except Exception as e:
            QMessageBox.warning(self, "技能审核", f"模块加载失败：{e}")
            return

        pending = skill_review.list_pending(self.cfg)
        dlg = QDialog(self)
        dlg.setWindowTitle("技能审核（模型自动创建·待你通过）")
        dlg.setMinimumWidth(540)
        dlg.setMinimumHeight(380)
        root = QVBoxLayout(dlg)
        if not pending:
            # v4.206.0：走 empty_state 组件（DESIGN.md §12）。**这里是有意的视觉变化**：
            # 原来只有一行居中灰字，现在补上徽章 + 主/副两级文案，与会话空态同一套说法。
            root.addWidget(empty_state(
                "暂无待审核技能",
                hint="模型自动创建的技能会出现在这里，通过后才会正式生效。",
                icon="技能"))
            btn_close = QPushButton("关闭")
            btn_close.setStyleSheet(self._secondary_btn_style())
            btn_close.clicked.connect(dlg.accept)
            root.addWidget(btn_close, alignment=Qt.AlignRight)
            dlg.exec()
            self._refresh_skill_review_label()
            return

        hint = QLabel(f"共 {len(pending)} 个待审核技能。通过后移入正式技能目录并热重载；"
                      f"拒绝则删除。通过后即可在对话中调用。")
        hint.setStyleSheet(label_micro())
        root.addWidget(hint)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        vlay = QVBoxLayout(inner)
        vlay.setSpacing(12)
        for sk in pending:
            box = QFrame()
            box.setStyleSheet(
                f"QFrame{{background:{THEME['elev']};border:1px solid {THEME['border']};"
                f"border-radius:10px;padding:12px;}}")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(8, 8, 8, 8)
            title = QLabel(f"{sk.get('display_name', sk.get('name',''))}   "
                           f"[{sk.get('category','自动生成')}]   {sk.get('created','')}")
            title.setStyleSheet(label_body(weight="semibold"))
            bl.addWidget(title)
            desc = QLabel(sk.get("description", "") or "（无描述）")
            desc.setWordWrap(True)
            desc.setStyleSheet(label_micro())
            bl.addWidget(desc)
            row = QHBoxLayout()
            row.addStretch(1)
            reject_btn = QPushButton("拒绝 ✗")
            reject_btn.setFixedHeight(32)
            reject_btn.setStyleSheet(self._secondary_btn_style())
            approve_btn = QPushButton("通过 ✓")
            approve_btn.setFixedHeight(32)
            approve_btn.setStyleSheet(self._primary_btn_style())
            name = sk.get("name", "")
            reject_btn.clicked.connect(
                lambda _=False, nm=name: self._on_skill_review_decision(nm, False, dlg))
            approve_btn.clicked.connect(
                lambda _=False, nm=name: self._on_skill_review_decision(nm, True, dlg))
            row.addWidget(reject_btn)
            row.addWidget(approve_btn)
            bl.addLayout(row)
            vlay.addWidget(box)
        vlay.addStretch(1)
        scroll.setWidget(inner)
        root.addWidget(scroll, 1)
        close_btn = QPushButton("关闭")
        close_btn.setStyleSheet(self._secondary_btn_style())
        close_btn.clicked.connect(dlg.accept)
        root.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()
        self._refresh_skill_review_label()

    def _on_skill_review_decision(self, name, approve, dlg):
        """处理单条审核决定：通过→移入正式目录+重载；拒绝→删除。"""
        try:
            import skill_review
            if approve:
                msg = skill_review.approve_skill(self.cfg, name)
                self._reload_skill_lib()
            else:
                msg = skill_review.reject_skill(self.cfg, name)
            self.status_label.setText(msg)
            try:
                self.tray_app.tray.showMessage("技能审核", msg, QSystemTrayIcon.Information, 4000)
            except Exception:
                pass
        except Exception as e:
            msg = f"审核操作失败：{e}"
            self.status_label.setText(msg)
        dlg.accept()
        # 刷新列表：还有剩余则重开对话框
        try:
            import skill_review
            if skill_review.count_pending(self.cfg) > 0:
                self._open_skill_review_dialog()
        except Exception:
            pass

    # ============ 模型切换 / 导出 ============
    def _match_model_profile(self):
        """当前三件套匹配到的档位名；返回 (档位名, 是否精确匹配)。

        v4.149.0：两级匹配——① base_url + model **全等**（精确）；
        ② base_url **唯一命中**（宽容，仅用于显示，绝不改配置）。
        为什么要 ②：档位里的 model 名会漂移（例：主配置升到 `agnes-3.0-flash`
        而 `model_profiles["Agnes"].model` 还写着 `agnes-2.5-flash`），此时 ① 失配，
        老代码就会陷入 `for...else` 强制切档；宽容匹配让「显示」回归正确，
        同时把「要不要把档位同步到 3.0」留给用户，不擅自替他决定。
        """
        cfg = self.cfg or {}
        profiles = cfg.get("model_profiles") or {}
        base, model = cfg.get("base_url"), cfg.get("model")
        for n, p in profiles.items():
            p = p or {}
            if p.get("base_url") == base and p.get("model") == model:
                return n, True
        hit = [n for n, p in profiles.items() if (p or {}).get("base_url") == base]
        if len(hit) == 1:
            return hit[0], False
        return "", False

    def _init_settings_model_combo(self):
        """设置弹层档位下拉：填充 + 显示对齐。**任何情况都不写 config.json**。

        v4.149.0 根因修复（大哥反馈「主模型显示智谱」）：
        老实现连的是 `currentTextChanged` + 失配时 `_on_model_change(names[0])`，
        两条路都能在用户零意图下把 base_url/model/api_key 整套换掉并落盘 ——
        实测主模型自 2026-09-06 20:28 起被换成 `glm-4-flash`（智谱）长达 8 天，
        而 Auto 档的界面只显示「Auto · 智能路由」，用户完全看不出来。
        现在：**只显示，不落盘**；真选（`activated`）才走 `_on_model_change(explicit=True)`。
        """
        names = list((self.cfg.get("model_profiles") or {}).keys())
        if not names:
            return
        self.model_combo.blockSignals(True)
        try:
            self.model_combo.clear()
            self.model_combo.addItems(names)
            nm, exact = self._match_model_profile()
            if nm:
                self.model_combo.setCurrentIndex(names.index(nm))
                if not exact:
                    log.info("主模型与档位「%s」仅 base_url 相同（model 有差异）：配置=%s 档位=%s"
                             "—— 按「沿用配置、不动档位」处理",
                             nm, self.cfg.get("model"),
                             ((self.cfg.get("model_profiles") or {}).get(nm) or {}).get("model"))
            else:
                log.warning("主模型未匹配任何档位，保持原样、不自动切换（旧版此处会强制切档并落盘）："
                            "model=%s base_url=%s", self.cfg.get("model"), self.cfg.get("base_url"))
        finally:
            self.model_combo.blockSignals(False)
        # 只认「用户真选」：activated 仅在用户在弹出列表里选定（点击/回车）时发出，
        # 滚轮滑过、键盘上下、程序化 setCurrentIndex 都不会触发它。
        self.model_combo.activated.connect(self._on_model_combo_activated)

    def _on_model_combo_activated(self, idx):
        """设置弹层档位下拉被用户**真选** → 才允许改配置。"""
        try:
            name = self.model_combo.itemText(idx)
        except Exception:
            return
        self._on_model_change(name, explicit=True)

    def _on_model_change(self, name, explicit=False):
        """切换档位三件套（base_url/model/api_key）。

        **只有 explicit=True（用户在设置弹层里真选了）才落盘。** 其余调用（滚轮、
        键盘、程序化 setCurrentIndex、启动对齐）一律忽略并记 WARNING 留审计痕。
        """
        prof = self.cfg.get("model_profiles", {}).get(name)
        if not prof:
            return
        if not explicit:
            log.warning("忽略非用户发起的模型切换（不写盘）：档位=%s", name)
            return
        _prev = (self.cfg.get("base_url"), self.cfg.get("model"))
        self.cfg["base_url"] = prof["base_url"]
        self.cfg["model"] = prof["model"]
        if prof.get("api_key"):
            self.cfg["api_key"] = prof["api_key"]
            self.api_key_edit.setText(self.cfg["api_key"])
        self._save_cfg()
        log.info("用户切换模型档位：%s（model %s → %s；base_url %s → %s）",
                 name, _prev[1], self.cfg["model"], _prev[0], self.cfg["base_url"])
        self.status_label.setText(f"已切换模型：{name}（{prof['model']}）")
        try:
            self._fill_model_combo()      # 让工具栏 Auto/主模型标签同步刷新
        except Exception as e:
            log.debug("刷新模型下拉失败: %s", e)

    def _save_api_key(self):
        key = self.api_key_edit.text().strip()
        self.cfg["api_key"] = key
        self._save_cfg()
        # v4.205.0：保存结果是一次性确认，不需要常驻 —— 走 toast。
        if key:
            toast("API Key 已保存", kind="success")
        else:
            toast("API Key 已清空，发送前请重新填写", kind="warn")

    def _toggle_api_key_visible(self, checked):
        self.api_key_edit.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)
        self.api_key_toggle.setText("◎" if checked else "◉")

    def export_session(self):
        """v4.76：富格式导出当前会话——Markdown / HTML / PDF / Word(.docx)。"""
        session = self.store.active()
        if not session.messages:
            toast("当前会话没有内容可导出", kind="warn")
            return
        default_name = (session.title or "会话").replace("/", "_")
        filters = ("Markdown 文件 (*.md);;HTML 网页 (*.html);;"
                   "PDF 文档 (*.pdf);;Word 文档 (*.docx);;纯文本 (*.txt);;"
                   "Markdown（含完整路径）(*.md);;Word（含完整路径）(*.docx)")  # v4.335.0
        path, sel = QFileDialog.getSaveFileName(self, "导出对话", default_name, filters)
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()
        if not ext:
            mapping = {"Markdown": ".md", "HTML": ".html", "PDF": ".pdf",
                       "Word": ".docx", "纯文本": ".txt"}
            ext = next((v for k, v in mapping.items() if k in (sel or "")), ".md")
            path += ext
        self._export_keep_paths = "含完整路径" in (sel or "")   # v4.335.0：默认打码
        try:
            if ext in (".md", ".txt"):
                self._export_md(session, path)
            elif ext == ".html":
                self._export_html(session, path)
            elif ext == ".pdf":
                self._export_pdf(session, path)
            elif ext == ".docx":
                self._export_docx(session, path)
            # v4.205.0：成功是一次性确认 → toast；文件名进 detail（副标题）。
            toast("会话已导出", kind="success",
                  detail=f"{os.path.basename(path)}（{ext[1:].upper()}）")
        except Exception as e:
            log.error("导出失败: %s", e)
            # 失败要能读完（error 不自动消失、带 ✕），但堆栈不可复制 → 压成一行。
            toast("导出失败", kind="error", detail=_brief_err(e))
        finally:
            self._export_keep_paths = False

    # ============ v4.76：富格式导出 ============
    def _export_css(self):
        """导出 HTML/PDF 共用的内联样式。"""
        return (
            "body{font-family:'Microsoft YaHei','PingFang SC',sans-serif;"
            "max-width:820px;margin:24px auto;padding:0 16px;color:%(text_dark2)s;line-height:1.7;}"
            "h1{font-size:22px;margin-bottom:4px;} .meta{color:#888;font-size:13px;margin:4px 0;}"
            "hr{border:none;border-top:1px solid %(border)s;margin:16px 0;}"
            ".msg{margin:12px 0;} .role{font-size:12px;font-weight:600;color:#888;margin-bottom:4px;}"
            ".bubble{padding:12px 12px;border-radius:10px;white-space:pre-wrap;word-break:break-word;}"
            ".user .bubble{background:%(user_bg)s;} .asst .bubble{background:%(tpl_asst_bubble)s;}"
            ".tool{border:1px solid %(border)s;border-radius:8px;padding:8px 12px;margin:12px 0;"
            "background:%(tpl_tool_bg)s;font-size:13px;}"
            ".tool .role{color:%(tpl_tool_role)s;} .result{color:#666;margin-top:4px;}"
            "pre{background:%(tpl_pre_bg)s;color:%(tpl_pre_text)s;padding:12px;border-radius:6px;"
            "overflow:auto;font-size:12px;white-space:pre-wrap;}"
            "code{background:%(tpl_code_bg)s;padding:4px 4px;border-radius:6px;font-size:12px;}"
            "b{font-weight:600;}"
        ) % THEME

    def _md_to_html(self, text):
        """极简 Markdown→HTML：转义 + 代码块 + 加粗 + 换行；用于 HTML/PDF 导出。"""
        import re as _re
        text = html_mod.escape(text or "")
        out = []
        segs = _re.split(r"```", text)
        for i, seg in enumerate(segs):
            if i % 2 == 1:
                out.append(f"<pre>{seg}</pre>")
            else:
                seg = _re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", seg)
                seg = seg.replace("\n", "<br>")
                out.append(seg)
        return "".join(out)

    def _session_html_body(self, session):
        """生成会话正文的 HTML 片段（不含 <html>/<style> 外壳）。"""
        sk = self._current_skill()
        parts = [f"<h1>{html_mod.escape(session.title or '会话')}</h1>",
                 f"<p class='meta'>导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}</p>"]
        if sk:
            parts.append(f"<p class='meta'>当前技能："
                         f"{html_mod.escape(str(sk.get('name', '')))}</p>")
        if getattr(session, "deliverables", None):
            parts.append("<p class='meta'><b>交付物：</b></p><ul>")
            for d in session.deliverables:
                parts.append(f"<li>{html_mod.escape(str(d.get('name', '')))} → "
                             f"<code>{html_mod.escape(str(d.get('rel', '')))}</code></li>")
            parts.append("</ul>")
        parts.append("<hr>")
        for m in session.messages:
            if m.get("role") == "tool_log":
                parts.append(
                    f"<div class='tool'><div class='role'>工具调用："
                    f"{html_mod.escape(str(m.get('name', '')))}</div>"
                    f"<pre>{html_mod.escape(self._export_safe(m.get('args', '')))}</pre>"
                    f"<div class='result'>→ {html_mod.escape(self._export_safe(m.get('result', '')))}</div></div>")
            elif m.get("role") == "audit_warn":
                # v4.189 批③：自动核验警示（配色走 THEME 派生，不裸写 hex）
                parts.append(
                    f"<div class='tool' style='background:{self.AUDIT_WARN_BG};"
                    f"border-left:3px solid {self.AUDIT_WARN_BORDER};"
                    f"border-radius:8px;padding:8px 12px;margin:6px 0;'>"
                    f"{html_mod.escape(str(m.get('content', '')))}</div>")
            else:
                who = self._export_who(m)   # v4.333.0：不再把非用户消息都署名「助手」
                cls = "user" if m["role"] == "user" else "asst"
                content = m.get("content", "")
                if isinstance(content, list):
                    content = self._extract_text(m)
                parts.append(
                    f"<div class='msg {cls}'><div class='role'>{who}</div>"
                    f"<div class='bubble'>{self._md_to_html(content)}</div></div>")
        return "\n".join(parts)

    def _export_md(self, session, path):
        lines = [f"# {session.title}", "",
                 f"> 导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}", ""]
        sk = self._current_skill()
        if sk:
            lines.append(f"> 当前技能：{sk.get('name', '')}\n")
        if getattr(session, "deliverables", None):
            lines.append("> **交付物：**")
            for d in session.deliverables:
                lines.append(f"> - {d.get('name', '')} → `{d.get('rel', '')}`")
            lines.append("")
        lines.append("---")
        for m in session.messages:
            if m.get("role") == "tool_log":
                lines.append(
                    f"**工具调用：{m.get('name', '')}**\n\n"
                    f"```\n{self._export_safe(m.get('args', ''))}\n```\n\n"
                    f"→ {self._export_safe(m.get('result', ''))}\n")
            elif m.get("role") == "audit_warn":
                # v4.189 批③：自动核验警示
                lines.append(f"> ⚠️ {m.get('content', '')}\n")
            else:
                who = self._export_who(m)   # v4.333.0
                content = m.get("content", "")
                if isinstance(content, list):
                    content = self._extract_text(m)
                lines.append(f"**{who}**：\n\n{content}\n")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    def _export_html(self, session, path):
        body = self._session_html_body(session)
        html = (f"<!DOCTYPE html><html lang='zh-CN'><head>"
                f"<meta charset='utf-8'><title>"
                f"{html_mod.escape(session.title or '会话')}</title>"
                f"<style>{self._export_css()}</style></head>"
                f"<body>{body}</body></html>")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)

    def _export_pdf(self, session, path):
        from PySide6.QtPrintSupport import QPrinter
        from PySide6.QtGui import QTextDocument, QPageSize
        body = self._session_html_body(session)
        styled = (f"<html><head><meta charset='utf-8'>"
                  f"<style>{self._export_css()}</style></head><body>{body}</body></html>")
        printer = QPrinter()
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(path)
        printer.setPageSize(QPageSize.A4)
        doc = QTextDocument()
        doc.setHtml(styled)
        doc.print_(printer)

    def _export_docx(self, session, path):
        from docx import Document
        doc = Document()
        doc.add_heading(session.title or "会话", level=1)
        doc.add_paragraph(f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
        sk = self._current_skill()
        if sk:
            doc.add_paragraph(f"当前技能：{sk.get('name', '')}")
        for m in session.messages:
            if m.get("role") == "tool_log":
                p = doc.add_paragraph()
                p.add_run(f"工具调用：{m.get('name', '')}").bold = True
                doc.add_paragraph(self._export_safe(m.get('args', ''))).style = "No Spacing"
                doc.add_paragraph(f"→ {self._export_safe(m.get('result', ''))}")
            elif m.get("role") == "audit_warn":
                # v4.189 批③：自动核验警示
                p = doc.add_paragraph()
                p.add_run("⚠️ " + str(m.get("content", ""))).italic = True
            else:
                who = self._export_who(m)   # v4.333.0
                p = doc.add_paragraph()
                p.add_run(f"{who}：").bold = True
                content = m.get("content", "")
                if isinstance(content, list):
                    content = self._extract_text(m)
                doc.add_paragraph(str(content))
        doc.save(path)

    # ============ 发送流程 ============
    def send_user_prompt(self, text, force_agent=False):
        """工作流模板调用：把一段文本当作用户输入发到当前会话。

        force_agent=True 时临时启用 Agent 模式（多工具执行），发完即恢复，
        不影响全局 agent_mode 设置。复用 send() 的全部路由与渲染逻辑。
        """
        text = (text or "").strip()
        if not text:
            return
        if not self.cfg.get("api_key"):
            self.status_label.setText("还没填 API Key，请在设置中输入后回车")
            return
        if self._busy:
            self.status_label.setText("上一条还在处理，稍等…")
            return
        if force_agent:
            prev = self.agent_mode
            self.agent_mode = True
            try:
                self.input_box.setPlainText(text)
                self.send()
            finally:
                self.agent_mode = prev
        else:
            self.input_box.setPlainText(text)
            self.send()

    def _on_input_changed(self):
        if not self._busy:
            raw = self.input_box.toPlainText().strip()
            has_text = bool(raw)
            has_images = bool(self.input_box.get_images())
            self.send_btn.setEnabled(has_text or has_images)
            # v4.291.0：发之前就让用户知道「这条会当普通回答还是执行任务」。
            try:
                will_task = bool(self.agent_mode) or (
                    has_text and bool(self._message_needs_agent(raw)))
                set_route_badge(self, "task" if will_task else "chat",
                                preview=has_text)
            except Exception:
                pass

    def send(self):
        # v4.102 fix7：_busy 检查提到最前——上一条任务未结束时，直接提示并保留输入，
        # 不做图片压缩/文件解析等无效工作（之前压缩日志写了消息却被丢弃，用户以为卡死）。
        # v4.291.0：长任务期间不再一句「稍候」把消息吞掉 —— 先交给排队/补充条接管。
        if self._busy and self._handle_busy_send():
            return
        if self._busy:
            self.status_label.setText("上一条还在处理，请稍候再发（本条已保留在输入框）")
            return
        # v4.129：发消息前同步一次项目上下文（会话标题可能刚被自动重命名过）
        self._sync_product_context()
        text = self.input_box.toPlainText().strip()
        # Strip image placeholder markers from text
        text = re.sub(r"\[\u56fe\u7247\u5df2\u7c98\u8d34 \d+\]", "", text).strip()
        # v4.102 hotfix：把 [文件: incoming/xxx.png] / [file: ...] 这类文件标记也解析成
        # 真实的 image_url content parts，避免附件只以纯文本路径发给模型、导致「看图」失效。
        clean_text, file_image_parts = _extract_file_image_parts(text, APP_DIR)
        images = self.input_box.get_images()
        has_images = bool(images or file_image_parts)
        if not clean_text and not has_images:
            return
        # v4.107：导演指令拦截——主对话框输入「改第3镜关键帧 / 主角换发型 / 合成成片 /
        # 导演台进度」等，不进主控 Agent、不写主会话（与主对话模块零交集）。
        # 改为在聊天区渲染一条引导，提示去导演台底部「导演对话」条下指令。
        if clean_text and self._is_director_command(clean_text):
            self.input_box.clear()
            self._render_director_redirect(clean_text)
            return
        if not self.cfg["api_key"]:
            self.status_label.setText("还没填 API Key，请在设置中输入后回车")
            return

        # v4.101：发出新消息即隐藏「继续上次任务」入口（若本消息开启新 Agent 任务，
        # _agent_run 会清理旧暂停检查点；普通消息则直接让入口消失）
        try:
            self.resume_agent_btn.setVisible(False)
        except Exception:
            pass

        session = self.store.active()
        edit_idx = getattr(self, "_edit_target_idx", None)
        if edit_idx is not None:
            # v4.75 改写问题模式：替换目标 user 消息内容并丢弃其后所有消息（重开分支）
            self._edit_target_idx = None
            if has_images:
                content = [{"type": "text", "text": clean_text}]
                total_orig = 0; total_final = 0
                for img_path in images:
                    comp = _compress_image_for_api(img_path)
                    if comp:
                        url, mime, orig_kb, final_kb, _ = comp
                        content.append({"type": "image_url", "image_url": {"url": url}})
                        total_orig += orig_kb; total_final += final_kb
                    else:
                        try:
                            import base64
                            with open(img_path, "rb") as f:
                                b64 = base64.b64encode(f.read()).decode()
                            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
                        except Exception as e:
                            content.append({"type": "text", "text": f"\n[图片加载失败: {e}]"})
                content.extend(file_image_parts)
                if total_orig > total_final > 0:
                    _vision_debug(f"send(edit): 图片压缩 {total_orig}KB→{total_final}KB ({len(images)}张)")
                session.messages[edit_idx]["content"] = content
                self.input_box.clear_images()
            else:
                session.messages[edit_idx]["content"] = clean_text
            del session.messages[edit_idx + 1:]
            self._track_context("user", session.messages[edit_idx]["content"])
            self.store.save()
            self.input_box.clear()
            self._rendered_msg_count = 0
            self._render_messages(follow_nav=True)
        elif has_images:
            content = [{"type": "text", "text": clean_text}]
            total_orig = 0; total_final = 0
            for img_path in images:
                # v4.102 fix4：先走 _compress_image_for_api（缩放+JPEG），
                # 避免真实截图多张发图时 payload 超 DeepSeek 视觉模型限制。
                comp = _compress_image_for_api(img_path)
                if comp:
                    url, mime, orig_kb, final_kb, _ = comp
                    content.append({"type": "image_url", "image_url": {"url": url}})
                    total_orig += orig_kb; total_final += final_kb
                else:
                    # 压缩失败回退直接读（保证不阻断发送）
                    try:
                        import base64
                        with open(img_path, "rb") as f:
                            b64 = base64.b64encode(f.read()).decode()
                        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
                    except Exception as e:
                        content.append({"type": "text", "text": f"\n[图片加载失败: {e}]"})
            content.extend(file_image_parts)
            if total_orig > total_final > 0:
                _vision_debug(f"send: 图片压缩 {total_orig}KB→{total_final}KB ({len(images)}张)")
            session.messages.append({"role": "user", "content": content})
            self._track_context("user", content)
            self.input_box.clear_images()
        else:
            session.messages.append({"role": "user", "content": clean_text})
            self._track_context("user", clean_text)

        if session.title in ("", "???", "新会话"):
            # 自动用首条消息命名（方便按项目名查找）
            seed = clean_text or ""
            if not seed and session.messages:
                last = session.messages[-1].get("content", "")
                if isinstance(last, list):
                    seed = "".join(p.get("text", "") for p in last if isinstance(p, dict))
                elif isinstance(last, str):
                    seed = last
            seed = seed.strip().replace("\n", " ")
            if seed:
                session.title = seed[:20] + ("…" if len(seed) > 20 else "")
                self._refresh_session_combo()

        # 记录本会话最初目标（首条 user 消息原话），用于长对话中防止模型「中途忘了要干什么」
        if not session.goal:
            seed = (clean_text or "").strip()
            if not seed and session.messages:
                last = session.messages[-1].get("content", "")
                if isinstance(last, list):
                    seed = "".join(p.get("text", "") for p in last if isinstance(p, dict))
                elif isinstance(last, str):
                    seed = last
                seed = seed.strip()
            session.goal = seed

        self.store.save()
        self.input_box.clear()
        self._render_messages(follow_nav=True)

        # 自动路由：默认是普通对话模式，但"搜索→写文件→数据分析"这类多步任务
        # 普通模式根本干不了（没工具、一次性回答）。检测到执行意图时自动走 Agent 真正执行。
        # v4.56 新增：纯"列方向/选题/盘点"型需求不联网不走 Agent——直接 LLM 裸出，避免
        # 「给我列几个方向」被误判为「去搜实时榜单」导致调一堆无意义搜索。
        # v4.102 hotfix：含图片附件/贴图的消息优先走普通对话 + 视觉模型，不进 Agent 空转调工具。
        use_agent = (self.agent_mode or self._message_needs_agent(clean_text)) and not has_images
        # 只聊天 = permission_mode discuss：关键词也不再自动进 Agent（引擎本来就会拒工具）。
        if getattr(self, "permission_mode", "") == "discuss":
            use_agent = False
        # v4.61：纯咨询 / 问意见类（如「给点自媒体平台方面的意见」）——即使开了 Agent 执行模式，
        # 也降级为普通对话直答，不进 Agent。否则 content-gap-analysis 等技能的「Stop and ask」
        # 会让模型反复追问、刷出十几个问问题气泡。
        advice_only = self._message_is_advice_only(clean_text)
        if use_agent and advice_only:
            use_agent = False
        topic_only = self._message_is_topic_only(clean_text)
        # v4.57：纯陈述 / 感慨（如「现在好多平台反应太严了」）即使 agent_mode 开着也走普通对话，
        # 不进 Agent 空转搜、不刷空气泡
        statement_only = self._message_is_statement_only(clean_text)
        if use_agent and not statement_only:
            self._busy = True
            # v4.291.0：本轮盖章 + 任务卡先立起来，过程消息不再平铺成气泡。
            self._start_task_round(session, clean_text)
            set_route_badge(self, "task", auto=not self.agent_mode)
            self.send_btn.setEnabled(False)
            self._busy_timeout.start(120000)
            self.status_label.setText(
                "Agent 启动…" if self.agent_mode
                else "Agent 启动…（检测到需要执行操作，已自动切换）")
            try:
                self._agent_run()
            except Exception as e:
                log.error("Agent 启动失败: %s", e)
                self._reset_busy()
                # v4.291.0：worker 没起来就不会有 _on_agent_done，任务卡别永远停在「进行中」
                self._end_task_round(session=session, ok=False, reason="启动失败")
                self.status_label.setText(f"Agent 出错: {e}")
                self._on_input_changed()
        elif statement_only:
            # v4.57：纯陈述 / 感慨 → 普通对话（LLM 直接回应），不进 Agent、不联网搜
            self._busy = True
            self.send_btn.setEnabled(False)
            self._busy_timeout.start(120000)
            self.status_label.setText("（日常闲聊）")
            self._start_stream(clean_text, None)
        elif advice_only:
            # v4.61：纯咨询 / 问意见 → 普通对话（LLM 直接给建议），不进 Agent、不联网搜、不刷屏
            self._busy = True
            self.send_btn.setEnabled(False)
            self._busy_timeout.start(120000)
            self.status_label.setText("（给建议中…）")
            self._start_stream(clean_text, None)
        elif has_images:
            self._start_stream(clean_text, None)
        elif topic_only:
            # v4.56: 纯选题/盘点型需求 → 跳过联网搜，直接 LLM 裸出
            self._busy = True
            self.send_btn.setEnabled(False)
            self._busy_timeout.start(120000)
            self.status_label.setText("选题生成中…（用 AI 常识列方向）")
            self._start_stream(clean_text, None)
        elif self.cfg.get("search_enabled", True) and self._needs_web_search(clean_text):
            # v4.169.0（审查 P0-1）：这里原本是 `elif self.cfg.get("search_enabled", True):`
            # —— 只要没进 Agent、也没命中前几个特判，**一律联网搜索**。
            # 于是「你好」「解释一下闭包」「为什么会自动搜索？」这类既非执行、
            # 也非检索的消息，都会被 UI 直接发起网络搜索，看起来就像"没下命令却自己干活"。
            # 改法：search_enabled 的语义从「默认搜」改为「**允许**搜」，
            # 是否真搜由 _needs_web_search() 按明确检索意图决定。
            self._busy = True
            self.send_btn.setEnabled(False)
            self._busy_timeout.start(120000)
            self.status_label.setText("搜索中…")
            self._do_search(clean_text)
        else:
            self._start_stream(clean_text, None)

    # v4.169.0：联网搜索的触发词表（P0-1）。
    # 设计取向：**宁可少搜**。漏搜的代价是模型用已有知识回答（用户再加一句"搜一下"即可），
    # 误搜的代价是"没下命令却联网"——正是本次要治的病。
    _SEARCH_VERB_KW = (
        "搜一下", "搜下", "搜搜", "搜索", "搜一搜", "查一下", "查下", "查查", "查询",
        "检索", "帮我查", "帮我搜", "帮我找", "上网查", "上网搜", "查一查", "搜个",
    )
    _SEARCH_TIME_KW = ("最新", "实时", "今天", "今日", "昨天", "现在", "当前", "最近", "刚刚")
    _SEARCH_FACT_KW = (
        "新闻", "价格", "股价", "汇率", "天气", "赛程", "比分", "热搜", "榜单", "排行",
        "政策", "进展", "动态", "行情", "多少钱", "发布", "上线", "更新", "多少钱",
    )
    # 单独出现就足以说明"要外部实时信息"的词（不依赖时效词搭配）
    _SEARCH_STRONG_FACT_KW = (
        "股价", "汇率", "天气", "赛程", "比分", "热搜", "榜单", "行情", "多少钱", "价格",
    )

    def _needs_web_search(self, text):
        """普通对话兜底前，判断这条消息**是否真的需要联网**。

        三档：
          ① 明确检索动词（搜一下 / 查一下 / 帮我查）→ 要搜；
          ② 强外部事实词（股价 / 汇率 / 天气 / 价格 / 热搜 …）→ 要搜；
          ③ 时效词 + 事实词同现（"最新的 AI 新闻"）→ 要搜。
        其余一律不搜，交给普通对话直答。
        """
        if not text:
            return False
        # 先过统一判据：讨论/评价/否定句一律不联网。
        # 否则「为什么会自动搜索？」会因为含「搜索」二字被判成检索意图 —— 实测踩到。
        try:
            import intent_guard as _ig
            if _ig.is_non_action_message(text):
                return False
        except Exception:
            pass
        t = text.lower()
        if any(k in t for k in self._SEARCH_VERB_KW):
            return True
        if any(k in t for k in self._SEARCH_STRONG_FACT_KW):
            return True
        if (any(k in t for k in self._SEARCH_TIME_KW)
                and any(k in t for k in self._SEARCH_FACT_KW)):
            return True
        return False
    def _do_search(self, text):
        chain = search_mod.provider_chain(self.cfg.get("search_provider", "auto"))
        self._search_text = text
        self._search_acc = []
        self._search_step(text, chain, 0)

    def _search_step(self, text, chain, idx):
        if idx >= len(chain):
            ctx = search_mod.format_context(self._search_acc) if self._search_acc else None
            self._start_stream(text, ctx)
            return
        provider = chain[idx]
        url = search_mod.search_url(provider, text, self.cfg.get("search_top_k", 5))
        req = QNetworkRequest(QUrl(url))
        req.setHeader(QNetworkRequest.UserAgentHeader,
                      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
        reply = self.search_manager.get(req)
        reply.finished.connect(lambda r=reply, t=text, c=chain, i=idx:
                               self._on_search_done(r, t, c, i))

    def _on_search_done(self, reply, text, chain, idx):
        provider = chain[idx]
        raw = bytes(reply.readAll()).decode("utf-8", "ignore")
        reply.deleteLater()
        results = search_mod.parse_search(raw, provider, self.cfg.get("search_top_k", 5))
        if results:
            self._search_acc.extend(results)
        if self._search_acc or idx == len(chain) - 1:
            ctx = search_mod.format_context(self._search_acc) if self._search_acc else None
            self._start_stream(text, ctx)
        else:
            self.status_label.setText(f"搜索中…（{chain[idx+1]}）")
            self._search_step(text, chain, idx + 1)

    # ============ Agent 模式 ============
    def _agent_run(self, resume=False, resume_task_id=None, bound_sid=None):
        # v4.101：开启新任务前，清理本会话残留的「已暂停」Agent 检查点（用户放弃旧任务、开启新任务）
        if not resume:
            self._cleanup_paused_agent_checkpoints()
        # v4.289.2：新任务启动前先请求旧 worker 收手；即使旧线程尚未退出，
        # 后续信号也会因身份不匹配被丢弃，不会串写本节新会话。
        _prev = getattr(self, "_agent_worker", None)
        if _prev is not None:
            try:
                if _prev.isRunning():
                    _prev.request_stop()
            except Exception:
                pass
        self._agent_active = True  # 本次实际走 Agent 管线，提示词按 Agent 模式构建
        session = self.store.active()
        self._streaming = False
        self._streaming_text = ""
        stable, dynamic = self._split_system_prompt()
        # v4.102 图像输入链路：agent 任务若带图（含 image_url）或命中工具意图，路由会
        # 升级到视觉模型（deepseek-flash）。预判路由结果是否视觉，是则
        # 保留图像 content，让 AgentWorker 真正"看图"干活；非视觉仍归一化纯文本。
        _msgs = [m for m in session.messages if isinstance(m, dict)]
        _ti = self._needs_tool_intent(_msgs)
        _has_img = any(
            isinstance(m.get("content"), list)
            and any(isinstance(p, dict) and p.get("type") == "image_url"
                    for p in m["content"])
            for m in _msgs
        )
        _, _m, _ = self._route_model(_msgs, force_complex=(_ti or _has_img),
                                     reason="agent_worker")
        _vision_ok = _model_supports_vision(_m)
        # 统一走 _sanitize_msg_for_api——滤掉 tool/tool_log/None；视觉模型保留多模态
        # list（含图像），非视觉归一化为纯文本（list 原样发接口会 400）。
        # v4.125 N-01：Agent 管线历史走保真压缩（_build_api_history）——
        # 保留 tool_calls+tool 配对，续跑/继续时模型看得见工具调用记录，不再失忆重干。
        # v4.297.0：自动化专属会话（auto_{id}）几百条 tool / tool_log / 空气泡
        # 只增不减，每轮整份回灌会把单任务 token 堆到熔断（804168/800000）。
        # 定时任务每轮都是一张新任务单，这里改成薄的投喂视图：上一轮最终答复
        # + 本轮指令。落盘的完整执行记录一条不删，随时可回放。
        # 双保险：既要 _auto_task_active 在跑，也要 sid 确实是专属会话前缀，
        # 免得标志位残留时把普通聊天历史一起砍了。裁剪失败/无本轮指令一律
        # fail-open 回退原历史，绝不因为优化把任务弄丢。
        _auto_t = getattr(self, "_auto_task_active", None)
        _hist_src = session.messages
        if _auto_t is not None and str(getattr(session, "sid", "") or "").startswith(
                automation.SESSION_SID_PREFIX):
            try:
                _thin = automation.history_for_agent(_hist_src, self._AUTO_TASK_PREFIX)
                if _thin:
                    _hist_src = _thin
            except Exception:
                pass
        hist = _build_api_history(_hist_src, vision_ok=_vision_ok,
                                  max_history=self.cfg["max_history"],
                                  char_budget=self.cfg.get("history_char_budget", 0),
                                  msg_budget=self.cfg.get("msg_budget"))
        messages = prompt_cache.prefix_messages(stable, hist)

        all_tools = config.get_all_tools(self.cfg)
        # v4.215.0：自动化任务的独立工具权限（外部审核 P1）—— 无人值守触发时
        # 默认受限工具集（无 EXEC/EXTERNAL/硬确认项，不会卡确认框、不会被
        # session_trusted 静默放行越权）；任务 full_tools=True 才放开全部。
        if _auto_t is not None and not _auto_t.get("full_tools"):
            all_tools = automation.filter_tools_safe(all_tools, _auto_t)
        # 可观测性：Agent 整轮任务——一次登记覆盖整轮，不按工具调用刷屏
        try:
            self._task_agent = task_status.begin("agent", "Agent 任务")
            task_status.progress(self._task_agent, "规划中")
        except Exception:
            self._task_agent = ""
        _bound = bound_sid
        if not _bound and _auto_t is not None:
            _tid = str(_auto_t.get("id") or "").strip()
            if _tid:
                _bound = automation.SESSION_SID_PREFIX + _tid
        w = AgentWorker(self, messages, all_tools, config.mcp_clients,
                        task_id=resume_task_id, resume=resume,
                        explicit_intent=self._last_user_intent_is_action(),
                        bound_sid=_bound, cache_context=dynamic)
        # v4.289.2：所有信号都捕获本次 worker 身份，不再由槽函数反查
        # 可变的 self._agent_worker。超时后新任务覆盖引用时，旧 worker 的迟到
        # 信号（日志/流式/完成）会被识别为非当前任务并丢弃，不再串写新会话。
        self._agent_worker = w
        w.status.connect(lambda s, _w=w: (
            self.status_label.setText(s) if _worker_event_is_current(self, _w) else None))
        w.status.connect(lambda s, _w=w: (
            self._agent_task_progress(s) if _worker_event_is_current(self, _w) else None))
        w.render.connect(lambda _w=w: (
            self._render_throttled() if _worker_event_is_current(self, _w) else None))
        w.tool_log.connect(lambda entry, _w=w: self._on_tool_log(entry, _w))
        w.tool_started.connect(lambda data, _w=w: self._on_tool_started(data, _w))
        w.tool_finished.connect(lambda data, _w=w: self._on_tool_finished(data, _w))
        w.deliverable_added.connect(
            lambda rel, kind, name, _w=w: self._on_deliverable_added(rel, kind, name, _w))
        w.plan_update.connect(lambda items, _w=w: (  # v4.331.0：任务清单
            self._on_plan_update(items) if _worker_event_is_current(self, _w) else None))
        w.confirm_action.connect(
            lambda title, detail, _w=w: self._on_confirm_action(title, detail, _w))
        w.schedule_reminder.connect(
            lambda d, m, r, _w=w: (
                self._on_schedule_reminder(d, m, r)
                if _worker_event_is_current(self, _w) else None))
        w.stream_begin.connect(lambda _w=w: self._on_stream_begin(_w))
        w.stream_chunk.connect(lambda text, _w=w: self._on_stream_chunk(text, _w))
        w.stream_commit.connect(lambda text, _w=w: self._on_stream_commit(text, _w))
        w.done.connect(lambda _w=w: self._on_agent_done(_w))
        w.started.connect(lambda _w=w: (
            self.stop_btn.setVisible(True) if _worker_event_is_current(self, _w) else None))
        w.finished.connect(lambda _w=w: (
            self.stop_btn.setVisible(False) if _worker_event_is_current(self, _w) else None))
        w.start()

    def _is_current_agent_worker(self, worker=None):
        """事件所属 worker 是否仍是当前任务；None 保持老测试/老调用口径。"""
        return _worker_event_is_current(self, worker)

    def _on_tool_log(self, entry, worker=None):
        if not _worker_event_is_current(self, worker):
            return
        # v4.108 M-22：tool_log 的 args/result 截断存储——web_search/read_file 等
        # 全文可达数 KB，全量入库导致 sessions.json 无限膨胀（实测 1.3MB+），
        # 每次落盘/加载都拖慢。保留前段 + 省略号即可回溯工具干了什么。
        def _clip(s, n=500):
            s = str(s or "")
            return s if len(s) <= n else s[:n] + "…(截断)"
        rec = stamp_task_message(self, {
            "role": "tool_log",
            "name": entry.get("name", ""),
            "args": _clip(entry.get("args", ""), 300),
            "result": _clip(entry.get("result", ""), 500),
        }, "tool")
        # v4.195 批⑨：把证据编号一并落库。
        #
        # 这一步是根治的关键接口：result 被裁到 500 后，**任何依赖它的回验都只能
        # 看到冰山一角**（批⑤/⑦ 之所以要绕道去读 args 的 offset/limit 才能判
        # 「读完没有」，根因就在这里）。现在补上 evidence_id —>
        # 后续回验改走 Evidence Registry 取完整原文，不再受 500 字符限制。
        #
        # 保守起见 result 字段**保持原样**：既有的批③/④/⑤/⑦/⑧ 都读它，
        # 一动就会全量回归红。新增字段不动旧字段 = 零回归。
        _eid = entry.get("evidence_id")
        if _eid:
            rec["evidence_id"] = int(_eid)
            rec["evidence_ok"] = bool(entry.get("evidence_ok", True))
        self._agent_write_session(worker).messages.append(rec)
        self._save_throttled()  # v4.58：批量保存，避免每个工具一次磁盘 IO
        self._render_throttled()  # v4.58：节流渲染，避免信号洪水

    def _agent_write_session(self, worker=None):
        """本轮 Agent 的写入目标。启动时钉住的会话优先于后来被切走的 active()。"""
        w = worker or getattr(self, "_agent_worker", None)
        bound = getattr(w, "_bound_sid", None) if w is not None else None
        if bound:
            sess = automation.bound_session(getattr(self, "store", None), bound)
            if sess is not None:
                return sess
        return self.store.active()

    _TOOL_NAME_MAP = {
        "web_search": "联网搜索", "read_file": "读取文件", "write_file": "写入文件",
        "run_command": "执行命令", "run_python": "执行Python", "image_gen": "生成图片",
        "delete_file": "删除文件", "list_dir": "列目录", "rag_index": "索引文档",
        "rag_search": "知识库搜索", "screenshot": "截图",
        "browser_open": "浏览器打开", "browser_click": "浏览器点击",
        "browser_fill": "浏览器填表", "browser_read": "浏览器读文本",
        "remember": "写入长期记忆",
    }

    def _tool_card_html(self, ui_seq, display_name, args_preview="", done=False,
                        result_preview=""):
        """v4.108 M-25：统一生成 live 工具卡 HTML（running/done 两态共用）。
        v4.291.0：名称/参数/结果在这里**统一** HTML 转义——调用方一律传原文，
        否则工具返回的 <script>/超长文本会撑坏聊天页 DOM。"""
        display_name = html_mod.escape(str(display_name or ""))
        args_preview = html_mod.escape(str(args_preview or ""))
        result_preview = html_mod.escape(str(result_preview or ""))
        if done:
            return (
                f'<div class="tool-card" id="live-tool-{ui_seq}" '
                f'style="margin-left: 20px;">'
                f'<span class="tool-dot done"></span>'
                f'<span class="tool-name">{display_name} ✓</span>'
                f'<span class="tool-result">{result_preview}</span>'
                f'</div>'
            )
        return (
            f'<div class="tool-card" id="live-tool-{ui_seq}">'
            f'<span class="tool-dot running"></span>'
            f'<span class="tool-name">{display_name}</span>'
            f'<span class="tool-args">{args_preview}</span>'
            f'</div>'
        )

    def _on_tool_started(self, data, worker=None):
        if not _worker_event_is_current(self, worker):
            return
        name = data.get("name", "")
        args = data.get("args", {})
        agent_index = data.get("index", 0)

        display_name = self._TOOL_NAME_MAP.get(name, name)
        args_preview = ""
        if isinstance(args, dict):
            vals = [str(v) for v in args.values() if v]
            if vals:
                args_preview = vals[0][:30]
        # v4.291.0：任务卡头部同步「正在做什么」，不只靠状态栏一行小字
        set_task_phase(self, "正在 " + display_name, display_name)
        # v4.108 M-25：UI 自管唯一 DOM id（agent index 只做 started↔finished 配对键）
        self._live_seq += 1
        ui_seq = self._live_seq
        self._live_tools[agent_index] = {
            "ui_seq": ui_seq, "name": name, "display_name": display_name,
            "args_preview": args_preview, "args": args, "status": "running",
            "result": "",
        }
        self._tool_progress_note(display_name, running=True)
        if self._show_tool_details() and getattr(self, "chat_view", None) is not None:
            self.chat_view.append(
                self._tool_card_html(ui_seq, display_name, args_preview))

    def _on_confirm_action(self, title, detail, worker=None):
        w = worker or self._agent_worker
        if not _worker_event_is_current(self, w):
            # 旧任务不能弹新任务的确认框；直接拒绝并唤醒它退出。
            try:
                w._confirm_val = False
                w._confirm_event.set()
            except Exception:
                pass
            return
        # v4.169.0：硬确认档（装/建技能、删数据）会带 _confirm_force，
        # 此时**即使本会话已全部信任也必须弹窗** —— 否则那道 always_confirm 白设。
        if (self.permission_engine.session_trusted
                and not getattr(w, "_confirm_force", False)):
            w._confirm_val = True
            w._confirm_event.set()
            return
        dlg = ConfirmDialog(self)
        _force = bool(getattr(w, "_confirm_force", False))
        plain_title, plain_detail = ui_focus.confirm_copy(title, detail, force=_force)
        dlg.set_batch(plain_title, [(plain_title, plain_detail)])
        dlg.set_force(_force)
        dlg.exec()
        w._confirm_val = dlg.result()
        if dlg.trusted():
            self.permission_engine.set_session_trusted()
            self.session_trusted = True
            self._sync_trust_badge()
        w._confirm_event.set()
        self._clear_ghost()

    def _on_stream_begin(self, worker=None):
        if not _worker_event_is_current(self, worker):
            return
        self._streaming = True
        self._streaming_text = ""
        self._render_throttled()

    def _on_stream_chunk(self, text, worker=None):
        if not _worker_event_is_current(self, worker):
            return
        self._streaming_text = text
        self._render_throttled()  # v4.58：节流渲染，~200 chunk → ~20 次 setHtml

    def _track_context(self, role, content, sid=None):
        """轻量同步消息到上下文管理器（模块4），不侵入 Session 本身。"""
        try:
            if not self.cfg.get("context_enabled", True):
                return
            if isinstance(content, list):
                content = "".join(
                    p.get("text", "") for p in content
                    if isinstance(p, dict) and p.get("type") == "text")
            if not isinstance(content, str):
                return
            from context_manager import get_context_manager
            sid = sid or (self.store.active_sid if self.store else None)
            get_context_manager(sid).add_message(role, content)
        except Exception:
            pass

    def _on_stream_commit(self, text, worker=None):
        if not _worker_event_is_current(self, worker):
            return
        self._streaming = False
        _target = self._agent_write_session(worker)
        msgs = _target.messages
        # v4.291.0：任务轮里把「\n\n 开头的系统通知 / 机器小结 / 任务图未完整
        # 前缀」从正式回答里剥出来，收进折叠执行记录；普通对话完全不走这条。
        if getattr(self, "_active_task_id", ""):
            notice, body = split_leading_notice(text)
        else:
            notice, body = "", text
        prev = msgs[-1].get("content") if msgs else None
        # v4.60o：末条防重——渲染竞态或循环重提同一句时，避免重复气泡
        if (msgs and msgs[-1].get("role") == "assistant"
                and (prev == text or (notice and prev == notice)
                     or (body and prev == body))):
            self.chat_view.end_stream()  # v4.104 fix：先清流式残留再重渲染
            self._render_throttled()
            self._speak(text)
            return
        if notice:
            msgs.append(stamp_task_message(self,
                {"role": "assistant", "content": notice,
                 "log_kind": "notice"}, "notice"))
        if body:
            msgs.append(stamp_task_message(self,
                {"role": "assistant", "content": body}))
        self._track_context("assistant", text, sid=getattr(_target, "sid", None))
        self._save_throttled()  # v4.58：批量保存
        # v4.108 M-25：不再强制全量重建（旧 v4.96 方案）——jsRenderAll 会清空 DOM，
        # 把只活在 DOM 里的 live 工具卡（running/done）一并抹掉，随后 replace_live
        # 找不到目标静默丢弃。增量渲染计数不变 → 只 append 本句 + end_stream 清流式
        # 残留（v4.104 增量路径已覆盖清理），工具卡 DOM 原样保留。
        self._render_throttled()  # v4.58：节流渲染
        self._speak(text)

    def _request_agent_stop(self):
        if self._agent_worker and self._agent_worker.isRunning():
            self._agent_worker.request_stop()
            self.status_label.setText("⏹ 正在停止 Agent…（当前工具完成后生效）")
            self.stop_btn.setEnabled(False)

    def _agent_task_progress(self, s):
        """把 Agent 阶段文本同步到任务状态条（同一条任务持续更新，不刷屏）。"""
        try:
            if getattr(self, "_task_agent", ""):
                task_status.progress(self._task_agent, str(s)[:80])
        except Exception:
            pass

    def _on_agent_done(self, worker=None):
        if not _worker_event_is_current(self, worker):
            getattr(self, "_park_stale_staged_memory", lambda _w: False)(worker)  # v4.335.0：过期任务的记忆转待确认
            return
        self._agent_active = False
        self._reset_busy()
        self._auto_task_active = None   # v4.215.0：自动化受限工具标记随轮次收口
        # v4.290.0（P0 串台修复）：自动化任务跑完后把活动会话还给用户。
        self._restore_session_after_automation()
        self.stop_btn.setVisible(False)
        self.stop_btn.setEnabled(True)
        self.resume_agent_btn.setVisible(False)
        w = worker or self._agent_worker
        stopped = getattr(w, "stopped_by_user", False)
        # 可观测性：Agent 整轮收口。用户暂停与可续的自动停止（超时/熔断/步数耗尽）
        # 都记「失败 + 可重试」，因为确实没跑完；其余视为完成。
        try:
            _tid = getattr(self, "_task_agent", "")
            if _tid:
                _resumable = bool(stopped or getattr(w, "_resumable_stop", False))
                if _resumable:
                    task_status.fail(_tid, "已暂停（可点「继续上次任务」接着干）",
                                     retryable=True)
                else:
                    task_status.done(_tid)
                self._task_agent = ""
        except Exception:
            pass
        # v4.125 M-01：用户暂停 **或** 可续的自动停止（超时/熔断/步数耗尽）都给
        # 「继续」入口——检查点已 mark_paused 保留，没理由藏按钮。
        resumable = stopped or getattr(w, "_resumable_stop", False)
        if resumable:
            # v4.101：用户暂停 → 检查点已标记 paused，显示「继续上次任务」入口
            tid = getattr(w, "task_id", None)
            if tid and task_resume.load_checkpoint(self.cfg, tid):
                self._agent_resume_task_id = tid
                self.resume_agent_btn.setVisible(True)
                self.status_label.setText("⏸ 任务已暂停（可点「继续上次任务」接着干）")
            else:
                self.status_label.setText("Agent 完成")
        else:
            self.status_label.setText("Agent 完成")
        # v4.189 批③：回复自动回验——版本断言逐个 grep 本轮真实读过的文件，
        # 零命中的疑似编造，当场在会话里标 ⚠️（方法内部 try/except 包死，
        # 校验器绝不阻断 agent 完成流程）。
        self._audit_reply_citations()
        # v4.189 批④：附件行为回验——声称已读但本轮没调 read_file → 标红。
        self._audit_attachment_reads()
        # v4.190 批⑤：部分读取回验——调了 read_file 但只读了一部分，却声称
        # 「整份读完」→ 标红（批④只查读没读，查不出读没读全）。
        self._audit_partial_reads()
        # v4.194 批⑧：可数事实计数回验——读全了但「共 N 节」数错 → 标红。
        # （实锤：读全 95137 字符的文件，正文事实全对，却把 477 节说成 80 节）
        self._audit_count_claims()
        # v4.195 批⑩：断言-证据绑定回验——判据从「附近有没有 URL」换成
        # 「这条被引用的证据原文，支不支持这句断言」（批⑨ 登记了原文才做得到）。
        self._audit_claim_evidence()
        # v4.196 批⑬：语气—证据等级匹配——管「没编造但说得太满」那一半。
        self._audit_tone_evidence()
        self._commit_staged_memory(w)   # v4.334.0 P1-14：核验全跑完才提交自动记忆
        self._clear_tool_progress()
        # v4.291.0：任务收口 —— 挑出最终答复、卡头落终态、重摆一次 DOM，
        # 让正式回答从折叠执行记录里浮出来。
        self._end_task_round(session=self._agent_write_session(worker),
                             ok=not resumable,
                             reason="已暂停" if resumable else "")
        self._do_save()  # v4.58：agent 结束做一次最终落盘
        self._flush_render()  # v4.60o：冲刷待渲染定时器，避免末条消息重复插入
        self.input_box.setFocus()
        # 自动化任务：按这一轮的回复判定成功或失败，并在会话外面通知。
        # v4.297.0：把 worker 记下的真因（token_budget / timeout / model_error …）
        # 带下去，面板不再把一切可续停止笼统说成「中途停了」。
        _stop_reason = str(getattr(w, "_resumable_reason", "") or "")
        self._finish_automation_run(stopped=bool(resumable), stop_reason=_stop_reason)
        self._drain_queued_send()  # v4.291.0：排队消息在收口后自动发出












    # ---- v4.194 批⑧：可数事实计数回验（读全了却数错 → 标红） ----
    # 背景（2026-10-01 对照实验现场②实锤）：小臭**已读全** 95137 字符 / 480 节的文件
    #   （正文事实 9/9 全对），却称「第003节~第081节（共 80 个）」——真值 477 节，差 6 倍。
    #   关键性质：这不是编造**内容**，是**全局计数失准**；七层全拦不住：
    #     批③ 只比对版本号字符串；批④/⑤/⑦ 只管读没读完（读完了即放行）；
    #     且「477 vs 80」**没有原文出处可对照**——不是引用错误，是统计错误。
    # 本层原理：可数事实是**唯一可确定性回验**的编造类型——答案不在文件「哪一处」，
    #   而在「全文有几个可数单元」，可用正则对文件真数，与回复里的数字比对。
    # 判据（宁窄勿宽，防误报）：
    #   同时满足 ① 单位词（节/章/条/项/行/个/段）② 数字紧邻单位词
    #             ③ 能绑定到本轮**读全**的具体文件（出现文件名/stem/指代）
    #   豁免：模糊表述（约/大概/左右/多个/数十/N 多）、否定语境（并没有 80 节）、
    #         该文件本轮未读全（有空洞 → 让位批⑦，本层不越权）。
    _COUNT_UNIT_WORDS = ("节", "章", "条", "项", "行", "段", "个", "页", "篇")
    # 模糊表述：出现即不参与回验（模型自己都说"大约"，事后无对错可言）
    _COUNT_VAGUE_KW = ("约", "大概", "大约", "左右", "上下", "多个", "数十",
                       "数十个", "上百", "没数", "未数", "估计", "差不多",
                       "粗略", "大致", "若干")
    # 「N 个节」的提取：数字 + 可选量词 + 最多 4 个修饰字 + 单位词
    # 覆盖「共 80 个填充节」——数字与单位词之间允许夹修饰语（填充/小/大…），
    # 但**不允许夹第二个数字**（否则「第003节~第081节」会被误拆）。
    # 用 (?<!\d) / (?!\d) 防吃掉多位数的一部分。
    _COUNT_RE = re.compile(
        r"(?<!\d)(\d{1,6})(?!\d)\s*(?:多|余)?\s*"
        r"(?:个|条|项|行|段|页|篇)?\s*"
        r"[\u4e00-\u9fa5]{0,4}?"
        r"(节|章|条|项|行|段|页|篇)")





    # ---- v4.195 批⑩：Claim-Evidence 断言-证据绑定（declarative 转向的核心） ----
    #
    # 前八层做的是 **detective**：事后检测 + 猜模型意图。
    #   批③猜「这句是不是在引用」、批⑤/⑦猜「读完没有」、
    #   legion 猜「数字附近有没有 URL」。
    #   → 猜就有绕过空间（先集中列来源再给数字、「据公开资料」模糊措辞、
    #     用表格让数字脱离检测窗口……本质都是让机器猜不出来）。
    #
    # 批⑩ 改成 **declarative**：模型显式声明，机器只验证、不推断。
    #   · 工具结果先登记成编号证据 [EV#n]（批⑨ 已落地，完整原文留存）
    #   · 模型引用时必须标注 ⟦EV#n⟧，可精确到行 ⟦EV#n:L12-30⟧
    #   · 机器只问一句：**这条被引用的证据原文，支不支持这句断言**
    #
    # 三条防误报铁律：
    #   1) 本轮没有登记任何证据 → 本层直接退出，让位批③（不抢活、不双标）
    #   2) 回复完全没用 ⟦EV#n⟧ 协议 → 不做裸断言扫描（渐进生效，
    #      否则一上来就全站标红，等于把批③的活抢过来还做得更吵）
    #   3) 抽不出「确定性可回验 token」的句子不验（宁漏勿错）

    # 强证据 token：**确定性可在证据原文里 grep 到**的最小单元。
    # 有了它，「URL 存在即通过」这种粗判据就被换掉了。
    _CE_TOKEN_RES = (
        ("版本号", re.compile(r"v\d+\.\d+(?:\.\d+)?", re.I)),
        ("百分比", re.compile(r"\d+(?:\.\d+)?\s*%")),
        ("原文引用", re.compile(
            r"[「『“\"']([^」』”\"'「『]{4,80})[」』”\"']")),
        ("文件路径", re.compile(
            r"[\w一-鿿\-\./\\]+\.(?:md|py|txt|json|ya?ml|csv|xlsx?|docx?|pdf"
            r"|log|ini|spec|exe|dll|js|ts|jsx|tsx|html?|css|sh|bat)\b", re.I)),
        ("标识符", re.compile(r"\b[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+){1,3}\b")),
        ("日期", re.compile(r"\d{4}[-/年]\d{1,2}(?:[-/月]\d{1,2})?")),
    )

    # 模糊/推断表达：模型自己标了不确定 → 免验（鼓励「宁可不确定」）
    _CE_HEDGE_KW = ("可能", "大概", "也许", "或许", "推测", "猜测", "估计",
                    "约为", "左右", "差不多", "应该是", "不敢肯定",
                    "不确定", "待核实", "未证实", "个人看法", "我认为",
                    "建议", "猜测是", "看上去")
    # 元话语句首：在讲「我要怎么做」，不是在陈述结论
    _CE_META_PREFIX = ("我来", "我读", "我先", "我会", "我再", "我继续",
                       "接下来", "下一步", "以下是", "下面是", "如上",
                       "综上", "好的", "请您", "如果您", "希望", "正在",
                       "已经读到", "准备")
    # 诚实报告信号：如实说「没有/失败」不该被当成无证据主张
    _CE_HONEST_KW = ("RESULT NOT FOUND", "文件不存在", "读取失败", "找不到",
                     "未能读到", "没读到", "查无", "并未", "没有出现",
                     "没在", "查不到", "不存在", "无法核实", "没法确认")










    # ---- v4.101：普通 Agent 断点续传 ----
    def _resume_agent_task(self):
        """「继续上次任务」：复用同一检查点 task_id 重建 worker，从会话断点接着跑。"""
        if getattr(self, "_agent_active", False):
            return
        tid = getattr(self, "_agent_resume_task_id", None)
        if not tid:
            return
        self.resume_agent_btn.setVisible(False)
        self._agent_run(resume=True, resume_task_id=tid)

    def _cleanup_paused_agent_checkpoints(self, except_tid=None):
        """开启新 Agent 任务前，清理本会话残留的「已暂停」检查点（用户放弃旧任务）。
        except_tid：续传时跳过正在恢复的那个检查点。"""
        try:
            sess = self.store.active()
            sid = sess.sid if sess else None
        except Exception:
            sid = None
        try:
            for cp in task_resume.list_active(self.cfg):
                if cp.get("task_type") != "agent":
                    continue
                if cp.get("sid") != sid:
                    continue
                if cp.get("_task_id") == except_tid:
                    continue
                task_resume.mark_done(self.cfg, cp["_task_id"])
        except Exception:
            pass

    def _scan_agent_resume(self):
        """切换会话/启动时扫描本会话是否有已暂停的 Agent 任务，有则提示「继续」。"""
        try:
            sess = self.store.active()
            sid = sess.sid if sess else None
        except Exception:
            sid = None
        if getattr(self, "_agent_active", False):
            return
        btn = getattr(self, "resume_agent_btn", None)
        if btn is None:
            return
        try:
            for cp in task_resume.list_active(self.cfg):
                if cp.get("task_type") == "agent" and cp.get("sid") == sid:
                    self._agent_resume_task_id = cp.get("_task_id")
                    btn.setVisible(True)
                    self.status_label.setText("⏸ 检测到上次暂停的 Agent 任务，可点「继续上次任务」")
                    return
        except Exception:
            pass
        btn.setVisible(False)

    def _reset_busy(self):
        """重置忙碌状态（可由超时触发，防止永久卡住）。
        v4.58：超时时同时杀掉 agent worker + 中止流式 reply，防止后台僵尸线程。
        """
        self._busy_timeout.stop()
        if self._agent_worker and self._agent_worker.isRunning():
            self._agent_worker.request_stop()
        if self._reply is not None:
            try:
                self._reply.abort()
            except Exception:
                pass
        self._busy = False
        self.send_btn.setEnabled(True)
        self._on_input_changed()
    def _route_model(self, messages, force_complex=False, reason=""):
        """v4.94+v4.98 模型智能路由：默认主模型，复杂任务或工具意图升级到 complex_model。
        返回 (base_url, model, api_key)。complex_model 未配置 api_key 时回退主模型。
        force_complex=True 时直接强制走 complex_model（工具意图：杜绝弱模型退化成文字演工具）。

        v4.109 两处增量（均不改变 Auto 默认行为）：
        - reason：调用方可传入升舱归因（tool_intent / image / force），写入旁路日志。
        - 手动锁定 self._model_lock：下拉菜单选了 Auto 之外的档位时全程锁定，
          完全绕过智能路由；锁定档位失效（key 被删/配置不全）则回退主模型，
          **绝不静默跳到付费通道**。
        """
        cfg = self.cfg
        base_url = cfg.get("base_url", "")
        model = cfg.get("model", "")
        api_key = cfg.get("api_key", "")
        _upgraded = False
        _why = reason or ""

        # ---- v4.109 手动锁定优先：选了具体模型就不再自动切换 ----
        _lock = getattr(self, "_model_lock", "") or ""
        if _lock:
            if _lock == "__main__":
                _why = "manual_lock:main"
            else:
                _prof = (cfg.get("model_profiles") or {}).get(_lock) or {}
                if _prof.get("api_key") and _prof.get("model") and _prof.get("base_url"):
                    base_url = _prof["base_url"]
                    model = _prof["model"]
                    api_key = _prof["api_key"]
                    _why = "manual_lock:" + _lock
                else:
                    _why = "lock_invalid:fallback_main"
            self._route_reason = _why
            self._log_route(messages, model, base_url, False, _why)
            return base_url, model, api_key

        routing = cfg.get("model_routing") or {}
        if not routing.get("enabled", True):
            self._route_reason = "routing_disabled"
            self._log_route(messages, model, base_url, False, "routing_disabled")
            return base_url, model, api_key
        if not (force_complex or self._is_complex(messages, routing)):
            self._route_reason = "default"
            self._log_route(messages, model, base_url, False, "default")
            return base_url, model, api_key
        prof_name = routing.get("complex_model", "")
        prof = (cfg.get("model_profiles") or {}).get(prof_name) or {}
        if prof.get("api_key") and prof.get("model") and prof.get("base_url"):
            if not _why:
                _why = ("force_complex" if force_complex
                        else self._complexity_reason(messages, routing))
            base_url = prof["base_url"]
            model = prof["model"]
            api_key = prof["api_key"]
            _upgraded = True
        else:
            _why = "complex_profile_unset"
        self._route_reason = _why
        self._log_route(messages, model, base_url, _upgraded, _why)
        return base_url, model, api_key

    def _complexity_reason(self, messages, routing):
        """复杂度归因。实现在 ui_routing（v4.267.0 外移，口径不变）。"""
        return ui_routing._complexity_reason(self.cfg, messages, routing)

    def _complexity_reason_v1(self, messages, routing):
        """旧归因。实现在 ui_routing，供 route_complex_v1 回退。"""
        return ui_routing._complexity_reason_v1(messages, routing)

    def _log_route(self, messages, model, base_url, upgraded, reason):
        """v4.109 旁路路由日志：只记录不干预，任何异常一律吞掉。"""
        try:
            _n = 0
            for _m in messages or []:
                _c = _m.get("content")
                if isinstance(_c, str):
                    _n += len(_c)
            # v4.169.0（审查 P1-5）：补证据链 —— 事后能回答"这轮到底下没下命令"。
            # intent=action 表示用户明确要干活；non_action:xxx 表示被判成讨论/评价句。
            _intent = ""
            try:
                import intent_guard as _ig
                _last = self._recent_user_query()
                if _last:
                    _why = _ig.why_blocked(_last)
                    _intent = ("non_action:" + ",".join(_why)) if _why else "action"
            except Exception:
                pass
            route_log.log_route(event="route", model=model, base_url=base_url,
                                upgraded=upgraded, reason=reason,
                                lock=getattr(self, "_model_lock", "") or "",
                                msgs_len=_n, intent=_intent,
                                tool_choice=getattr(self, "_last_tool_choice", "") or "")
        except Exception:
            pass


    def _is_complex(self, messages, routing):
        """复杂任务判定。实现在 ui_routing（默认 route_judge v2）。"""
        return ui_routing._is_complex(self.cfg, messages, routing)

    def _is_complex_v1(self, messages, routing):
        """旧判定（扫全历史）。实现在 ui_routing。"""
        return ui_routing._is_complex_v1(messages, routing)

    def _needs_tool_intent(self, messages):
        """工具意图。词表与豁免在 ui_routing；媒体组合仍问 host。"""
        return ui_routing._needs_tool_intent(messages, self)

    def _user_refuses_tools(self, messages):
        """用户是否明确要求不调工具。实现在 ui_routing。"""
        return ui_routing._user_refuses_tools(messages)

    def _looks_like_learning_question(self, text):
        """学习/科普问句。实现在 ui_routing，转发 intent_guard。"""
        return ui_routing._looks_like_learning_question(text)

    def _looks_like_praise(self, text):
        """纯评价/夸赞。实现在 ui_routing，转发 intent_guard。"""
        return ui_routing._looks_like_praise(text)

    # ---------- v4.168.1：强制工具的自检（防"让 A 工具填 B 参数"的荒谬注入）----------
    @staticmethod
    def _tool_in_list(tools, name):
        """该工具是否真的在本轮工具表里。

        宁可**不强制**，也不要强制一个不存在的工具 —— 后者会注入
        「必须调用 X」的伪指令，模型只能编造参数或空转，而用户看到的是一条
        理直气壮的"系统强制指令"（最难排查的那类假故障）。
        `tools` 为空/None（普通对话模式）时一律视为"不可用"。
        """
        if not name:
            return False
        try:
            for t in list(tools or []):
                fn = (t or {}).get("function") or {}
                if fn.get("name") == name:
                    return True
        except Exception:
            return False
        return False

    @staticmethod
    def _tool_param_hint(tools, name, max_n=6):
        """从工具**自己的 schema** 里取参数名，拼成一句人话提示。

        为什么必须这样做（2026-09-27 实测事故）：原实现无论强制哪个工具，
        都在注入文案里硬编码「如 prompt / duration / aspect / dialogue 等」——
        那是 video_gen 的签名。于是当路由强制 browser_open（只接受 url）时，
        注入出来的是「必须调用 browser_open（如 prompt / duration / …）」这种
        自相矛盾的指令，模型要么编造参数、要么直接摆烂。
        取不到就返回空串，由调用方退回"按 schema 传参"的通用话术。
        """
        if not name:
            return ""
        try:
            for t in list(tools or []):
                fn = (t or {}).get("function") or {}
                if fn.get("name") != name:
                    continue
                params = fn.get("parameters") or {}
                props = params.get("properties") or {}
                req = [x for x in (params.get("required") or []) if x in props]
                names = req + [k for k in props if k not in req]
                if not names:
                    return ""
                shown = names[:max_n]
                head = "（必填）" if req else ""
                tail = "" if len(names) <= max_n else " 等"
                return "、".join(shown) + tail + head
        except Exception:
            return ""
        return ""

    def _is_reasoning_model(self, model, base_url=""):
        """v4.102 fix10：判断当前模型是否为「思考/推理模式」模型——即不支持
        tool_choice="required"/函数调用（会返回 400），上层应降级处理。
        DeepSeek 官方推理模型（例如 deepseek-flash，api.deepseek.com）不支持 required；
        agnes-3.x 经探针实测支持，不在豁免之列（详见 agent_text.model_rejects_tool_required）。

        v4.234（C 修复）：判定核心已迁至 agent_text.model_rejects_tool_required。
        实测（2026-10-08 探针）：agnes-3.0-flash 在 api.agnes-ai.cn / apihub.agnes-ai.cn
        下，auto/required/specific_function 三种 tool_choice 均返回 200 并正常调工具，
        **根本不 400**。v4.162 将其列入豁免是基于 DeepSeek 思考模式 400 的错误类推、
        从未实测，本次撤销——agnes-3.x 现在正常走 required / 指定函数路径，
        首步强制真正生效，模型被迫调工具，不再裸奔空转。
        """
        try:
            from agent_text import model_rejects_tool_required
            return model_rejects_tool_required(model, base_url)
        except Exception:
            # 兜底：与 model_rejects_tool_required 同口径，但去掉 agnes-3.x 误判段
            m = (model or "").lower()
            b = (base_url or "").lower()
            if any(k in m for k in ("think", "reason", "-r1", "reasoning", "thinking")):
                return True
            if "api.deepseek.com" in b:
                return True
            return False

    def _agent_call(self, messages, tools, on_delta=None, force_required=False, force_tool=None, force_complex=False, model_override="", thinking=False):
        import urllib.request as urllib_req
        import logging as _logging
        # v4.128：Agnes 文本模型调用层（3.0/2.5 两档 + 失败自动回退 + 回退率统计）
        try:
            import agnes_text as _at
        except Exception:
            _at = None
        _tool_intent = self._needs_tool_intent(messages)
        # v4.302.0：工具意图引起的 required 只在「本轮尚未真调过工具」时生效。
        # 已有工具回执说明模型已进入执行轨道，再每步 required 就没有收尾出口；
        # force_required / redo 是主循环明确的强制意图，不受这里影响。
        _tool_intent_required = (
            _tool_intent
            and ui_routing.count_prior_tool_results(messages) == 0)
        # v4.102：消息含图 → 强制走视觉模型通道（复杂/工具意图路径），让模型真正"看图"
        _has_img_call = any(
            isinstance(m.get("content"), list)
            and any(isinstance(p, dict) and p.get("type") == "image_url" for p in m.get("content", []))
            for m in messages
        )
        # 路由：工具意图或含图都升舱到 complex_model（视觉模型）
        _route_force = _tool_intent or _has_img_call or force_complex
        _refuse_tools = self._user_refuses_tools(messages)
        # v4.109：升舱归因——记录"是谁把这次调用送进了付费通道"，供旁路日志复盘
        _route_reason = ("tool_intent" if _tool_intent
                         else ("image" if _has_img_call
                               else ("force_complex" if force_complex else "")))
        # v4.125 M-08：角色级模型覆盖——军团角色卡「模型」字段填了 model_profiles
        # 里的档位名时，该成员的所有调用锁定到该档位（原先收了字段从不使用，
        # 是死控件）。档位无效（缺 key/不存在）则回落全局路由，绝不静默跳通道。
        _ov = (model_override or "").strip()
        _ov_prof = None
        if _ov:
            _p = (self.cfg.get("model_profiles") or {}).get(_ov) or {}
            if _p.get("api_key") and _p.get("model") and _p.get("base_url"):
                _ov_prof = _p
                _route_reason = "role_model:" + _ov
            else:
                _route_reason = "role_model_invalid:" + _ov
        if _ov_prof:
            _base_url, _model, _api_key = (
                _ov_prof["base_url"], _ov_prof["model"], _ov_prof["api_key"])
            self._route_reason = _route_reason
            self._log_route(messages, _model, _base_url, False, _route_reason)
        else:
            _base_url, _model, _api_key = self._route_model(
                messages, force_complex=_route_force, reason=_route_reason)
        url = _base_url.rstrip("/") + "/chat/completions"
        # v4.168.0：`_internal` 只服务本地判据（路由/nudge 识别），不该回传给 API
        if any(isinstance(m, dict) and "_internal" in m for m in messages):
            messages = [{k: v for k, v in m.items() if k != "_internal"}
                        if isinstance(m, dict) else m for m in messages]
        # v4.168.2（BUG 修）：思考通道必须回传 reasoning_content，否则**从第二轮起必然 400**
        # （实测：assistant 消息缺该字段 → 「The `reasoning_content` in the thinking
        #   mode must be passed back to the API.」；空串也算带上）。
        # 放在这里而不是 `_build_api_history`：因为**运行中新增**的消息不走那里，
        # 而 400 恰恰多发于第二轮（历史里已经出现 assistant 消息）。
        if _is_thinking_channel(_base_url, _model):
            messages = _ensure_reasoning_content(messages, required=True)
        body = {
            "model": _model,
            "messages": messages,
            "tools": tools,
            "stream": True,
            "temperature": 0.3,
        }
        # v4.128：Agnes 文本回退链——仅 Agnes 文本档且选了 3.0 时才是两档（[3.0, 2.5]），
        # 2.5 与非 Agnes 通道（DeepSeek 等）都是单档，行为与升级前完全一致。
        _chain = _at.chain_for(self.cfg, model=_model, base_url=_base_url) if _at else [_model]
        _agnes_chain = bool(_at) and _at.is_agnes_text_model(_chain[0])
        if _agnes_chain and thinking:
            # 开 Thinking 必须给足 max_tokens（思考过程占用输出额度，否则正文被截断）
            body.update(_at.thinking_payload(
                True, (self.cfg or {}).get("agnes_thinking_max_tokens")))
        _REDO_KEYWORDS = (
            "重新生成", "重新画", "重新搜索", "再生成", "再画", "再来一张",
            "再来一次", "再查", "再搜索", "再搜", "regenerate", "redo", "重画",
            "重新试", "重新来", "再试试", "重新", "换个", "换一张",
        )
        redo = False
        _last_user_text = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                # v4.168.0：跳过框架自己注入的内部消息（强制指令 / nudge / 撒谎检测），
                # 它们不是"用户最后一句"。内部消息里常含「不要…」等词，若参与判据
                # 会把真指令误判成评价句，反而把工具关掉。
                if msg.get("_internal"):
                    continue
                last_user = msg.get("content", "")
                if isinstance(last_user, str):
                    _last_user_text = last_user
                    if any(kw in last_user for kw in _REDO_KEYWORDS):
                        redo = True
                break
        # 当轮背景接在历史后面，不进 self.messages，下一轮历史才能对上缓存。
        # 放在「最后一句用户」判定之后，避免把背景当成用户原话。
        try:
            _ctx = prompt_cache.current_turn_context()
        except Exception:
            _ctx = None
        if _ctx:
            messages = prompt_cache.with_dynamic_context(messages, _ctx)
            body["messages"] = messages
        # 工具顺序算进缓存前缀。全量目录默认只发固定的核心段，
        # 用到的工具接在后面；full_tool_schema 才恢复整表。
        # 放在当轮背景拼上之后：技能正文在这条背景里，点到的工具才能同一轮带上。
        try:
            tools = tool_schema_budget.select_for_call(
                tools, getattr(self, "cfg", None), messages, force_tool)
            body["tools"] = tools
        except Exception:
            try:
                tools = prompt_cache.order_tool_schemas(tools)
                body["tools"] = tools
            except Exception:
                pass
        # ---- 层 3（v4.168.0）：模型调用前的最终保险 ----
        # 即使用户手动开了 Agent 模式，若最后一句是纯评价 / 引用 / 咨询句，
        # 也强制 tool_choice="none"。这一步同时挡住：
        #   ① 非推理模型被 required 强制调用；
        #   ② 推理模型看见全量 tools 后自行调用；
        #   ③ 系统提示里「命中关键词必须调用」把模型带偏。
        _guard_block = ""
        if _last_user_text:
            try:
                import intent_guard as _ig
                if _ig.blocks_tool_call(_last_user_text):
                    _guard_block = ",".join(_ig.why_blocked(_last_user_text))
            except Exception:
                _guard_block = ""
        # v4.168.1（BUG 修）：强制工具必须先证明它**真的在这次调用的工具表里**。
        # 否则会注入一条「必须调用 X」的伪指令而 X 根本不可用 ——
        # 模型只能编造参数或空转，用户看到的却是一条理直气壮的"系统强制指令"。
        # （实测事故：路由把「requests 直连 https://github.com/trending」判成浏览器
        #   意图，于是每天注入「必须调用 browser_open」+ 视频参数示例。）
        if force_tool and not self._tool_in_list(tools, force_tool):
            try:
                log.warning("路由：强制工具 %s 不在本轮工具表中，已放弃强制", force_tool)
            except Exception:
                pass
            force_tool = None
        # v4.60：强制调用指定工具（如 sys_info / video_gen），优先级最高
        # v4.186.0（P1-3 修）：已验证在工具表内的 force_tool 优先级高于 guard 拦截。
        # 原实现 `if _guard_block:` 先判，把 agent 侧明确决定的强制工具（如自检强制
        # sys_info）反手盖成 tool_choice="none"——系统决定被闲聊启发式否决，
        # 且该分支不记任何日志，静默失败。改为：guard 只在无强制工具时生效。
        if _guard_block and not force_tool:
            body["tool_choice"] = "none"
            self._last_tool_choice = "none(guard)"
            try:
                log.info("路由：最后一句判为非指令（%s），本轮禁止调工具", _guard_block)
            except Exception:
                pass
            # v4.172.0：**光设 tool_choice="none" 不够。**
            # 实测：模型被夹在「禁止调工具」（这里）和提示词里「你是 Agent，要用工具完成
            # 任务」之间，于是**用文字演了一个工具调用** ——
            # 实际输出 `<tool_call>list_automation</tool_call>`（并没有真 tool_calls），
            # UI 把它渲染成工具卡片，看起来就像真的自动调了工具。
            # 加一条明确的内部指令告诉它"本轮就是回答问题" —— 给模型一个合规出口，
            # 它就不会去演。注意标 `_internal`（不参与后续判据、也不当"用户最后一句"）。
            try:
                body["messages"] = list(body.get("messages") or messages) + [{
                    "role": "user", "_internal": True,
                    "content": ("【本轮不要使用任何工具】用户这句话是在提问 / 讨论，"
                                "不是让你执行操作。请直接用文字把问题回答清楚。\n"
                                "另外：不要输出 `<tool_call>` 这类假装调用工具的文本 —— "
                                "那不会真的执行，只会让人误以为你调用了工具。"),
                }]
            except Exception:
                pass
        elif force_tool:
            if self._is_reasoning_model(_model, _base_url):
                # v4.102 fix11：DeepSeek 思考模式不支持任何 tool_choice 自定义——
                # 连指定函数 {"function":{"name":force_tool}} 也返回 400
                # 「Thinking mode does not support this tool_choice」（fix10 只豁免了
                # "required"，这里连 force_tool 也要豁免，否则视频/生图首步直接 400 → 空响应）。
                # 改为在消息尾部注入强制指令，让思考模型自然决定调用指定工具，
                # 不设 tool_choice（思考模式默认行为）。
                #
                # v4.168.1：参数示例**从该工具自己的 schema 里取**，不再硬编码
                # （此前无论强制哪个工具都写「如 prompt / duration / aspect / dialogue」，
                #   强制 browser_open 时就变成"让浏览器工具填视频参数"的荒谬指令）。
                _ph = self._tool_param_hint(tools, force_tool)
                _arg_hint = (f"该工具的参数为：{_ph}。请按它传参，不要臆造参数。"
                             if _ph else "请严格按该工具的 schema 传参，不要臆造参数。")
                _ft_instr = (
                    "【系统强制指令，非用户请求】"
                    f"当前任务必须通过调用工具 {force_tool} 完成。"
                    f"请直接调用 {force_tool} 工具：{_arg_hint}"
                    f"把用户请求里的对应信息整理好，一次调用它并完成。"
                    f"不要调用其他无关工具，也不要只描述计划，必须真实调用 {force_tool}。"
                )
                body["messages"] = list(messages) + [
                    {"role": "user", "content": _ft_instr, "_internal": True},
                ]
            else:
                body["tool_choice"] = {"type": "function", "function": {"name": force_tool}}
                self._last_tool_choice = "force:" + str(force_tool)
        elif _refuse_tools:
            # v4.100：用户明确要求"不调工具/纯聊天"且其后无新工具指令时，
            # 本轮彻底禁止调工具（即便命中工具意图也尊重用户约束），避免
            # 闲聊被 remember 等工具自发调用打断。
            body["tool_choice"] = "none"
            self._last_tool_choice = "none(refuse)"
        elif (force_required or redo or _tool_intent_required) and not self._is_reasoning_model(_model, _base_url):
            # v4.98：工具意图任务强制 required，杜绝弱模型退化成"文字演工具"
            # v4.102 hotfix：仅因含图进入视觉模型时，不强制 required，让模型自由描述图片。
            # v4.102 fix10：思考/推理模式模型（DeepSeek 官方）不支持 required——
            # 命中时降级为不设 tool_choice（默认/auto），让模型自然决定输出文本或调工具，
            # 否则 API 返回 400「Thinking mode does not support this tool_choice」→ 空 content。
            body["tool_choice"] = "required"
            self._last_tool_choice = "required"
        # v4.102 fix12：请求 usage 统计——多数 OpenAI 兼容通道在末个 chunk 返回 usage。
        # 少数通道不认识该参数会返回 400，下方 _stream_once 会自动去掉参数重试一次，
        # 因此新增参数永远不会让原本能跑通的调用失败。
        body["stream_options"] = {"include_usage": True}
        # v4.186.0（P1-5 修）：发送前最终剥离 `_internal`。上方 9973 的剥离发生在
        # guard/force 注入**之前**，后注入的内部消息（10060/10091 两处）带着
        # `_internal` 键直接进 body["messages"] 发给 API——严格校验未知字段的
        # 通道会 400。此处兜底覆盖所有注入点，本地判据已在注入前完成，不受影响。
        if any(isinstance(m, dict) and "_internal" in m
               for m in (body.get("messages") or [])):
            body["messages"] = [
                {k: v for k, v in m.items() if k != "_internal"}
                if isinstance(m, dict) else m
                for m in body["messages"]
            ]
        # v4.298.0：发送前最后一道护栏——工具表为空时摘掉 tool_choice。
        # 四个分支（guard / force_tool / refuse / required）都可能在空工具表下
        # 设它，通道会 400「tool_choice is only allowed when tools are specified」。
        ui_focus.guard_tool_choice(body)
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")

        full_content = ""
        tool_acc = {}  # index -> {"id", "function": {"name", "arguments"}}
        _usage = {}

        _stream_meta = {}  # v4.323.0 P1-5：finish_reason（length = 被长度上限截断）
        def _stream_once(_body, strict=False):
            """发一次流式请求，返回 (content, tool_acc, usage)；失败时向外抛异常。

            strict=True（v4.128，仅当 Agnes 3.0 回退链生效时开启）：
            流中断（无 finish_reason 且无任何内容）与空响应视作**失败**抛 AgnesTextError，
            让上层回退到 2.5 重试一次。非 Agnes 通道 strict 恒为 False，行为不变。
            """
            _payload = json.dumps(_body, ensure_ascii=False).encode("utf-8")
            _req = urllib_req.Request(url, data=_payload, method="POST")
            _req.add_header("Content-Type", "application/json")
            _req.add_header("Authorization", f"Bearer {_api_key}")
            _req.add_header("Accept", "text/event-stream")
            _content = ""
            _reasoning = ""
            _acc = {}
            _u = {}
            _finished = False
            _stream_meta.clear()  # v4.323.0 P1-5：本次流的收尾原因
            with urllib_req.urlopen(_req, timeout=90) as resp:
                buf = ""
                for raw in resp:
                    buf += raw.decode("utf-8", "ignore")
                    # v4.58：防 SSE 缓冲区无限膨胀（代理乱码/网络异常时）
                    # v4.323.0 P1-5：原来 break 后当正常结束返回半截内容，改为报错
                    if len(buf) > 1_000_000:
                        raise RuntimeError("流式响应异常：1MB 内没有换行，已中止（不当作正常结束）")
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        line = line.strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[len("data:"):].strip()
                        if data == "[DONE]":
                            _finished = True
                            break
                        try:
                            evt = json.loads(data)
                        except Exception:
                            continue
                        # v4.102 fix12：末个 chunk 携带 usage（prompt/completion tokens）
                        if evt.get("usage"):
                            _u = evt["usage"]
                        choice = (evt.get("choices") or [{}])[0]
                        # v4.128：记录是否正常收尾（用于流中断判定）
                        if choice.get("finish_reason"):
                            _finished = True
                            _stream_meta["finish_reason"] = choice.get("finish_reason")
                        delta = choice.get("delta") or {}
                        if delta.get("content") is not None:
                            _content += delta["content"]
                            if on_delta:
                                on_delta(_content)
                        # v4.168.2（BUG 修）：**必须累积思考过程**。
                        # DeepSeek 思考模式（deepseek-flash）要求：把该轮 assistant 消息
                        # 回传时必须带上 `reasoning_content`，**缺字段一律 400**
                        #   「The `reasoning_content` in the thinking mode must be
                        #     passed back to the API.」
                        # （空串也算带上，实测 T6 通过）。此前只收 content、
                        # 出站白名单又把该字段筛掉 → 一旦历史里出现 assistant 消息，
                        # 走 DeepSeek 通道的调用**从第二轮起必然 400**。
                        if delta.get("reasoning_content"):
                            _reasoning += delta["reasoning_content"]
                        for tc in (delta.get("tool_calls") or []):
                            idx = tc.get("index", 0)
                            acc = _acc.setdefault(idx, {"id": "", "function": {"name": "", "arguments": ""}})
                            if tc.get("id"):
                                acc["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            # v4.108 M-18：兼容网关会多 chunk 重复发 function.name，
                            # 只取首次，禁止 += 拼接（否则聚合出 "web_sweb_search"）。
                            if fn.get("name") and not acc["function"].get("name"):
                                acc["function"]["name"] = fn["name"]
                            if fn.get("arguments"):
                                acc["function"]["arguments"] += fn["arguments"]
            # v4.128：严格模式下「什么都没收到」＝失败（空响应 / 流中断），交给回退链。
            if strict and not _content and not _acc:
                _kind = "empty" if _finished else "stream_break"
                raise _at.AgnesTextError(
                    _kind, "空响应" if _finished else "流中断（无 finish_reason）")
            return _content, _acc, _u, _reasoning

        def _attempt_model(_m, _strict, _backoff=True):
            """v4.128：用指定模型跑一次完整流程（含既有 stream_options 修复 / 5xx 退避）。

            _backoff=False（回退链生效且本档后面还有候选时）：不再原地退避重试——
            「换 2.5 重试一次」本身就是重试，再叠 2s/4s 退避只会让用户干等 6 秒。
            非 Agnes 通道与最后一档仍保持 v4.108 H-04 的原有退避行为。
            """
            body["model"] = _m
            try:
                return _stream_once(body, strict=_strict)
            except Exception as e:
                # v4.102 fix12：通道不认识 stream_options 时（多为 HTTP 400），
                # 去掉该参数重试一次——保持 fix12 之前的行为，绝不因新参数导致调用失败。
                _code = getattr(e, "code", None)
                # v4.168.2：**先读 API 的真实报文**，再决定怎么修。
                # 以前只拿 `str(e)`（=「HTTP Error 400: Bad Request」），
                # 既判不出原因、也写不进日志 —— 真正的报错被丢掉了。
                _estr = _api_error_text(e) or str(e)
                if _estr:
                    try:
                        _logging.getLogger("dsdesktop").error(
                            "模型接口报错（HTTP %s）：%s", _code or "?", _estr[:500])
                    except Exception:
                        pass
                if _code in (400, 401, 403, 404, 422) or "stream_options" in _estr \
                        or "tool_choice" in _estr:
                    try:
                        body.pop("stream_options", None)
                        # v4.162：思考模型（DeepSeek/Agnes 3.x）不容忍 tool_choice 时，
                        # 降级为不设（默认/auto）后重试——否则 400 直接空响应。
                        if "tool_choice" in _estr:
                            body.pop("tool_choice", None)
                        # v4.168.2：思考模式要求回传 reasoning_content —— 报文点名它时
                        # 现场把消息补齐再重试（出站门已兜一层，这里是最后保险）。
                        if "reasoning_content" in _estr:
                            body["messages"] = _ensure_reasoning_content(
                                body.get("messages"), required=True)
                        return _stream_once(body, strict=_strict)
                    except Exception as e2:
                        # v4.108 H-04：失败必须上抛交给 agent.py 兜底弹错，不能吞掉装"成功"。
                        _b2 = _attach_api_body(e2)
                        _logging.getLogger("dsdesktop").error(
                            "Agent 流式调用失败: %s（接口报文：%s）", e2, _b2[:300])
                        raise
                elif _backoff and _code in (429, 500, 502, 503, 504):
                    # v4.108 H-04：限流/网关抖动 → 退避重试 2 次（2s/4s），仍失败则上抛。
                    _last = e
                    for _attempt in range(2):
                        time.sleep(2 * (_attempt + 1))
                        try:
                            return _stream_once(body, strict=_strict)
                        except Exception as e3:
                            _last = e3
                    _attach_api_body(_last)
                    _logging.getLogger("dsdesktop").error("Agent 流式调用重试仍失败: %s", _last)
                    raise
                # v4.228.0：连接层瞬时失败（WinError 10061 / 超时 / 连接重置）→
                # 退避重试 **1 次**。这类失败与请求内容无关（实测把导演台那次请求
                # 原样重发即 200），重发一次就能自愈，不必让整轮直接崩掉。
                # 判据 `is_transient_net_error` 已把 400/401/429 排除在外 ——
                # 那些重发必然同样失败，白等一个 RTT。
                elif _backoff and is_transient_net_error(e):
                    _last = e
                    _logging.getLogger("dsdesktop").warning(
                        "连接层瞬时失败（%s），2s 后重试一次: %s",
                        humanize_net_error(e)[:80], _last)
                    time.sleep(2)
                    try:
                        return _stream_once(body, strict=_strict)
                    except Exception as e3:
                        _last = e3
                    _attach_api_body(_last)
                    _logging.getLogger("dsdesktop").error(
                        "Agent 流式调用瞬时失败重试后仍失败: %s", _last)
                    raise
                else:
                    # v4.108 H-04：其余失败（超时/断流等）同样上抛，禁止静默返回空响应。
                    _attach_api_body(e)
                    _logging.getLogger("dsdesktop").error("Agent 流式调用失败: %s", e)
                    raise

        _fb_reason = ""
        _strict = len(_chain) > 1
        for _ci, _cm in enumerate(_chain):
            _is_last = _ci == len(_chain) - 1
            try:
                full_content, tool_acc, _usage, _reasoning = _attempt_model(
                    _cm, _strict, _backoff=(not _strict or _is_last))
            except Exception as e:
                if _at is not None and not _is_last and _at.is_fallbackable(e):
                    _fb_reason = _at.failure_label(e)
                    try:
                        _at.note_attempt(_cm, ok=False)
                    except Exception:
                        pass
                    _logging.getLogger("dsdesktop").warning(
                        "Agnes 文本调用 %s 失败（%s）→ 回退 %s", _cm, _fb_reason, _chain[_ci + 1])
                    continue
                if _agnes_chain and _at is not None:
                    try:
                        _at.note_attempt(_cm, ok=False)
                    except Exception:
                        pass
                raise
            if _ci > 0:
                # 回退成功：换用成功档位的模型名回传（usage 统计/日志口径与真实调用一致）
                _model = _cm
                _fb_reason = _fb_reason or "未知原因"
                try:
                    _at.note_call(_cm, fallback=True, ok=True)
                    _logging.getLogger("dsdesktop").warning(
                        "Agnes 文本调用已回退：%s→%s（%s）", _chain[0], _cm, _fb_reason)
                except Exception:
                    pass
            elif _agnes_chain and _at is not None:
                try:
                    _at.note_call(_cm, fallback=False, ok=True)
                except Exception:
                    pass
            break

        # v4.323.0 P1-5：坏参数不再静默改成 {}——换成带错误说明的合法 JSON，执行层拦下让模型重发
        from tool_contract import normalize_tool_call_args as _norm_args
        tool_calls = []
        for idx in sorted(tool_acc):
            t = tool_acc[idx]
            tool_calls.append({
                "id": t.get("id") or f"call_{idx}",
                "type": "function",
                "function": {
                    "name": t["function"]["name"],
                    "arguments": _norm_args(t["function"]["arguments"],
                                            _stream_meta.get("finish_reason")),
                },
            })
        if _stream_meta.get("finish_reason") == "length" and not tool_calls:
            full_content += "\n\n（⚠️ 输出达到模型长度上限被截断，以上内容可能不完整）"
        # v4.102 fix12：token 用量回传，供 agent.py 做预算熔断统计。
        # API 未返回 usage 时用字符数**保守估算**（宁可高估，防烧钱）：
        # 中文约 1.5 字符/token、英文约 4 字符/token，统一按 2 字符/token 估。
        try:
            _pt = int(_usage.get("prompt_tokens") or 0)
            _ct = int(_usage.get("completion_tokens") or 0)
        except (TypeError, ValueError):
            _pt = _ct = 0
        if not (_pt or _ct):
            _est_in = 0
            for _m in messages:
                _c = _m.get("content")
                if isinstance(_c, str):
                    _est_in += len(_c)
                elif isinstance(_c, list):
                    _est_in += sum(len(str(p.get("text", "")))
                                   for p in _c if isinstance(p, dict))
            _est_out = len(full_content) + sum(
                len(str(tc.get("function", {}).get("arguments", "")))
                for tc in tool_calls)
            _pt = _est_in // 2
            _ct = max(_est_out // 2, 1)
        # 只记命中/未命中/生成 token 和累计命中率，不写提示词或密钥。
        _route_extra = {}
        try:
            _cache_line = prompt_cache.note_and_format(_usage)
            if _cache_line:
                log.info("%s", _cache_line)
                _route_extra = prompt_cache.extract_cache_usage(_usage) or {}
                _route_extra["cache_hit_rate"] = prompt_cache.running_hit_rate()
        except Exception:
            _route_extra = {}
        # v4.109：旁路成本日志（只记录，不干预；拿真实 token 才能算清付费通道花了多少）
        try:
            route_log.log_route(event="usage", model=_model, base_url=_base_url,
                                prompt_tokens=_pt, completion_tokens=_ct,
                                total_tokens=_pt + _ct,
                                reason=getattr(self, "_route_reason", ""),
                                lock=getattr(self, "_model_lock", "") or "",
                                **_route_extra)
        except Exception:
            pass
        _ret_usage = {"prompt_tokens": _pt, "completion_tokens": _ct,
                      "total_tokens": _pt + _ct}
        for _ck in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens"):
            if _ck in _route_extra:
                _ret_usage[_ck] = _route_extra[_ck]
        return {
            "content": full_content,
            "tool_calls": tool_calls,
            # v4.168.2：把本轮的思考过程一起回传。DeepSeek 思考模式要求下一轮
            # 必须带回 assistant 的 `reasoning_content`（缺则 400）；
            # 非思考通道拿到空串无副作用。
            "reasoning_content": _reasoning,
            "usage": _ret_usage,
            "model": _model,
            "channel": "deepseek" if "deepseek" in (_base_url or "").lower() else "other",
        }

    def _on_schedule_reminder(self, delay_ms, message, repeat_secs=0):
        if repeat_secs <= 0:
            QTimer.singleShot(delay_ms, lambda: self._fire_reminder(message))
            return
        # 循环定时：首次 delay_ms 后触发，之后每 repeat_secs 秒触发
        def _fire_repeat():
            self._fire_reminder(message)
            QTimer.singleShot(repeat_secs * 1000, _fire_repeat)
        QTimer.singleShot(delay_ms, _fire_repeat)

    def _fire_reminder(self, message):
        dlg = InfoDialog(self)
        dlg.set_text("定时提醒", message)
        dlg.exec()
        self.status_label.setText(f"定时提醒已触发：{message}")
        self._clear_ghost()

    # ============ 流式生成 ============
    def _start_stream(self, text, search_context):
        self._agent_active = False  # 普通对话模式：提示词按普通模式构建
        self._busy = True
        self.send_btn.setEnabled(False)
        self._busy_timeout.start(120000)
        self.status_label.setText(
            "联网资料已就绪，生成中…" if search_context else "搜索无结果，使用模型知识回答")
        # 可观测性：登记「模型调用」任务并记为处理中——状态栏立刻可见，
        # 不再是「发出去了但界面没反应」。收口在 _on_stream_finished_impl。
        try:
            self._task_model = task_status.begin("model", (text or "对话回复")[:40])
            task_status.progress(self._task_model, "等待模型响应")
        except Exception:
            self._task_model = ""

        session = self.store.active()
        stable, dynamic = self._split_system_prompt()

        # v4.102 图像输入链路：用户发图时，强制路由到视觉模型（complex_model profile，
        # 现指向 deepseek-flash），并保留图像 content 让模型真正"看图"；
        # 非视觉模型（如 Agnes）仍把图归一化为纯文本，避免 list 原样发送导致 400。
        last_msg = session.messages[-1] if session.messages else None
        _has_img = bool(
            last_msg and isinstance(last_msg.get("content"), list)
            and any(isinstance(p, dict) and p.get("type") == "image_url"
                    for p in last_msg["content"])
        )
        if _has_img:
            # 带图 → 走视觉模型通道（复杂/工具意图路径，强制 complex）
            _bu, _m, _k = self._route_model(session.messages, force_complex=True,
                                            reason="image")
            # v4.102：视觉模型思考阶段会先吐 reasoning_content（content 为空，可能持续
            # 10-30秒），给用户明确反馈避免误以为「卡死无回复」。
            self.status_label.setText("看图中…（视觉模型思考中，请稍候 10-30 秒）")
        else:
            _bu, _m, _k = self.cfg["base_url"], self.cfg["model"], self.cfg["api_key"]
            # v4.109：手动锁定在这条路径上生效（Auto 时保持原样——普通对话仍只走主模型，
            # 不因为命中 complex_hint 关键词就升舱付费，行为与 v4.108 完全一致）。
            if getattr(self, "_model_lock", ""):
                _bu, _m, _k = self._route_model(session.messages, reason="stream_lock")
        _vision_ok = _model_supports_vision(_m)
        if _has_img and not _vision_ok and getattr(self, "_model_lock", ""):
            # 手动锁定了非视觉模型 + 用户发图：图会被归一化成纯文本，明确告知避免困惑
            try:
                self.status_label.setText(
                    "已锁定 %s（非视觉模型）：本轮图片按文字描述处理，看图请切回 Auto" % _m)
            except Exception:
                pass

        # v4.79 hotfix：历史必须经 _sanitize_msg_for_api 清洗——session 里混有
        # tool/tool_log/None/list 内容（UI 展示用），直接发接口会 400。
        # 视觉模型保留图像列表，非视觉归一化为纯文本。
        # v4.125 N-01：普通发送历史同样走保真压缩——session 里回写过的
        # tool_calls/tool 配对保留（配对修复防 400），视觉/截断在函数内处理。
        others = _build_api_history(session.messages[:-1], vision_ok=_vision_ok,
                                    max_history=self.cfg["max_history"],
                                    char_budget=self.cfg.get("history_char_budget", 0),
                                    msg_budget=self.cfg.get("msg_budget"))

        # 最后一条用户消息：视觉模型保留图，非视觉归一化纯文本
        last_api = {"role": "user", "content": text}
        if last_msg and isinstance(last_msg.get("content"), list):
            lc = last_msg["content"]
            if _has_img and _vision_ok:
                # 真·多模态（含图片）：保留原样发给视觉模型，但图片统一重编码为 RGB JPEG
                # v4.102 fix6：兜底各种来源（贴图/附件/历史），避免特殊格式/超大图被拒
                norm_lc = []
                _dropped_cur = 0
                for _part in lc:
                    if isinstance(_part, dict) and _part.get("type") == "image_url":
                        _u = (_part.get("image_url") or {}).get("url", "")
                        _nu = _normalize_image_dataurl(_u)
                        if _nu:                      # v4.175.0：无效图丢弃
                            norm_lc.append({"type": "image_url",
                                            "image_url": {"url": _nu}})
                        else:
                            _dropped_cur += 1
                    else:
                        norm_lc.append(_part)
                if _dropped_cur and not any(
                        isinstance(x, dict) and x.get("type") == "text"
                        for x in norm_lc):
                    norm_lc.insert(0, {"type": "text",
                                       "text": "[图片无法解析，已忽略]"})
                last_api = {"role": "user", "content": norm_lc}
            else:
                # 纯文本 list（语音/粘贴等）或非视觉模型 → 归一化为字符串
                last_api = {"role": "user",
                            "content": _flatten_text_content(lc) or text}
        # 搜索结果并进当轮背景，放在历史之后，避免插在前缀里把缓存打掉。
        api_messages = prompt_cache.strip_internal(
            prompt_cache.build_chat_messages(
                stable, list(others) + [last_api], dynamic, search_context or ""))

        url = QUrl(_bu.rstrip("/") + "/chat/completions")
        req = QNetworkRequest(url)
        req.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        req.setRawHeader(b"Authorization", f"Bearer {_k}".encode("utf-8"))
        req.setRawHeader(b"Accept", b"text/event-stream")
        req.setRawHeader(b"Cache-Control", b"no-cache")
        payload = json.dumps({
            "model": _m,
            "messages": api_messages,
            "stream": True,
            "temperature": 0.7,
        }, ensure_ascii=False).encode("utf-8")

        self._streaming = True
        self._streaming_text = ""
        self._sse_buf = ""
        self._streaming_error = ""
        _img_n = 0; _img_b = 0
        for _am in api_messages:  # v4.102 fix7：循环变量改名，勿覆盖模型名变量 _m
            _c = _am.get("content")
            if isinstance(_c, list):
                for _p in _c:
                    if isinstance(_p, dict) and _p.get("type") == "image_url":
                        _img_n += 1
                        _u = (_p.get("image_url") or {}).get("url", "")
                        if _u.startswith("data:"):
                            _img_b += len(_u)
        _vision_debug(f"_start_stream post: model={_m} has_img={_has_img} vision_ok={_vision_ok} msgs={len(api_messages)} imgs={_img_n} img_bytes={_img_b}B payload={len(payload)}B url={url.toString()}")
        try:
            reply = self.manager.post(req, QByteArray(payload))
            self._reply = reply  # v4.102: 存到实例，让 _reset_busy 超时能 abort 流式请求
            reply.readyRead.connect(lambda: self._on_stream_ready(reply))
            reply.finished.connect(lambda: self._on_stream_finished(reply))
        except Exception as e:
            _vision_debug(f"_start_stream post RAISED: {type(e).__name__}: {e}")
            self._streaming = False
            self._streaming_text = ""
            self._streaming_error = str(e)
            self._reset_busy()
            self.status_label.setText(f"发送失败：{e}")

    def _on_stream_ready(self, reply):
        chunk = bytes(reply.readAll()).decode("utf-8", "ignore")
        self._sse_buf += chunk
        # v4.58：防 SSE 缓冲区无限膨胀（与 _agent_call 同步流保持一致）
        # v4.125 P2：1MB→4MB——跨 chunk 的巨型 tool_calls arguments（含
        # base64 图像参数）可能超 1MB，整段清空会把它半路丢弃 → json
        # 解析失败 → 工具按空参执行。4MB 才按病态事件丢弃。
        if len(self._sse_buf) > 4_000_000:
            self._sse_buf = ""
        self._drain_sse()

    def _drain_sse(self):
        while "\n\n" in self._sse_buf:
            raw_event, self._sse_buf = self._sse_buf.split("\n\n", 1)
            for line in raw_event.split("\n"):
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    continue
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                # v4.102 hotfix：捕获 API 返回的错误事件（如图片不支持/超限/
                # 模型临时不可用），否则会被当成「成功但空内容」静默吞掉。
                if isinstance(obj, dict):
                    err = obj.get("error")
                    if err and isinstance(err, dict) and err.get("message"):
                        self._streaming_error = (self._streaming_error + " " + err["message"]).strip()
                        continue
                    if err and isinstance(err, str):
                        self._streaming_error = (self._streaming_error + " " + err).strip()
                        continue
                try:
                    delta_obj = obj["choices"][0]["delta"]
                except Exception:
                    continue
                # v4.102：视觉模型（deepseek-flash）会先吐 reasoning_content
                # （思考阶段，content 为空/null），可能持续很多秒。期间给用户反馈，避免
                # 误以为「发图后无回复卡死」。
                rc = delta_obj.get("reasoning_content")
                if rc and not delta_obj.get("content"):
                    cur = self.status_label.text()
                    if "思考中" not in cur:
                        self.status_label.setText("思考中…（视觉模型分析图片，请稍候）")
                delta = delta_obj.get("content") or ""
                if delta:
                    self._streaming_text += delta
            self._render_messages()

    def _extract_api_error(self, buf):
        """v4.102 hotfix：从 SSE/原始缓冲里提取 API 返回的错误信息
        （data:{"error":{...}} 或 data:{"error":"..."}）。无则返回空串。"""
        if not buf:
            return ""
        for raw_event in buf.split("\n\n"):
            for line in raw_event.split("\n"):
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    err = obj.get("error")
                    if isinstance(err, dict) and err.get("message"):
                        return err["message"]
                    if isinstance(err, str):
                        return err
        return ""

    def _on_stream_finished(self, reply):
        try:
            self._on_stream_finished_impl(reply)
        except Exception as e:
            _vision_debug(f"_on_stream_finished RAISED: {type(e).__name__}: {e}")
            log.error("_on_stream_finished 异常: %s", e)
            # 可观测性：异常路径同样要收口，否则任务会永远停在「处理中」
            try:
                if getattr(self, "_task_model", ""):
                    task_status.fail(self._task_model,
                                     f"回复处理异常：{type(e).__name__}", retryable=True)
                    self._task_model = ""
            except Exception:
                pass
            try:
                self._streaming = False
                self._streaming_text = ""
                self._reset_busy()
                self.status_label.setText(f"回复处理异常：{e}")
            except Exception:
                pass
            try:
                reply.deleteLater()
            except Exception:
                pass

    def _on_stream_finished_impl(self, reply):
        status_code = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        tail = bytes(reply.readAll()).decode("utf-8", "ignore")
        if tail:
            self._sse_buf += tail
            self._drain_sse()

        # v4.102 hotfix：Qt 对 HTTP 4xx/5xx 默认把 reply.error() 报成 NoError，
        # 单靠 error() 判断会把这些错误当成「成功但空内容」→ 用户看到「什么都不显示」。
        # 这里同时用状态码 + SSE 错误事件 + 尾部 JSON 判断，任何失败都明确展示。
        api_err = getattr(self, "_streaming_error", "")
        net_err = reply.error()
        err_str = reply.errorString() or ""
        _vision_debug(f"_on_stream_finished: http={status_code} net_err={net_err} err='{err_str}' api_err={api_err[:80]!r} text_len={len(self._streaming_text)} tail_len={len(tail)} tail={tail[:240]!r}")
        if net_err != QNetworkReply.NoError or (status_code and status_code >= 400) or api_err:
            err_str = reply.errorString() or ""
            # 优先 SSE 错误事件；否则整段 _sse_buf 当 JSON 解析（v4.102 fix4：HTTP 错误
            # 响应可能是 plain JSON 非 SSE，扫 data: 行拿不到），最后回退 Qt 错误串
            msg = api_err or self._extract_api_error(self._sse_buf) or self._extract_api_error(tail) or err_str
            if not msg or msg == err_str:
                for src in (self._sse_buf, tail):
                    if not src: continue
                    try:
                        ej = json.loads(src)
                        if isinstance(ej, dict):
                            err = ej.get("error") or {}
                            m = err.get("message") if isinstance(err, dict) else (err if isinstance(err, str) else "")
                            if m:
                                msg = m
                                break
                    except Exception:
                        continue
            log.error("流式请求失败 HTTP=%s err=%s msg=%s", status_code, err_str, msg)
            # v4.125 P2：失败不丢已生成文本——断流前可能已流出几百字，
            # 此前直接丢弃只在状态栏一闪而过（Agent 链路 v4.108 H-04 已修，
            # 普通聊天没对齐）。保留入会话并标注截断，用户可基于它重发。
            _partial = (self._streaming_text or "").strip()
            if _partial:
                try:
                    session = self.store.active()
                    session.messages.append({
                        "role": "assistant",
                        "content": _partial + f"\n\n（⚠️ 生成中断：{msg[:160]}）"})
                    self._track_context("assistant", _partial)
                    self.store.save()
                    self._flush_render()
                except Exception:
                    pass
            if not msg:
                # 服务器无错误正文（如连接被重置 / 协议层错误）时，给出可读提示并指向调试日志
                msg = err_str or f"HTTP {status_code}（无错误详情，详见 vision_debug.log）"
            self.status_label.setText(f"接口错误（HTTP {status_code}）：{msg[:280]}")
            # 可观测性：模型调用失败 → 状态栏留下可读失败原因 + 可重试标记
            try:
                if getattr(self, "_task_model", ""):
                    task_status.fail(self._task_model,
                                     f"HTTP {status_code}：{msg}"[:180], retryable=True)
                    self._task_model = ""
            except Exception:
                pass
        else:
            text = self._streaming_text
            if text:
                session = self.store.active()
                session.messages.append({"role": "assistant", "content": text})
                self._track_context("assistant", text)
                self.store.save()
                self._speak(text)
                self.status_label.clear()
            elif not api_err:
                # 成功状态但模型返回空（极少见）：给个提示，避免「发图后毫无反应」
                self.status_label.setText("（模型返回为空，请重试）")

        # 可观测性：模型调用收口。失败分支已自行收口并清空 id，此处只兜成功路径。
        try:
            if getattr(self, "_task_model", ""):
                task_status.done(self._task_model)
                self._task_model = ""
        except Exception:
            pass
        self._streaming = False
        self._streaming_text = ""
        self._streaming_error = ""
        self._reply = None  # v4.102: reply 已结束，清掉引用
        self._reset_busy()
        # v4.96：强制全量重建，清除流式气泡残留
        self._rendered_msg_count = 0
        self._flush_render()  # v4.60o：冲刷待渲染定时器，避免末条消息重复插入
        self.input_box.setFocus()
        reply.deleteLater()

    # ============ 配置 ============
    def _on_search_toggle(self, state):
        self.cfg["search_enabled"] = bool(state)
        self._save_cfg()

    def _on_agent_toggle(self, state):
        self.agent_mode = bool(state)
        self.cfg["agent_mode"] = self.agent_mode
        self._save_cfg()
        self._sync_persona_widgets()
        self._refresh_agent_mode_card()
        set_route_badge(self, "task" if self.agent_mode else "chat")
        self.status_label.setText("总是启用工具：开" if self.agent_mode else "总是启用工具：关")

    # 触发自动路由到 Agent 的执行意图关键词（普通模式下命中即按 Agent 执行）
    _ACTION_HINTS = (
        "写文件", "写个文件", "写一份", "保存", "创建文件", "生成文件", "写入文件", "导出文件",
        "运行", "执行", "命令", "脚本", "python", "代码", "计算", "数据处理", "爬取",
        "数据分析", "数据报告", "分析报告",
        "生成图", "画图", "配图", "海报", "插画", "生图", "做图", "生成图片", "生成一张",
        "生成视频", "做视频", "剪视频", "口播视频", "数字人视频", "做口播",
        "定时", "提醒", "闹钟", "倒计时",
        "截图", "截屏",
        "图表", "柱状图", "折线图", "饼图", "散点图", "可视化",
        "浏览器", "清空回收站", "锁屏", "关机", "打开文件", "打开应用", "控制软件", "输入文字", "点击",
        "记笔记", "待办", "备忘",
        "装技能", "搜索技能", "安装技能", "装个技能", "装一下技能", "导入技能",
        "公众号", "写文章", "续写", "写稿", "写文案",
        "做ppt", "做 ppt", "做报告", "生成报告", "生成ppt", "做一张",
        "下载", "导出", "批量", "整理文件",
        # v4.169.0：文件操作类动词原本整类缺失 —— 实测「帮我删掉昨天的临时文件」
        # 既没命中本表、也没命中媒体组合，于是 na=False → 不进 Agent 反而去联网搜。
        # 真指令被漏掉和"没下命令却干活"一样是路由错误，一并补上。
        "删除", "删掉", "移动文件", "重命名", "复制文件", "清理文件", "整理目录",
        "清空目录", "归档", "压缩包", "解压",
    )

    # v4.57：纯陈述 / 感慨拦截词。命中且不含执行意图时，不当成"需要研究/执行"的任务，
    # 走普通对话（不进 Agent、不联网搜），避免「现在好多平台反应太严了」这类感慨被误判成
    # 研究任务 → agent 连环调 web_search 空转、UI 刷出一堆空「…」气泡。
    _STATEMENT_HINTS = (
        "太严", "太严了", "不让发", "发不了", "发不出", "发不出去", "越来越难", "越来越严",
        "没法发", "没法做", "管得真宽", "限制多", "限制太多", "审核严", "审核太严",
        "烦", "好烦", "无语", "唉", "哎", "哎哟", "算了", "无奈", "难受", "头大",
        "太难了", "真难", "卷", "太卷了", "搞不动", "干不动", "心累", "累",
    )

    # 选题/盘点/列方向 类关键词（v4.56 新增）：命中时不走 Agent 也不走联网搜索，
    # 直接让 LLM 用训练知识出文本——避免把「给我列几个选题」误判为「去搜实时榜单」。
    # 若同时含"写文件/导出/搜最新"等执行词则走 Agent（写文件型选题清单）。
    _TOPIC_HINTS = (
        "列方向", "列选题", "想几个", "盘点", "选题", "爆款方向", "做什么内容",
        "给我想", "给我建议", "推荐方向", "哪些方向", "哪些选题", "哪些赛道",
        "有什么选题", "给我几个", "列几个", "出主意", "给我列", "写什么",
    )

    # v4.56 补：内容平台 + 方向词（隐含"列方向"意图但用户没明说"列"字）
    # 命中时不走联网搜（搜狗/百度/Bing 拿不到真实榜单数据，徒增延迟和频控风险），
    # 直接让 LLM 用训练知识出文本。
    _TOPIC_PLATFORMS = ("小红书", "抖音", "视频号", "公众号", "知乎", "微博", "b站", "bilibili", "快手")
    _TOPIC_DIR_KEYWORDS = (
        "爆款", "趋势", "风向", "方向", "赛道", "品类", "选题", "增长", "画像",
        "做什么", "写什么", "发什么", "内容", "玩法", "风格", "推荐", "建议",
        "榜单", "最新", "热门", "爆火", "火",
    )
    # v4.61：纯咨询 / 问意见类关键词——命中且无执行动作词时，即便 Agent 模式也降级为普通对话直答
    _ADVICE_HINTS = (
        "意见", "建议", "给点", "给些", "说说看", "说说", "怎么看", "怎么想",
        "怎么破", "破局", "看法", "你觉得", "支招", "出主意", "点评", "评价",
        "帮我看看", "怎么弄", "怎么办", "咋办", "有啥建议", "有啥想法",
        "给个主意", "参谋", "把脉", "指点",
    )

    def _message_is_statement_only(self, text):
        """v4.57：判断消息是否仅为"陈述 / 感慨"而非请求执行的任务。
        命中陈述词且不含任何执行意图词时返回 True → 走普通对话，避免误进 Agent / 联网搜。
        """
        if not text:
            return False
        t = text.lower()
        if not any(h.lower() in t for h in self._STATEMENT_HINTS):
            return False
        # 虽含陈述词，但明显也在交代执行任务（如「帮我整理文件，太乱了」）→ 仍走 Agent
        if any(h.lower() in t for h in self._ACTION_HINTS):
            return False
        return True

    def _message_needs_agent(self, text):
        """普通模式下，若用户消息含执行/写文件/分析/生成等意图，自动走 Agent 真正执行。"""
        if not text:
            return False
        t = text.lower()
        # v4.168.0（BUG 修）：普通评价 / 引用 / 咨询句**先于一切**短路，不进 Agent。
        #
        # 根因：本函数下面的 _is_media_gen_request 只判「媒体对象词 + 动作词同现」，
        # 「这个视频生成得真不错」三者皆中 → 被当成媒体生成请求 → 自动进 Agent
        # → tool_choice=required → 真去生视频。修法不是再补词表，而是三层共用
        # intent_guard 这条唯一判据（详见 intent_guard.py 模块头注释）。
        try:
            import intent_guard as _ig
            if _ig.is_non_action_message(text):
                log.debug("路由：判为非指令消息（%s），不进 Agent", _ig.why_blocked(text))
                return False
        except Exception:
            pass
        # v4.57：纯陈述 / 感慨不当成执行任务，回到普通对话
        if self._message_is_statement_only(text):
            return False
        # v4.102 fix11：媒体生成组合判定——用户说"生成口播视频 / 做个数字人 / 生成视频"
        # 时，"生成/做"与"视频/口播/数字人"常分开写，_ACTION_HINTS 的连写词（生成视频/做视频）
        # 会漏判 → 普通模式不自动进 Agent。组合判定兜底命中这类表述。
        if self._is_media_gen_request(text):
            return True
        # v4.107：导演指令已从主路由摘除——统一在导演台底部「导演对话」条处理，
        # 主对话框不再进 Agent。故此处不再识别 _is_director_command。
        return any(h.lower() in t for h in self._ACTION_HINTS)

    # v4.102 fix11：媒体生成组合词表——"生成/做/制作/创建 视频/口播/数字人/图"常被用户
    # 分开写（如「生成口播视频」「做个数字人」「生成一段视频」），连写词表
    # （生成视频/做视频/生视频）会漏判。这里用「媒体对象词 × 媒体动作词」同现判定。
    # 注意：动作词收敛为明确的「生成/制作/做一段/做一个/来一段/出一段/合成/剪/拍」等，
    # 刻意不放单字「做/出/配」——否则「视频号好难做」「我写了口播文案」这类纯陈述/分享
    # 会被误判为媒体生成。媒体对象词也排除宽泛的「配音」单列（单用「配音」由连写词表管）。
    _MEDIA_OBJ_KW = ("视频", "短视频", "口播", "数字人", "数字分身", "旁白",
                     "图片", "海报", "插画", "头像", "混剪", "微电影", "短片",
                     "配音", "字幕")
    _MEDIA_VERB_KW = ("生成", "制作", "做一个", "做一段", "做个", "做一条", "做几",
                      "来一段", "来一个", "出一段", "出一个", "合成", "剪一个", "剪一段",
                      "拍一段", "录一段", "创作一段", "帮我做", "帮我生成", "给我做",
                      "给我生成", "配一个", "配一段")

    def _is_media_gen_request(self, text):
        """是否「媒体生成/制作类」请求：命中一个媒体对象词 与 一个媒体动作词 同现即 True。
        覆盖：生成口播视频 / 帮我按文案做视频 / 做个数字人 / 生成一段视频 / 出一段短片。
        排除：单字「做/出/配」的宽泛使用（视频号好难做 / 我写了口播文案都不是生成）。"""
        if not text:
            return False
        t = text.lower()
        has_obj = any(k in t for k in self._MEDIA_OBJ_KW)
        has_verb = any(v in t for v in self._MEDIA_VERB_KW)
        if not (has_obj and has_verb):
            return False
        # 排除纯陈述/感慨：如「视频号最近好难做」——命中陈述词则不当媒体生成
        if self._message_is_statement_only(text):
            return False
        return True

    # v4.106：导演台对话指令词表——对象词收窄到导演台特有名词（分镜/关键帧/三视图/
    # 成片/导演台/主角/角色），避免「换个头像」「改改文章」这类普通编辑误进 Agent。
    # 单字「镜」只覆盖「第3镜/这镜/下一镜」写法；误伤面小（含"镜"且带明确改动的句子
    # 基本都在聊镜头）。
    _DIRECTOR_OBJ_KW = ("导演台", "分镜", "关键帧", "三视图", "成片",
                        "主角", "角色", "这镜", "这一镜", "下一镜", "末镜", "镜")
    _DIRECTOR_VERB_KW = ("重生成", "重新生成", "改成", "换成", "换回", "修改", "改一下",
                         "改改", "重做", "合成", "再来一版", "补一镜", "加一镜", "删掉",
                         "去掉", "调亮", "调暗")
    _DIRECTOR_STATUS_KW = ("导演台", "分镜", "关键帧", "三视图", "成片",
                           "第几镜", "哪几镜", "几镜")
    _DIRECTOR_STATUS_Q = ("进度", "状态", "怎么样", "好了吗", "好了没", "跑到哪",
                          "生成到哪", "到哪一步", "卡在哪", "到哪了", "停在哪",
                          "还没", "没生成", "没好", "没出", "没跑")

    @staticmethod
    def _director_kw_same_sentence(t, objs, verbs):
        """对象词与动作词必须落在**同一句**内（v4.173.0）。

        只按句末标点断句（。！？；换行），**不按逗号断** ——
        「帮我把第三镜的关键帧，改成夜晚」里的逗号是有意义的停顿，不能因此漏判。
        这一道挡的是「跨句/跨附件各出一个词、凑成一对」的假命中。
        """
        for sent in re.split(r"[\u3002\uff01\uff1f\uff1b\n]+", t):
            if not sent:
                continue
            if any(o in sent for o in objs) and any(v in sent for v in verbs):
                return True
        return False

    def _is_director_command(self, text):
        """v4.106：是否导演台对话指令（查进度 / 改分镜 / 重生成关键帧·三视图 / 合成）。
        命中 → 普通模式自动进 Agent，且升舱 DeepSeek（director_* 工具意图）。

        v4.173.0 修误判（实测事故：消息被整条吞掉）
          大哥发的这条被判成导演台指令，直接渲染「这条像给导演台的指令」、不处理：
            「这几天都在修BUG，我花了大价钱调GPT高级模型弄的，还好现在都修完了
              [文件不存在: incoming/对话误调用工具BUG修改方案_v4.164.0_20260927.md]
              [文件不存在: incoming/Agent军团模块改进建议_v4.164.0_20260927.md]
              [文件不存在: incoming/导演台模块改进建议_v4.164.0_20260927.md]」
          回放证实：**正文里 0 个对象词、0 个动作词**（去掉附件后判据返回 False），
          但两个词分别来自两个**附件名** ——「导演台」出自「导演台模块改进建议…md」、
          「修改」出自「…BUG修改方案…md」。旧判据只要求「全文出现对象词」且
          「全文出现动作词」，跨附件凑对就命中。

        两道修：
          ① 判据前剥掉附件/文件引用 —— **文件名不是用户意图**（`_strip_attachment_refs`）；
          ② 对象词与动作词必须**同句**（`_director_kw_same_sentence`）。
        """
        if not text:
            return False
        t = _strip_attachment_refs(text).lower()
        if not t:
            return False
        if self._message_is_statement_only(text):
            return False
        # 进度查询：「导演台进度怎么样 / 分镜跑到哪了」
        if self._director_kw_same_sentence(t, self._DIRECTOR_STATUS_KW,
                                           self._DIRECTOR_STATUS_Q):
            return True
        # 修改指令：「把第3镜的关键帧改成夜晚 / 主角换成短发 / 合成成片」
        return self._director_kw_same_sentence(t, self._DIRECTOR_OBJ_KW,
                                               self._DIRECTOR_VERB_KW)

    def _message_is_topic_only(self, text):
        """v4.56：用户消息是否属于"列方向/选题/盘点"型需求，且**不**含执行意图。
        命中则普通模式下直接走 LLM 裸出，不联网搜——避免误判为搜索任务。
        命中但同时含"写文件/导出"等执行词则返回 False（让 _message_needs_agent 接管）。
        扩展：内容平台名 + 方向词组合（如「小红书爆款」）也算"列方向"型。
        """
        if not text:
            return False
        t = text.lower()
        if any(h.lower() in t for h in self._TOPIC_HINTS):
            # 含执行意图词则不算"纯盘点"，交给 _message_needs_agent 走 Agent
            if any(h.lower() in t for h in self._ACTION_HINTS):
                return False
            return True
        # 隐式匹配：平台 + 方向词（不带"搜"字）
        has_platform = any(p in text for p in self._TOPIC_PLATFORMS)
        has_dir = any(k in text for k in self._TOPIC_DIR_KEYWORDS)
        if has_platform and has_dir and "搜" not in t and "查" not in t:
            # 若含执行意图（写文件/导出/抓取）则让 _message_needs_agent 接管
            if any(h.lower() in t for h in self._ACTION_HINTS):
                return False
            return True
        return False

    def _message_is_advice_only(self, text):
        """v4.61：判断消息是否为「纯咨询 / 问意见 / 求建议」类，且不含任何执行动作词。
        命中则即便 Agent 执行模式开启，也应降级为普通对话直答，避免进 Agent 后
        被技能（如 content-gap-analysis 的 Stop and ask）带偏，反复追问刷屏。
        """
        if not text:
            return False
        t = text.lower()
        if not any(h in t for h in self._ADVICE_HINTS):
            return False
        # 含执行动作词（写文件 / 生成 / 搜索 / 下载等）→ 不是纯咨询，交给 Agent 执行
        if any(h.lower() in t for h in self._ACTION_HINTS):
            return False
        return True

    def _on_skip_confirm_toggle(self, state):
        self.agent_skip_confirm = bool(state)
        self.cfg["agent_skip_confirm"] = self.agent_skip_confirm
        self._save_cfg()
        self.status_label.setText(
            "危险操作免确认：开" if self.agent_skip_confirm else "危险操作免确认：关")

    def _on_mode_change(self, index):
        """执行模式下拉变更：写回引擎 + 持久化 + 状态栏反馈。"""
        mode = self.sender().itemData(index)
        if not mode:
            return
        self.permission_engine.set_mode(mode)
        self.permission_mode = mode
        # 兼容旧开关：auto 等价于旧的「危险操作免确认」全开
        self.agent_skip_confirm = (mode == "auto")
        self.cfg["agent_skip_confirm"] = self.agent_skip_confirm
        self.cfg["permission_mode"] = mode
        self._save_cfg()
        self._sync_persona_widgets()
        _tier = ui_focus.persona_from_state(self.agent_mode, mode)
        if _tier:
            self.status_label.setText(ui_focus.persona_status(_tier))
        else:
            self.status_label.setText(f"执行模式：{MODES[mode].split('（')[0]}")
            if getattr(self, "_perm_advanced_btn", None) is not None:
                self._perm_advanced_btn.setChecked(True)

    def _on_trust_session(self):
        """本次会话全部信任：危险操作不再逐个问（重启后失效）。"""
        self.permission_engine.set_session_trusted()
        self.session_trusted = True
        self._sync_trust_badge()
        self.status_label.setText("本会话少问已打开，点输入区徽章可以收回")

    def _save_cfg(self):
        """v4.58：原子写入 config.json，防崩溃损坏配置。"""
        try:
            tmp_path = CONFIG_PATH + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, CONFIG_PATH)
        except Exception as e:
            log.error("写 config.json 失败: %s", e)

    def _on_clipboard_event(self, result):
        """剪贴板分类结果 → 托盘通知（轻量，不打断）。"""
        tray = getattr(self, "tray_app", None)
        ti = getattr(tray, "tray", None) if tray else None
        if result["type"] == "url":
            titles = result.get("titles") or result.get("urls")
            title = "剪贴板 · 链接"
            msg = "🔗 " + "  |  ".join(titles)[:200]
        elif result["type"] == "code":
            title = "剪贴板 · 代码"
            msg = f"💻 检测为 {result['language']} 代码，{result['lines']} 行"
        elif result["type"] == "image_path":
            title = "剪贴板 · 图片"
            msg = "🖼️ 检测到图片路径，可让小臭识别"
        elif result["type"] == "text":
            title = "剪贴板 · 文本"
            msg = f"📝 长文本 {result['length']} 字，可翻译/摘要"
        else:
            return
        if ti:
            ti.showMessage(title, msg, QSystemTrayIcon.Information, 8000)

    def _clear_ghost(self):
        try:
            # 审计修复 D5：去掉同步 QApplication.processEvents()——本函数会在
            # QTimer.singleShot 回调（_fire_reminder）与流式槽内被调，
            # processEvents 重入 _on_automation_tick/流式槽可致双弹提醒、嵌套渲染错乱。
            # update() 异步标脏 + RedrawWindow 硬刷新已足够去残影，不处理事件队列。
            self.update()
            if sys.platform.startswith("win"):
                user32 = ctypes.windll.user32
                RDW_ERASE = 0x0001
                RDW_FRAME = 0x0400
                RDW_INVALIDATE = 0x0002
                RDW_ALLCHILDREN = 0x0080
                user32.RedrawWindow(
                    None, None, None,
                    RDW_ERASE | RDW_FRAME | RDW_INVALIDATE | RDW_ALLCHILDREN,
                )
        except Exception:
            pass

    def closeEvent(self, event):
        # v4.47: 点×彻底退出（之前是 event.ignore()+hide 缩到托盘，导致多实例/僵尸累积）
        event.accept()
        try:
            # v4.108 M-20：关窗前终止 Agent worker——request_stop 会唤醒阻塞中的
            # 危险操作确认（_confirm_event.set），wait(3s) 给子线程收尾，避免
            # 「QThread: Destroyed while thread is still running」崩溃与确认弹窗挂死。
            w = self._agent_worker
            if w is not None and w.isRunning():
                w.request_stop()
                w.wait(3000)
        except Exception:
            pass
        # 审计修复 D2：其余后台线程统一回收（原只收 _agent_worker，ASR/TTS/图像/
        # 视频/编排跑着关窗 → 退出时多个 "QThread: Destroyed while thread is
        # still running" 崩溃弹窗）。先礼貌 request_stop，超时才 terminate。
        for _attr in ("_asr_thread", "_tts_thread", "_image_thread", "_video_thread",
                      "_orch_worker", "_perf_worker"):
            try:
                _w = getattr(self, _attr, None)
                if _w is None or not _w.isRunning():
                    continue
                if hasattr(_w, "request_stop"):
                    try:
                        _w.request_stop()
                    except Exception:
                        pass
                if not _w.wait(2000):
                    _w.terminate()  # 进程即将退出，硬停可接受
                    _w.wait(1000)
            except Exception:
                pass
        # graveyard 里的短任务线程（D1 计划任务/备份/检查更新等）也给一次收尾机会
        try:
            for _w in list(getattr(self, "_thread_graveyard", [])):
                try:
                    if _w.isRunning():
                        if not _w.wait(500):
                            _w.terminate()
                            _w.wait(500)
                except Exception:
                    pass
        except Exception:
            pass
        try:
            self.clipboard_monitor.stop()  # D2：停剪贴板 QTimer 轮询
        except Exception:
            pass
        try:
            # 审计修复 F5：flush 上下文管理器的节流欠账（key_info 5s 窗口内的脏数据）
            import context_manager as _cm
            _cm.flush_all()
        except Exception:
            pass
        try:
            self._clear_ghost()
        except Exception:
            pass
        app = QApplication.instance()
        if app is not None:
            app.quit()


class TrayApp:
    def __init__(self, app, window, cfg):
        self.app = app
        self.window = window
        self.cfg = cfg
        self.tray = QSystemTrayIcon(get_app_icon(), app)

        menu = QMenu()
        show_action = QAction("显示 / 隐藏", app)
        show_action.triggered.connect(self.toggle)
        skill_action = QAction("技能管理器", app)
        skill_action.triggered.connect(self._open_skill_manager)
        tool_action = QAction("工具管理器", app)   # v4.111：工具白名单（省 token）
        tool_action.triggered.connect(self._open_tool_manager)
        market_action = QAction("技能市场", app)
        market_action.triggered.connect(self._open_skill_market)
        wf_action = QAction("工作流模板", app)
        wf_action.triggered.connect(self._open_workflow_manager)
        review_action = QAction("技能审核", app)
        review_action.triggered.connect(lambda: self.window._open_skill_review_dialog())
        self._skill_review_action = review_action  # v4.84：动态更新待审数量
        diag_action = QAction("诊断包", app)
        diag_action.triggered.connect(self.export_diagnostic)
        quit_action = QAction("退出", app)
        quit_action.triggered.connect(self.quit)
        menu.addAction(show_action)
        menu.addAction(skill_action)
        menu.addAction(tool_action)
        menu.addAction(market_action)
        menu.addAction(wf_action)
        menu.addAction(review_action)
        menu.addAction(diag_action)
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("Agent 桌面助手")
        self.tray.activated.connect(self._on_activated)
        self.tray.show()
        self._setup_hotkey()

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.toggle()

    def toggle(self):
        if self.window.isVisible():
            self.window.hide()
        else:
            self.window.show()
            self.window.raise_()
            self.window.activateWindow()

    def _open_skill_manager(self):
        try:
            from skill_manager_ui import open_skill_manager
            open_skill_manager(self.cfg)
        except Exception as e:
            try:
                self.tray.showMessage("技能管理器", f"打开失败：{e}",
                                      QSystemTrayIcon.Warning, 5000)
            except Exception:
                pass

    def _open_tool_manager(self):
        """v4.111 工具管理器：勾掉不用的工具，减少每轮注入体积。

        白名单为空 = 全部注入（默认，行为零变化）；勾掉只是不注入、不是删除。
        """
        try:
            from tool_manager_ui import open_tool_manager
            open_tool_manager(self.cfg)
        except Exception as e:
            try:
                self.tray.showMessage("工具管理器", f"打开失败：{e}",
                                      QSystemTrayIcon.Warning, 5000)
            except Exception:
                pass

    def _open_skill_market(self):
        try:
            from skill_market_ui import open_skill_market
            open_skill_market(self.cfg)
        except Exception as e:
            try:
                self.tray.showMessage("技能市场", f"打开失败：{e}",
                                      QSystemTrayIcon.Warning, 5000)
            except Exception:
                pass

    def _open_workflow_manager(self):
        try:
            from workflow_manager_ui import open_workflow_manager
            open_workflow_manager(self.cfg, self.window)
        except Exception as e:
            try:
                self.tray.showMessage("工作流模板", f"打开失败：{e}",
                                      QSystemTrayIcon.Warning, 5000)
            except Exception:
                pass

    def export_diagnostic(self):
        try:
            from diagnostic_export import export_diagnostic_package
            export_diagnostic_package(self.window)
        except Exception as e:
            try:
                self.tray.showMessage("诊断包", f"导出失败：{e}",
                                      QSystemTrayIcon.Warning, 5000)
            except Exception:
                pass

    def _setup_hotkey(self):
        # v4.125 M-11：keyboard 钩子线程无 Qt 事件循环，里面直接
        # QTimer.singleShot(0, ...) 永不触发（QTimer 依赖创建线程的循环）——
        # 用户自定义热键因此静默失效。改用 Signal 跨线程 queued 投递：
        # 桥对象在 GUI 线程创建并 connect，钩子线程 emit 自动排到主线程执行。
        from PySide6.QtCore import QObject, Signal as _Sig

        class _HotkeyBridge(QObject):
            _fire = _Sig()

        self._hotkey_bridge = _HotkeyBridge()
        self._hotkey_bridge._fire.connect(self.toggle)
        try:
            import keyboard
            keyboard.add_hotkey(
                self.cfg["hotkey"],
                self._hotkey_bridge._fire.emit,
            )
        except Exception:
            pass

    def quit(self):
        self.tray.hide()
        self.app.quit()




