# -*- coding: utf-8 -*-
"""ui_focus_host.py —— ChatWindow 专注对话控件接线（v4.264.0 从 ui.py 拆出）

人话三档、会话信任徽章、工具进度条、产物打开、键盘快捷键（v4.353.0）。纯逻辑在 ui_focus.py。
ChatWindow(FocusChromeMixin, ChatAuditMixin, QMainWindow) 继承接入；
self.cfg / self.permission_engine / self.chat_view 仍由 ChatWindow 提供。
"""
import os
import subprocess
import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

import config
import ui_focus
from ui_task_container_mixin import set_route_badge
from toast import toast


class FocusChromeMixin:
    def _show_tool_details(self):
        return ui_focus.show_tool_details(getattr(self, "cfg", None))

    def _on_show_tool_details_toggle(self, state):
        self.cfg[ui_focus.SHOW_TOOL_DETAILS_KEY] = bool(state)
        self._save_cfg()
        self.status_label.setText(
            "对话里显示工具细节：开" if state else "对话里显示工具细节：关")

    def _fill_persona_combo(self, combo):
        combo.blockSignals(True)
        combo.clear()
        for key, label, _hint in ui_focus.PERSONA_CHOICES:
            combo.addItem(label, key)
        combo.addItem("高级细调（当前）", "")
        combo.blockSignals(False)

    def _on_persona_picked(self, index):
        combo = self.sender()
        tier = combo.itemData(index) if combo is not None else ""
        if not tier:
            if getattr(self, "_perm_advanced_btn", None) is not None:
                self._perm_advanced_btn.setChecked(True)
            self.status_label.setText("日常请用上面三档。高级细调在设置里展开。")
            return
        self._apply_persona(tier)

    def _apply_persona(self, tier):
        """人话档写回现有 agent_mode + permission_mode，不另起一套策略。"""
        agent_on, mode = ui_focus.state_from_persona(tier)
        self.agent_mode = agent_on
        self.cfg["agent_mode"] = agent_on
        self.permission_engine.set_mode(mode)
        self.permission_mode = mode
        self.agent_skip_confirm = (mode == "auto")
        self.cfg["agent_skip_confirm"] = self.agent_skip_confirm
        self.cfg["permission_mode"] = mode
        self._save_cfg()
        if getattr(self, "agent_toggle", None) is not None:
            self.agent_toggle.blockSignals(True)
            self.agent_toggle.setChecked(agent_on)
            self.agent_toggle.blockSignals(False)
        combo = getattr(self, "permission_mode_combo", None)
        if combo is not None:
            combo.blockSignals(True)
            idx = combo.findData(mode)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)
        self._sync_persona_widgets()
        # v4.291.0：换档后同步输入区「普通回答 / 执行任务」徽章
        set_route_badge(self, "task" if agent_on else "chat")
        self.status_label.setText(ui_focus.persona_status(tier))

    def _refresh_agent_mode_card(self):
        """设置页顶部「总是启用工具」只在建卡时读过一次 cfg，这里改那枚值标签。"""
        lbl = getattr(self, "_agent_mode_value", None)
        if lbl is None:
            return
        on = bool(getattr(self, "agent_mode", False))
        lbl.setText("开" if on else "关")

    def _sync_persona_widgets(self):
        tier = ui_focus.persona_from_state(
            getattr(self, "agent_mode", False),
            getattr(self.permission_engine, "mode", "") if getattr(self, "permission_engine", None) else "")
        for combo in (getattr(self, "persona_combo", None),
                      getattr(self, "settings_persona_combo", None)):
            if combo is None:
                continue
            combo.blockSignals(True)
            idx = combo.findData(tier if tier else "")
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)
        if not tier and getattr(self, "_perm_advanced_btn", None) is not None:
            self._perm_advanced_btn.setChecked(True)
        self._refresh_agent_mode_card()

    def _sync_trust_badge(self):
        trusted = bool(getattr(self, "session_trusted", False))
        badge = getattr(self, "trust_badge_btn", None)
        if badge is not None:
            badge.setVisible(trusted)
        revoke = getattr(self, "trust_revoke_btn", None)
        if revoke is not None:
            revoke.setVisible(trusted)
        lbl = getattr(self, "_trust_settings_lbl", None)
        if lbl is not None:
            lbl.setText(
                "会话信任：本会话正在少问。点徽章或「收回少问」即可恢复逐项询问。"
                if trusted else
                "会话信任：会逐项询问。少问之后，对话输入区的徽章可以收回。")

    def _revoke_session_trust(self):
        self._reset_session_trust()
        try:
            toast("已收回少问，危险操作会再问你", kind="info")
        except Exception:
            pass
        try:
            self.status_label.setText("已收回少问")
        except Exception:
            pass

    def _tool_progress_note(self, display_name, running, success=True):
        st = getattr(self, "_tool_prog_state", None)
        if not isinstance(st, dict):
            st = {"total": 0, "done": 0, "failed": 0, "running": "", "log": []}
            self._tool_prog_state = st
        if running:
            st["total"] = int(st.get("total") or 0) + 1
            st["running"] = display_name
            st.setdefault("log", []).append("正在 " + display_name)
        else:
            st["done"] = int(st.get("done") or 0) + 1
            if not success:
                st["failed"] = int(st.get("failed") or 0) + 1
            st["running"] = ""
            st.setdefault("log", []).append(
                ("完成 " if success else "失败 ") + display_name)
        st["log"] = st["log"][-8:]
        self._refresh_tool_progress()

    def _refresh_tool_progress(self):
        bar = getattr(self, "_tool_progress", None)
        if bar is None:
            return
        st = self._tool_prog_state
        cap = ui_focus.progress_caption(st.get("running") or "", st.get("done") or 0,
                                        st.get("total") or 0, st.get("failed") or 0)
        self._tool_progress_label.setText(cap)
        self._tool_progress_detail.setText("\n".join(st.get("log") or []))
        try:
            _has_plan = bool(self._refresh_plan_label())
        except Exception:
            _has_plan = False
        bar.setVisible(bool(cap) or _has_plan)

    # v4.331.0：任务清单（多步任务开头建的计划，执行中逐项打勾）
    def _on_plan_update(self, items):
        self._plan_items = list(items or [])
        self._refresh_tool_progress()

    def _ensure_plan_label(self):
        lbl = getattr(self, "_plan_label", None)
        if lbl is not None:
            return lbl
        bar = getattr(self, "_tool_progress", None)
        lay = bar.layout() if bar is not None else None
        if lay is None:
            return None
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        from theme_qss import label_body
        lbl = QLabel("")
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.PlainText)
        lbl.setStyleSheet(label_body() + "background:transparent;")
        lay.insertWidget(0, lbl)
        self._plan_label = lbl
        return lbl

    def _refresh_plan_label(self):
        text = ui_focus.checklist_text(getattr(self, "_plan_items", None),
                                       getattr(self, "_TOOL_NAME_MAP", None))
        lbl = self._ensure_plan_label() if text else getattr(self, "_plan_label", None)
        if lbl is not None:
            lbl.setText(text)
            lbl.setVisible(bool(text))
        return bool(text)

    def _toggle_tool_progress_detail(self):
        w = getattr(self, "_tool_progress_detail", None)
        if w is not None:
            w.setVisible(not w.isVisible())

    def _keep_checklist_record(self, items):
        """v4.333.0：任务收尾时把最终清单存进本轮会话，显示在回答下面，重开会话也在。

        不盖任务章 → 不进折叠的执行记录，排在最终答复之后单独一行；
        role=plan_checklist 不发给模型（_build_api_history 只收 user/assistant/tool）。
        写进本轮钉住的会话（_agent_write_session），不写用户后来切到的会话。
        """
        try:
            text = ui_focus.checklist_text(items, getattr(self, "_TOOL_NAME_MAP", None))
            if not text:
                return None
            sess = None
            pick = getattr(self, "_agent_write_session", None)
            if callable(pick):
                sess = pick()
            if sess is None:
                store = getattr(self, "store", None)
                sess = store.active() if store is not None else None
            if sess is None:
                return None
            rec = {"role": "plan_checklist", "content": text,
                   "items": [dict(x) for x in items if isinstance(x, dict)]}
            sess.messages.append(rec)
            return rec
        except Exception:
            return None

    def _clear_tool_progress(self):
        self._tool_prog_state = {"total": 0, "done": 0, "failed": 0,
                                 "running": "", "log": []}
        # v4.331.0：任务收尾时清单收起；还有没完成的项就提醒一句（不靠模型自述）
        _left = ui_focus.checklist_unfinished(getattr(self, "_plan_items", None),
                                              getattr(self, "_TOOL_NAME_MAP", None))
        self._keep_checklist_record(getattr(self, "_plan_items", None))   # v4.333.0
        self._plan_items = []
        _lbl = getattr(self, "_plan_label", None)
        if _lbl is not None:
            _lbl.setText("")
            _lbl.setVisible(False)
        if _left:
            try:
                toast("任务清单还有 %d 项没完成：%s" % (len(_left), "、".join(_left[:4])),
                      kind="warn")
            except Exception:
                pass
        bar = getattr(self, "_tool_progress", None)
        if bar is not None:
            bar.setVisible(False)

    def _append_live_artifact_chip(self, rel):
        if not rel or getattr(self, "chat_view", None) is None:
            return
        seen = getattr(self, "_live_chip_paths", None)
        if seen is None:
            self._live_chip_paths = seen = set()
        key = str(rel)
        if key in seen:
            return
        html = ui_focus.chip_html([key], restorable=self._artifact_restorable)
        if not html:
            return
        seen.add(key)
        try:
            self.chat_view.append(html)
        except Exception:
            seen.discard(key)

    # v4.332.0：文件芯片「恢复上一版」（用 v4.330 的写前备份）
    def _artifact_restorable(self, rel):
        try:
            import tools as _tools
            path = ui_focus.resolve_artifact(rel, self._artifact_roots())
            return bool(path) and bool(_tools.latest_backup(path))
        except Exception:
            return False

    def _deliverable_restore_btn(self, rel, qss=""):
        """v4.336.0：右侧交付物卡片的「恢复上一版」按钮；没有备份返回 None（不显示）。"""
        try:
            if not self._artifact_restorable(rel):
                return None
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QPushButton
            btn = QPushButton("恢复上一版")
            btn.setFixedHeight(32)
            btn.setCursor(Qt.PointingHandCursor)
            if qss:
                btn.setStyleSheet(qss)
            btn.setToolTip("用写入前的自动备份把这个文件恢复回去（会先显示差异再确认）")
            btn.clicked.connect(lambda _checked=False, r=rel: self._restore_artifact(r))
            return btn
        except Exception:
            return None

    def _restore_artifact(self, rel):
        if getattr(self, "_busy", False):
            toast("任务还在进行，等它结束再恢复", kind="warn")
            return False
        import tools as _tools
        path = ui_focus.resolve_artifact(rel, self._artifact_roots())
        preview = _tools.restore_preview(path) if path else ""
        if not preview:
            toast("没有找到这个文件的备份", kind="warn")
            return False
        try:   # v4.333.0：恢复前记下备份时间，恢复后写进会话记录
            _when = _tools._backup_time_label(_tools.latest_backup(path))
        except Exception:
            _when = ""
        from ui_widgets import ConfirmDialog
        dlg = ConfirmDialog(self)
        title = "恢复上一版：%s" % os.path.basename(path)
        dlg.set_batch(title, [(title, preview)])
        _trust = getattr(dlg, "_trust", None)
        if _trust is not None:   # 这一步跟「少问」无关，不显示那个勾选
            _trust.setChecked(False)
            _trust.setVisible(False)
        dlg.exec()
        if not dlg.result():
            return False
        ok, msg = _tools.restore_backup(path)
        toast(msg, kind="success" if ok else "error")
        try:
            self.status_label.setText(msg)
        except Exception:
            pass
        if ok:   # v4.333.0：会话里留一条记录，模型下一轮才知道文件变回去了
            self._note_file_restored(path, msg, _when)
        return ok

    def _note_file_restored(self, path, msg, when=""):
        """v4.333.0：恢复成功后往当前会话追加 role=file_event。

        界面上显示一行；发给模型时由 ui_msg._build_api_history 挂到上一条回答末尾。
        路径存工作区相对路径（工作区外只存文件名），不把用户名之类带进上下文。
        """
        try:
            store = getattr(self, "store", None)
            sess = store.active() if store is not None else None
            if sess is None:
                return None
            import tools as _tools
            ap = os.path.abspath(path)
            disp = os.path.basename(ap)
            ws = getattr(_tools, "WORKSPACE_DIR", "") or ""
            if ws:
                try:
                    rel = os.path.relpath(ap, os.path.abspath(ws))
                    if not rel.startswith("..") and not os.path.isabs(rel):
                        disp = rel
                except ValueError:   # Windows 不同盘符
                    pass
            rec = {"role": "file_event", "event": "restored", "path_display": disp,
                   "backup_time": str(when or ""), "content": str(msg or "")}
            sess.messages.append(rec)
            try:
                store.save()
            except Exception:
                pass
            view = getattr(self, "chat_view", None)
            fmt = getattr(self, "_fmt_single_message", None)
            if view is not None and callable(fmt):
                try:
                    html = fmt(rec, len(sess.messages) - 1)
                    if html:
                        view.append(html)
                except Exception:
                    pass
            return rec
        except Exception:
            return None

    def _artifact_roots(self):
        roots = []
        for candidate in (
                getattr(config, "PRODUCTS_DIR", ""),
                getattr(config, "WORKSPACE_DIR", ""),
                getattr(config, "APP_DIR", ""),
        ):
            if candidate:
                roots.append(candidate)
        return roots

    def _open_artifact(self, rel, reveal=False):
        path = ui_focus.resolve_artifact(rel, self._artifact_roots())
        if not path or not os.path.exists(path):
            self.status_label.setText("文件不存在：%s" % (path or rel))
            return
        if not reveal:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return
        folder, selected = ui_focus.reveal_target(path)
        if sys.platform.startswith("win") and selected and os.path.isfile(selected):
            try:
                subprocess.Popen(["explorer", "/select,", selected])
                return
            except Exception:
                pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # v4.353.0：键盘可达性——Ctrl+1..9/0 直切导航（顺序 == nav_defs），Ctrl+K 聚焦搜索框。
    def _install_keyboard_shortcuts(self):
        """快捷键 WindowShortcut 上下文；parent=self 随窗口销毁，不用手动清。"""
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QKeySequence, QShortcut
        self._nav_shortcuts = []
        for i in range(len(self.nav_buttons)):
            sc = QShortcut(QKeySequence("Ctrl+%d" % ((i + 1) % 10)), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(lambda idx=i: self._switch_nav(idx))
            self._nav_shortcuts.append(sc)
        sck = QShortcut(QKeySequence("Ctrl+K"), self)
        sck.setContext(Qt.WindowShortcut)
        sck.activated.connect(self._focus_search_box)
        self._nav_shortcuts.append(sck)

    def _focus_search_box(self):
        sb = getattr(self, "search_box", None)
        if sb is not None:
            sb.setFocus()
            sb.selectAll()
