# -*- coding: utf-8 -*-
"""小臭玩AI — Token 压缩器 v4.60

参照 OpenHuman TokenJuice 设计：工具结果进模型前自动清理压缩。
三层规则：
  1. HTML 标签剥离
  2. 连续重复行折叠（v4.323.0：原为全局去重，会改写代码/表格）
  3. 智能截断（在段落边界，保留开头+结尾关键信息）

不丢失关键数据，仅裁剪无效 Token。
"""

import html
import re


# v4.323.0 P1-8：只有「真像 HTML」才剥标签。原实现对任何超长文本都执行
# `<[^>]+>` → 空格，代码里的 `a<b and c>d`、泛型 `List<int>`、日志里的 `<module>` 全被删坏。
_HTML_TAG_RE = re.compile(
    r"</?(?:html|head|body|div|span|p|a|script|style|table|thead|tbody|tr|td|th|li|ul|ol|"
    r"br|img|meta|link|section|article|header|footer|nav|iframe|form|input|button|h[1-6])"
    r"\b[^>]*>", re.I)
_HTML_MIN_TAGS = 5
_RUN_MIN = 3   # 连续相同行至少几行才折叠


def _looks_like_html(text):
    """前 200K 字符里至少 5 个常见 HTML 标签才算 HTML（宁可不剥，不可误剥）。"""
    n = 0
    for _ in _HTML_TAG_RE.finditer(text[:200000]):
        n += 1
        if n >= _HTML_MIN_TAGS:
            return True
    return False


def _collapse_runs(lines, min_run=_RUN_MIN):
    """只折叠**连续**相同的非空行（≥ min_run 行），并注明重复了几次。

    v4.323.0 P1-8：原实现是**全局**去重（seen 集合跨整篇），代码里每个
    `return` / `}` / `else:`、CSV 里每条相同的行都只剩第一次，内容被改写成另一份
    东西却没有任何标记。折叠后保留首行 + 「重复 N 次」说明，信息不丢。
    """
    out = []
    i, n = 0, len(lines)
    while i < n:
        j = i
        while j + 1 < n and lines[j + 1] == lines[i]:
            j += 1
        run = j - i + 1
        if run >= min_run and lines[i].strip():
            out.append(lines[i])
            out.append("…（上一行又连续重复了 %d 次）" % (run - 1))
        else:
            out.extend(lines[i:j + 1])
        i = j + 1
    return out


def compress(text: str, max_chars: int = 4000) -> str:
    """压缩文本，目标 max_chars 字符以内。

    - 只有真像 HTML 时才移除标签/脚本/CSS 并合并空白（v4.323.0 P1-8）
    - 非 HTML：只去行尾空白、合并 3 个以上空行，**保留缩进**
    - 连续 ≥3 行完全相同 → 折叠成一行 + 重复次数（不再全局去重）
    - 超出 max_chars 时：保留开头约 2/3 + 结尾约 1/3，中间插省略说明（含原文长度）
    """
    if not text or len(text) <= max_chars:
        return text
    orig_len = len(text)

    # 1. HTML 才去标签
    if _looks_like_html(text):
        text = re.sub(r'<script[^>]*>.*?</script>', '', text, flags=re.DOTALL | re.I)
        text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.I)
        text = re.sub(r'<[^>]+>', ' ', text)
        text = html.unescape(text)
        text = re.sub(r'[ \t]+', ' ', text)

    # 2. 空白：只去行尾空白、合并多余空行（缩进是代码/表格的结构，不能动）
    text = re.sub(r'[ \t]+\n', '\n', text)
    text = re.sub(r'\n{3,}', '\n\n', text)

    # 3. 连续重复行折叠
    text = '\n'.join(_collapse_runs(text.split('\n')))

    # 4. 如果还是超长 → 智能截断
    if len(text) <= max_chars:
        return text

    reserve = 160  # 给省略说明留位
    head_size = int(max_chars * 0.65)
    tail_size = max(0, max_chars - head_size - reserve)

    head = text[:head_size]
    tail = text[-tail_size:] if tail_size > 0 else ""

    # 对齐到换行
    if '\n' in head[head_size // 2:]:
        head = head.rsplit('\n', 1)[0]
    if tail and '\n' in tail[:tail_size // 2]:
        tail = tail.split('\n', 1)[-1]

    omitted = max(0, len(text) - len(head) - len(tail))
    # v4.323.0 P1-8：原提示「完整结果可通过 read_file 查看」对搜索/命令输出是假话（没有文件可读）
    sep = ("\n\n…[中间省略约 %d 字符（原文共 %d 字符）；需要这部分时请缩小范围重新调用，"
           "例如 read_file 加 offset、换更精确的查询]…\n\n" % (omitted, orig_len))
    result = head + sep + tail

    # 如果还不够短（极端情况），硬截断
    if len(result) > max_chars:
        result = result[:max(0, max_chars - 80)] + "\n…[已截断]"

    return result


def compress_html(html: str, max_chars: int = 4000) -> str:
    """专门处理 HTML 网页内容的压缩：提取正文文本，去导航/广告。"""
    # 去掉 nav/footer/script/style/iframe/header
    for tag in ('nav', 'footer', 'script', 'style', 'iframe', 'header', 'aside'):
        html = re.sub(f'<{tag}[^>]*>.*?</{tag}>', '', html, flags=re.DOTALL | re.I)
    # 提取可见文本
    text = re.sub(r'<[^>]+>', '\n', html)
    text = re.sub(r'&[a-z]+;', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]+', ' ', text)
    return compress(text, max_chars)
