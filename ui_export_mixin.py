# -*- coding: utf-8 -*-
"""ui_export_mixin.py —— ChatWindow 的「富格式导出」族（v4.336.0 从 ui.py 整块外移）

为什么搬：ui.py 到 v4.335.0 是 9968 行，离 10000 行红线（test_task_container_291 D2 等）
只剩 32 行，下一批任何界面改动都会撞线。导出族与界面主流程没有耦合，整块搬走最干净。

搬运规则：方法体与 ui.py 原文**逐字一致**（只换了文件）——这是搬运，不是重写。
入口 `export_session`（保存对话框、选格式、复位「含完整路径」开关）仍留在 ui.py。

依赖的宿主成员（由 ChatWindow 的其它 mixin 提供）：
  _current_skill / _extract_text / _export_who / _export_safe（TaskContainerMixin）/
  AUDIT_WARN_BG / AUDIT_WARN_BORDER（ChatAuditMixin）。
"""
import html as html_mod
from datetime import datetime

from theme_tokens import THEME


class ChatExportMixin:
    """会话导出：Markdown / HTML / PDF / Word。"""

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
