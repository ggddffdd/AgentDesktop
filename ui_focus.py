# -*- coding: utf-8 -*-
"""专注对话的纯逻辑（v4.264.0）。

侧栏分组、人话三档、工具进度文案、产物芯片、确认白话都放这里，
方便不拉起 Qt 就能测。控件接线在 ui_focus_host.FocusChromeMixin，
不改 PermissionEngine.decide 的规则顺序。
"""
import os
import re
from urllib.parse import quote

# 配置键：缺省即关。开了才把工具卡刷进聊天气泡。
SHOW_TOOL_DETAILS_KEY = "show_tool_details_in_chat"

# 顶栏「⋯」里的项（会话管理留在顶栏，不进这里）。
CHAT_OVERFLOW_LABELS = (
    "朗读回复",
    "技能管理",
    "技能市场",
    "工作流",
    "导出对话",
)

# 欢迎卡标题 → 仍可深链的导航名。文件对账没有专用页，不在表里。
WELCOME_PAGE_BY_TITLE = {
    "生成配图": "生图",
    "数字人视频": "数字人",
    "军团编排": "军团",
}

PERSONA_CHAT = "chat"
PERSONA_ASSIST = "assist"
PERSONA_OWN = "own"

# (值, 按钮文案, 一句说明)
PERSONA_CHOICES = (
    (PERSONA_CHAT, "只聊天", "不调用工具，只回答。"),
    (PERSONA_ASSIST, "助手做事（推荐）", "需要时才动手，危险操作会先问你。"),
    (PERSONA_OWN, "尽量自己做", "能做的尽量自己做；装技能、删数据仍会问。"),
)

_ARTIFACT_NAME_HINTS = ("write_file", "image_gen", "screenshot", "save_file",
                        "image", "write", "file", "video")
_PATH_RE = re.compile(
    r"(?P<p>"
    r"(?:[A-Za-z]:[\\/]|/)[^\s\"'<>|*?\n]{1,240}"
    r"\.(?:png|jpe?g|webp|gif|mp4|mov|webm|txt|md|docx|pdf|py|json|html|csv|xlsx|wav|zip)"
    r"|[\w./\\-]{1,240}"
    r"\.(?:png|jpe?g|webp|gif|mp4|mov|webm|txt|md|docx|pdf|json|html|csv|xlsx)"
    r")",
    re.I,
)


def show_tool_details(cfg):
    """在对话里显示工具细节。缺键、空配置都算关。"""
    if not isinstance(cfg, dict):
        return False
    return bool(cfg.get(SHOW_TOOL_DETAILS_KEY, False))


# v4.264 把「助手做事」落成 agent 关 + interactive。升过一次后置位，
# 用户之后在高级五档里关掉 Agent 不会被下次启动写回去。
PERSONA_ASSIST_MIGRATED_KEY = "_mig_v4273_persona_assist"


def state_from_persona(tier):
    """人话档 → (agent_mode, permission_mode)。不认识的档回落到推荐档。

    只聊天 = 工具关 + 仅讨论。助手做事 = 工具开 + 交互（危险操作逐项问）。
    尽量自己做 = 工具开 + 自动。
    """
    if tier == PERSONA_CHAT:
        return False, "discuss"
    if tier == PERSONA_OWN:
        return True, "auto"
    return True, "interactive"


def persona_from_state(agent_mode, permission_mode):
    """现有两个开关 → 人话档。对不上三档时返回空串（界面展示「高级」）。

    agent 关 + interactive 是 v4.264 的旧推荐档：工具关着，又不是「只聊天」。
    不再把它显示成助手做事。启动时 reconcile_persona_cfg 会把已经落盘的那一档升一次。
    """
    agent_on = bool(agent_mode)
    mode = permission_mode or ""
    if mode == "discuss" and not agent_on:
        return PERSONA_CHAT
    if mode == "auto" and agent_on:
        return PERSONA_OWN
    if mode == "interactive" and agent_on:
        return PERSONA_ASSIST
    return ""


def reconcile_persona_cfg(cfg):
    """旧推荐档（agent 关 + interactive，或两个键都还没写）升到助手做事。

    只升一次。只聊天、尽量自己做、免确认旧档，以及升过之后再关掉的 Agent，保持原样。
    返回 True 表示改过 cfg，调用方应落盘。非 dict 返回 False。
    """
    if not isinstance(cfg, dict):
        return False
    if cfg.get(PERSONA_ASSIST_MIGRATED_KEY):
        return False
    agent = bool(cfg.get("agent_mode", False))
    mode = cfg.get("permission_mode") or ""
    skip = bool(cfg.get("agent_skip_confirm", False))
    if not agent and not skip and mode in ("", "interactive"):
        cfg["agent_mode"] = True
        cfg["permission_mode"] = "interactive"
    cfg[PERSONA_ASSIST_MIGRATED_KEY] = True
    return True


def persona_label(tier):
    for key, label, _hint in PERSONA_CHOICES:
        if key == tier:
            return label
    return "高级"


def persona_status(tier):
    label = persona_label(tier)
    for key, _label, hint in PERSONA_CHOICES:
        if key == tier:
            return "模式：%s · %s" % (label, hint)
    return "模式：高级（五档仍生效）"


# v4.331.0：任务清单（多步任务开头建的计划，输入框上方逐项打勾）
CHECKLIST_MARKS = {"done": "✓", "running": "▸", "failed": "✗", "missing": "!", "todo": "○"}
CHECKLIST_NOTES = {"running": "进行中", "failed": "失败了，还在想办法",
                   "missing": "说做好了，但文件不在"}


def _checklist_rows(items):
    rows = []
    for it in items or ():
        if isinstance(it, dict) and it.get("tool"):
            rows.append((str(it["tool"]), str(it.get("state") or "todo")))
    return rows


def checklist_text(items, name_map=None):
    """清单显示文本（纯文本）；空清单返回 ""。工具名换成界面上的中文名。"""
    rows = _checklist_rows(items)
    if not rows:
        return ""
    nm = name_map or {}
    done = sum(1 for _t, s in rows if s == "done")
    lines = ["任务清单 · 完成 %d/%d" % (done, len(rows))]
    for t, s in rows:
        line = "%s %s" % (CHECKLIST_MARKS.get(s, "○"), nm.get(t, t))
        if s in CHECKLIST_NOTES:
            line += "（%s）" % CHECKLIST_NOTES[s]
        lines.append(line)
    return "\n".join(lines)


def checklist_unfinished(items, name_map=None):
    """还没完成的项（中文名）。任务收尾时用来提醒。"""
    nm = name_map or {}
    return [nm.get(t, t) for t, s in _checklist_rows(items) if s != "done"]


def progress_caption(running_name, done, total, failed=0):
    """输入框上方单行。running_name 为空表示这一轮没有进行中的工具。"""
    done = int(done or 0)
    total = int(total or 0)
    failed = int(failed or 0)
    if running_name:
        cur = done + 1
        denom = max(total, cur)
        return "正在：%s (%d/%d)" % (running_name, cur, denom)
    if total > 0 and done >= total:
        if failed:
            return "已结束 · %d 步（%d 失败）" % (done, failed)
        return "做完了 · %d 步" % done
    if total > 0:
        return "正在：处理中 (%d/%d)" % (max(done, 1), total)
    return ""


def page_after_render(has_content, current_index, follow_nav=False):
    """v4.297.0：渲染消息后要不要切主栈页面。返回目标 index，None = 原地不动。

    旧行为把「渲染」和「切页」绑死：只要会话有消息就 setCurrentIndex(1)。
    Agent 每跳一个过程气泡 / 工具卡 / 流式 delta 都会渲染一次，用户点在任何
    模板、工作流、设置页都会被反复拽回对话页。

    现在后台渲染（默认）一律不切；只有用户主动动作显式传 follow_nav=True
    才按老规矩切：有内容 → 对话页(1)，空会话 → 首页(0)。已在目标页不重复切。
    """
    if not follow_nav:
        return None
    if has_content and current_index != 1:
        return 1
    if not has_content and current_index != 0:
        return 0
    return None


def guard_tool_choice(body):
    """v4.298.0：发送前护栏——工具表为空时绝不携带 tool_choice。

    OpenAI 兼容通道会直接 400「tool_choice is only allowed when tools are
    specified」。实测 2026-11-12 14:09:56：`_run_workflow` 的 analyst 节点
    `tools=set()` → my_tools=[]，但 `_agent_call` 仍按工具意图设了 required。
    放在四个 tool_choice 分支之后兜底，路由本身一个字都不用改。
    就地修改并返回 body；坏档原样返回，不抛异常。
    """
    if not isinstance(body, dict):
        return body
    if not body.get("tools"):
        body.pop("tool_choice", None)
    return body


def extract_artifact_paths(name, args, result):
    """从工具参数/结果里抽出看起来像文件的路径。非产物类工具返回空。"""
    name = str(name or "")
    if name and not any(h in name for h in _ARTIFACT_NAME_HINTS):
        return []
    blob_parts = []
    if isinstance(args, dict):
        for key in ("path", "file_path", "output", "save_path", "filename"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                blob_parts.append(val.strip())
    elif args:
        blob_parts.append(str(args))
    if result:
        blob_parts.append(str(result))
    found = []
    for blob in blob_parts:
        for match in _PATH_RE.finditer(blob):
            path = match.group("p").rstrip(".,;，。)")
            if ".write_backups" in path:   # v4.330 回执里的备份路径不是产物
                continue
            if path and path not in found:
                found.append(path)
            if len(found) >= 4:
                return found
    return found


def chip_html(paths, restorable=None):
    """聊天气泡末尾的「打开 / 在文件夹显示」。href 走 app://，由聊天页拦截。

    v4.332.0：restorable(path)->bool 为真时再加「恢复上一版」（有写前备份才显示）。
    """
    items = [p for p in (paths or []) if p]
    if not items:
        return ""
    parts = ['<div class="actions artifact-chips">']
    for path in items[:4]:
        enc = quote(str(path), safe="")
        base = os.path.basename(str(path)) or str(path)
        # 标签里只放文件名，避免把整段路径塞进气泡
        safe = (base.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;"))
        parts.append(
            '<a href="app://openfile/%s">打开 %s</a>'
            '<a href="app://reveal/%s">在文件夹显示</a>' % (enc, safe, enc)
        )
        try:
            _can = bool(restorable(path)) if restorable is not None else False
        except Exception:
            _can = False
        if _can:
            parts.append('<a href="app://restore/%s">恢复上一版</a>' % enc)
    parts.append("</div>")
    return "".join(parts)


def chat_load_failure_copy():
    """聊天页加载失败时的空状态文案：(标题, 说明, 按钮)。"""
    return (
        "聊天页没有加载出来",
        "页面是空白的。点重试再加载一次。",
        "重试",
    )


def confirm_copy(title, detail, force=False):
    """确认框白话。force 时写明「少问也挡不住这一步」。"""
    title = (title or "请确认这一步").strip()
    detail = (detail or "").strip()
    if force:
        note = "这一步不可跳过：即使本会话已经少问，仍要你点一次允许。"
    else:
        note = "允许后才会做。勾选「少问」后，输入区会出现徽章，点徽章可以收回。"
    if note not in detail:
        detail = (detail + "\n\n" + note).strip()
    return title, detail


def resolve_artifact(path, roots):
    """把相对路径对着若干根目录试一遍。找不到也返回一个绝对路径，方便报错。"""
    raw = os.path.expanduser(str(path or "").strip())
    if not raw:
        return ""
    if os.path.isabs(raw) and os.path.exists(raw):
        return os.path.abspath(raw)
    for root in roots or []:
        if not root:
            continue
        cand = raw if os.path.isabs(raw) else os.path.join(root, raw)
        if os.path.exists(cand):
            return os.path.abspath(cand)
    if os.path.isabs(raw):
        return os.path.abspath(raw)
    base = next((r for r in (roots or []) if r), os.getcwd())
    return os.path.abspath(os.path.join(base, raw))


def reveal_target(path):
    """(要打开的文件夹, Windows 下用来 /select 的文件或 None)。"""
    path = os.path.abspath(path)
    if os.path.isdir(path):
        return path, None
    folder = os.path.dirname(path) or path
    return folder, path


# v4.341.0：Agent 收尾状态分类（从 ui.py 外移，守住 ui.py < 9900 行红线）。
# 纯函数：只读 worker 上的结局信号，返回 (暂停原因文案, 非成功终止原因)。
RESUME_PAUSE_LABELS = {
    "total_budget": "任务总时长达到上限",
    "timeout": "本轮执行超时",
    "tool_timeout": "工具执行超时",
    "token_budget": "Token预算达到上限",
    "model_error": "模型调用失败",
    "tool_fail": "工具连续失败",
    "tool_backend_down": "搜索或网页资料源不可用",
    "verify_stalled": "任务核验停滞",
    "max_steps": "单轮步数达到上限",
    "resume_exhausted": "自动续跑轮次用尽",
}


def agent_finish_status(w, stopped=False):
    """返回 (pause_detail, terminal_issue)；terminal_issue 为空表示正常完成。"""
    reason = str(getattr(w, "_resumable_reason", "") or "")
    pause = RESUME_PAUSE_LABELS.get(
        reason, "用户主动暂停" if stopped else "任务暂时中止")
    flags = getattr(w, "_exit_flags", None) or {}
    outcome = str(getattr(w, "_final_outcome", "") or "")
    issue = ""
    if flags.get("question_stopped"):
        issue = "需要补充信息后才能继续"
    elif flags.get("fake_tool_stopped"):
        issue = "检测到虚构工具调用，任务未完成"
    elif flags.get("repeat_converged"):
        issue = "检测到重复循环，任务未完成"
    elif outcome == "tool_failed":
        issue = "工具执行失败，任务未完成"
    elif outcome == "partial" and getattr(w, "_needs_action", False):
        issue = "任务未完整达成"
    elif getattr(w, "_guard_blocked", False):
        issue = "重复工具调用已拦截，任务未完成"
    return pause, issue
