# DESIGN.md — 小臭玩AI（deepseek-desktop）视觉系统说明书

> 本文件是小臭玩AI 桌面端（PySide6 / Qt）的**视觉真源（Single Source of Truth）**。
> 任何 AI agent 或人工改动 UI 时，必须先读此文件，照此生成样式，**禁止凭空发明配色/圆角/字号**。
> 与 `AGENTS.md`（若存在）分工：`AGENTS.md` 管"怎么造（架构/代码）"，本文件管"怎么好看（视觉语言）"。
>
> 范式参考：Google Stitch 提出的 `DESIGN.md` 9 章节结构（2026 年新范式），按小臭的 Qt 现实落地。

---

## 0. 现状与栈约束（务必先看）

- **技术栈**：纯 PySide6 桌面原生应用（非 Web）。视觉通过 `ui.py` 顶部的 `THEME` 字典（Python dict，集中色值）+ 各组件内联 `setStyleSheet(...)`（QSS 字符串）实现。
- **`qt_material` 已弃用**：历史版本用过 qt-material 换肤，现已被手写 `THEME` 字典 + QSS 取代。**源码中无任何 `apply_stylesheet(` 调用，也无 `import qt_material`**。不要在改造时重新引入 qt-material，除非明确要替换整条样式链。
- **深浅主题**：`THEME` 字典注释写着"暗色主题调色板"，但**实际值是浅色（Light）基底**（bg `#F7F8FC`、surface `#FFFFFF`）。这是历史遗留的注释矛盾——**当前落地为浅色，深色为未实现**。凡改动 UI 一律以"浅色基底"为准，不要再被旧注释误导。
- **两套字体栈并存**：
  - 聊天渲染区（QWebEngine / `chat_web`）用 Web 字体栈（见 §3）。
  - 原生 Qt 控件（PySide6 widget）未强制 `font-family`，靠系统默认 + 显式字号；应统一收口到 §3 规定的原生栈。
- **Web 化分支继承**：`digital-twin`（数字分身）与 `video-agent`（视频 Agent）的 Web 版（FastAPI + 前端）**直接复用本文件的颜色 token 与字体/圆角规则**，把 token 平移为 CSS 变量即可，无需重新设计。
- **真源位置**：色值真源 = `ui.py` 的 `THEME` 字典；组件样式散落在各 panel 的 `setStyleSheet` 调用中（这是当前反模式，见 §7）。

---

## 1. Visual Theme & Atmosphere（气质 / 密度 / 设计哲学）

- **气质**：干净、克制、专业。Google Material 衍生风——浅底、白卡、蓝强调，低饱和、无重阴影。
- **密度**：中高密度（信息密集的生产力工具，非营销落地页）。适合多面板 + 长列表。
- **设计哲学**：
  - 用**边框 + 圆角**而非阴影区分层级（扁平化）。
  - 单一主强调蓝（`#1A73E8`），第二强调紫（`#A142F4`）仅用于"审稿/交付"类特殊节点，不滥用。
  - 状态色只来自 danger/ok/warn 三色，不与品牌色混淆。
  - 中文优先，字体清晰可读，不做花哨特效。

---

## 2. Color Palette & Roles（语义色名 + hex + 角色）

> 规则：**所有颜色必须引用 `THEME[key]`，禁止在业务代码里写裸 hex**。下表 `key` 即 `THEME` 字典的键。

### 2.1 中性 / 表面

| 角色 | key | hex | 用途 |
|------|-----|-----|------|
| 工作区底 | `bg` | `#F7F8FC` | 主窗口背景 |
| 侧栏底 | `sidebar` | `#EEF1F8` | 左侧导航栏背景 |
| 卡片/表面 | `surface` / `card` / `panel` | `#FFFFFF` | 浮卡、顶栏、状态条、输入框背景 |
| 次级面板 | `panel2` | `#F1F3F4` | 嵌套面板底 |
| 边框 | `border` | `#E5E7EB` | 卡片/输入框描边 |
| 边框高亮 | `border_highlight` | `#D2D5DA` | hover 描边 |
| 分隔线 | `separator` | `#E5E7EB` | 区域分隔 |

### 2.2 文本

| 角色 | key | hex | 用途 |
|------|-----|-----|------|
| 主文 | `text` | `#202124` | 标题、正文 |
| 次文 | `dim` | `#5F6368` | 说明、副标题 |
| 弱文 | `faint` / `placeholder` / `weak` | `#6B7280` | 占位符、角标、禁用态 |

> **§2.2.1 弱文色对比度（v4.197.0，硬性）**
> 旧值 `#9AA0A6` 在白底只有 **2.64:1**，远低于 WCAG AA 正文要求的 **4.5:1**，
> 而它承载了状态条全部文字、placeholder、角标、时间戳 —— 全项目最大的一处可读性欠账。
> 现统一为 `#6B7280`（**4.83:1**），仍明显浅于主文 `#202124`（16.1:1），层级不丢。
> **改色时不能用"比原来深一点"当判据，必须实算对比度** ——
> `#A0A0A0`（2.61:1）、`#8E8E8E`（3.28:1）看起来都"够深"，其实都不达标。
> 机器守卫：`tests/test_readability_197.py`（真算 WCAG 相对亮度，不是比对 hex 字符串）。

### 2.3 品牌强调

| 角色 | key | hex | 用途 |
|------|-----|-----|------|
| 主强调（蓝） | `accent` | `#1A73E8` | 主按钮、链接、激活项、焦点 |
| 主强调 hover | `accent_hover` | `#1765CC` | 按钮 hover |
| 主强调 pressed | `accent_pressed` | `#155BB5` | 按钮按下 |
| 主强调 禁用 | `accent_disabled` | `#A6C4F0` | 禁用按钮 |
| 第二强调（紫） | `accent2` / `delivery_purple` | `#A142F4` | 审稿/交付类特殊节点 |
| 品红 | `magenta` | `#EC4899` | 交付相关点缀 |
| 链接 | `link` | `#1A73E8` | 文本链接（同主蓝） |

### 2.4 语义状态

| 角色 | key | hex | 用途 |
|------|-----|-----|------|
| 危险 | `danger` | `#EA4335` | 删除、错误、警示 |
| 成功 | `ok` | `#34A853` | 完成、通过 |
| 警告 | `warn` | `#FBBC04` | 进行中、待确认 |
| 工具运行 | `tool_running` | `#FBBC04` | 工具执行中 |
| 工具完成 | `tool_done` | `#34A853` | 工具执行完成 |

### 2.5 聊天气泡

| 角色 | key | hex |
|------|-----|-----|
| 用户气泡底 | `user_bg` | `#E8F0FE` |
| 用户气泡边 | `user_border` | `#C6DAFC` |
| 用户文字 | `user_text` | `#202124` |
| 助手气泡底 | `asst_bg` | `#FFFFFF` |
| 助手气泡边 | `asst_border` | `#E5E7EB` |
| 助手文字 | `asst_text` | `#202124` |

### 2.6 焦点 / 侧栏 / 头像

- 焦点辉光：`focus_glow` = `0 0 0 3px rgba(26,115,232,0.15)`（所有可聚焦控件 hover/focus 时显示蓝环）
- 侧栏 hover：`sidebar_hover` `#E4E8F2`；激活项底 `sidebar_active` `#1A73E8` + 字 `sidebar_active_text` `#FFFFFF` + 左边条 `sidebar_active_bar` `#1A73E8`
- 头像渐变（蓝）：`#4E8FD9 → #2B5FA8`（圆形，圆角 = size/2）
- 助手头像底 `avatar_asst` `#1A73E8`；用户头像底 `avatar_user` `#202124`

### 2.7 欢迎卡（专用，勿外溢）

| key | 值 | 用途 |
|-----|-----|------|
| `card_blue_bg` | `rgba(26,115,232,0.08)` | 蓝卡背景 |
| `card_blue_icon` | `#1A73E8` | 蓝卡图标 |
| `card_green_bg` | `rgba(52,168,83,0.10)` | 绿卡背景 |
| `card_green_icon` | `#34A853` | 绿卡图标 |
| `card_orange_bg` | `rgba(251,188,4,0.12)` | 橙卡背景 |
| `card_orange_icon` | `#FBBC04` | 橙卡图标 |
| `card_purple_bg` | `rgba(162,66,244,0.10)` | 紫卡背景（v4.199.0 新增） |
| `card_purple_icon` | `#A142F4` | 紫卡图标（**同 `accent2`，不许另造色**） |

**欢迎卡不许外溢**：这四组 key 只服务首页欢迎卡，其它面板不得借用。
新增第四色时必须复用已有品牌色（accent/accent2/ok/warn），不许凭空引入新 hex ——
`tests/test_welcome_ia_199.py` D 组在守这条。

### 2.8 渐变（预留 / 兼容，新版默认不用）

- `prism`：虹彩线性渐变（FF6B9D→C44569→F8B500→00D2FF→7B68EE→FF69B4）——**当前未使用**，仅保留兼容。
- `prism_soft`：同色系低透明软渐变——**当前未使用**。

---

## 3. Typography Rules（字体族 + 完整层级表）

### 3.1 字体族

- **Web 渲染区（QWebEngine 聊天）实际栈**：
  `-apple-system, "Segoe UI Variable", "Segoe UI", "Microsoft YaHei", system-ui, sans-serif`
- **原生 Qt 控件（v4.210.2 已收口，说一不二）**：统一 `"Microsoft YaHei", system-ui, sans-serif`。
  - **唯一真源**：`theme_qss.FONT_FAMILY`（族名）/ `theme_qss.FONT_STACK`（QSS 用整串）。
    代码里**禁止**再写裸的 `QFont("Microsoft YaHei", N)` —— 一律 `QFont(FONT_FAMILY, N)`。
  - **落地方式**：`main.py` 在 `QApplication` 之后、建主窗口之前调
    `theme_qss.apply_native_font(app)`，对 `app.font()` 设
    `setFamilies([FONT_FAMILY, "Segoe UI", "sans-serif"])`。**新控件自动继承**，
    不必逐个 `setFont` —— 「靠每个人记得逐个设」正是这条长期停留在「规定」而非「事实」的原因。
  - **为什么这是「零视觉变化」**：本机系统默认族就是 `Microsoft YaHei UI`，它与
    `Microsoft YaHei` 在 12/13/15/20px 下**逐像素相同**（QImage md5 全等、
    `horizontalAdvance` 全等）。收口做的不是换字体，是把「本来就一样」从
    **靠系统默认**变成**我们说了算** —— 换台没装雅黑 UI 的机器，以前会静默回退到别的族。
  - ⚠️ offscreen 平台解析不出这个族名（`exactMatch()` 为 False，两族一起回退到同一兜底字体
    → 像素比对必然「相同」= 假绿）。守卫必须跑**真实平台子进程**，见下方机器守卫。
  - 机器守卫：`tests/test_ui_a11y_2102.py` A 组（A1~A7，含真实平台子进程逐像素比对）。

### 3.2 字号层级（基于现有 setStyleSheet 实测）

| 层级 | 字号 | weight | 用途 |
|------|------|--------|------|
| 微标签 | 12px | 400 | 角标、时间戳、状态小字（v4.197.0：11px → 12px，与次级合并同档） |
| 次级 | 12px | 400 | 提示、滚动条标签、次级说明 |
| 正文/控件 | 13px | 400/500 | **默认值**：正文、按钮文字、输入框 |
| 标题 | 15px | 600 | 区块标题、输入框文字、列表主项 |
| 图标按钮 | 16px | 600 | 纯图标按钮（无文字） |
| 页面大标题 | 20px | 700 | 页面级大标题（v4.182.0 收编 9 处 → `THEME["font_title_xl"]` / `theme_qss.label_title_xl`） |

- 行高：正文 `line-height: 1.6`（Web 区）；原生 QLabel 默认即可。
- **14px 专用值**：仅限主输入框与强调按钮（2026-09-30「分场景归档」决策），token `theme_qss.F["input"]`；标题类（weight≥600）一律归 15px。
- **豁免字号**（不收层级表）：16px=侧栏品牌字；17px=附件胶囊（radius:17 配套）；
  22px=HTML 导出模板（Web 区）；32px=v4.300 欢迎页大标题（展示型特例，旧 28px 已替换）。

**§3.2.1 字号下限与 token 同源（v4.197.0，硬性）**

1. **页面内任何可见文字不得小于 12px。** 11px 在 100%/125% 系统缩放下笔画糊、中英混排尤甚；
   且它只比次级小 1px，多占一档层级却换不来区分度 —— 已与次级合并同档（全项目 41 处归一）。
2. **`ui.THEME['font_*']` 与 `theme_qss.F[...]` 是手写镜像的两份，必须同值。**
   改字号时只改一处不会报错，只会让某些面板悄悄小/大 1px —— 这是最难查的一类漂移。
   机器守卫：`tests/test_readability_197.py`（AST 取出两份字面量字典逐键比对，不 import Qt）。
3. 提高字号时**必须同步检查所在容器的固定高度**：`min-height:12px` 装 12px 字会被裁底
   （本轮 `status_label` 就是这么踩到的，已一并抬到 16px）。

---

## 4. Component Stylings（组件 + 状态）

> 以下为当前各组件内联 QSS 的实测收敛值。改造时**统一引用 `THEME[key]`**，不得改写裸值。

### 4.1 按钮

- **主按钮**：`background:accent; color:#FFFFFF; border:none; border-radius:10px; padding:8px 20px; font-size:13px; font-weight:600;`
  - hover → `accent_hover`；pressed → `accent_pressed`；disabled → `accent_disabled`
- **次级按钮**：`background:transparent; border:1px solid border; border-radius:8px; padding:0 14px; font-size:13px;`
  - hover → `secondary_btn_hover` `#F1F3F4`；pressed → `secondary_btn_press` `#E8EAED`
- **图标按钮**：`background:transparent; border:none; font-size:16px; font-weight:600; border-radius:6px;`

#### 4.1.1 hover 反馈只改一个属性（v4.355.0）

**同一时刻最多只变一个视觉属性。** 边框色和背景色一起跳，观感不是"渐变"而是
"整块变色 + 闪一下"——因为两者是硬切，没有补间。项目按 §11.7-B 不引入
`QPropertyAnimation`，所以"多属性同时硬切"这个反模式没有缓解手段，只能从源头限死。

- **卡片 / 容器**（欢迎页快捷卡、白卡、可点区块）→ **只改 `border-color`**，底色不动。
  - 反例：`欢迎卡` 曾在 `:hover` 里同时写 `border-color:accent` + `background:card_blue_bg`，
    `#FFFFFF` 直接跳到 `rgba(26,115,232,0.08)` 铺一层蓝膜，视觉跳动明显。v4.355.0 已去掉背景那半。
- **列表行 / 菜单项**（无边框，靠底色区分）→ **只改 `background`**，这是既有做法，不用改。
- **主按钮**（实心色块）→ **只改 `background`**（`accent` → `accent_hover`），不动边框。
- 判据：`tests/test_card_hover_355.py` 锁住欢迎卡这一条；新增卡片类 hover 时照此口径写。

**为什么不是加过渡动画解决**：`QGraphicsOpacityEffect + QTimer` 那套（§11.7-B）只适合整体显隐，
用在"边框色渐变"上需要逐帧重设整份 QSS，每帧触发一次全量样式重算，代价远大于收益。
减少同时变化的属性数量，是零成本且和现有决策不冲突的解法。

#### 4.1.2 tooltip 样式的解析规则（v4.356.0 起，v4.357.0 更正）

**Qt 只认「离控件最近的、含 `QToolTip{}` 规则的那一层样式表」**；中间任何一层
`setStyleSheet(...)` 只要没写 QToolTip 规则，查找就在那一层**截断**，不再往上找。

本项目从 `ui.py` 的 `central` / `content` / `right_area` / `main_stack` /
`welcome_page` / `chat_page` 六层容器起，每层都设了 `background:{THEME['bg']}` ——
于是窗口级（ChatWindow 的 setStyleSheet 里那段）和 QApplication 级（`main.py`）
的 QToolTip 规则**全都不生效**，tooltip 回落成纯黑底 `#000000` + 深灰字，几乎看不清。

> ⚠️ v4.356.0 曾把这个现象归因为"控件自己 setStyleSheet 后样式解析下沉"，
> **这条是错的**，已被 v4.357.0 实测推翻：会话行**完全不设样式表**时提示框照样纯黑。
> 真正的截断点是中间那六层容器，与控件自身是否自设样式表无关。

四组真机对照（这是本条规范的证据，别凭直觉改）：

| 改动 | 提示框颜色 | 结论 |
|---|---|---|
| 窗口级规则改成绿色 | 仍是白 | 窗口级不生效 |
| QApplication 级规则改成红色 | 仍是白 | 应用级不生效 |
| 只改控件自己的 `tooltip_qss()` 为绿色 | **变绿** | 只有这一层生效 |
| 会话行完全不设样式表 | **仍是黑** | 与控件自身样式表无关 |

- **规则**：凡带 `setToolTip` 的控件，样式表尾部拼上 `theme_qss.tooltip_qss()`。
  当前在用五处：欢迎页快捷卡、左侧会话行、欢迎页发送按钮、导演台流程步骤标签、
  工具箱技能卡片按钮。
- **唯一真源**：`theme_qss.tooltip_qss()`。别在调用点手写 QToolTip 片段 —— 导演台卡片
  `ui.py:_dv_make_card` 早前手写过一版，是收口前的历史遗留；新增控件一律走函数。
- **别只设 `background`**：Qt 6 里 QToolTip 的圆角与内边距要靠 `border` + `border-radius`
  一起给，只给 background 时圆角消失，变成直角黑框。
- **窗口级与应用级那两条规则不要删**：它们对**有自设样式表的控件**无效，但对"从没
  设过样式表、且祖先链上也没有带 QSS 的容器"的场景仍是兜底。删了没好处。
- **仍未覆盖的**：项目里还有约 50 处「带 tooltip 且自设样式表」的控件没接。它们应当
  都是黑的（同一机制），但没逐个实测，不做承诺。v4.357.0 曾试过"应用级事件过滤器
  统一注入"的全局兜底方案，因无法可靠验证而撤回 —— 参见工作日志。

判据：`tests/test_tooltip_scope_356.py`（25 条）。B6/B7/B8/B9/B10 锁新增三处接线；
C 层是真机渲染像素，并带**裸控件反证**（不拼规则的对照组实测 `edge=#000000 lightness=0`），
确保判据不是负负得正。

### 4.2 输入控件（QLineEdit / QTextEdit / QComboBox）

- `border:1px solid border; border-radius:8px; padding:8px 10px; font-size:13px; color:text;`
- 占位符 `placeholder` `#6B7280`（v4.197.0，见 §2.2.1）
- 焦点：`border:1px solid accent` + `focus_glow` 蓝环
- 输入框操作提示只出现一次；优先放在 placeholder，不再在输入框下方重复占一行。
- 语音识别、工作流和欢迎页建议等外部内容不得静默覆盖未发送草稿；语音结果遇到现有内容时追加并等待用户检查，工作流/欢迎页发送替换前明确确认，建议卡只回填当前可见输入框。

### 4.3 卡片 / 面板

- 背景 `card` `#FFFFFF`；`border:1px solid border; border-radius:8px;`
- 标题 `text` 15px/600；说明 `dim` 13px/`line-height:1.6`

### 4.4 列表行 / 导航项

- 默认透明；hover → `row_hover` `#F7F8FC`（或 `sidebar_hover` `#E4E8F2` 在侧栏）
- **v4.300 激活项**：`card_blue_bg` 浅蓝底 + `accent` 蓝字蓝图标 + 8px 矩形；
  旧 `sidebar_active` 实蓝底白字 24px 大胶囊不再用于侧栏导航。

#### 4.4.1 导航分组（v4.198.0 新增·硬性；v4.300 默认完整展开）

- 导航 10 项分四组：**对话**（仅对话）、**协作**（编排/军团）、
  **创作**（生图/生视频/数字人/导演台）、**系统**（工具/任务/设置）。
  「对话」单独露出，不重复打组标题。协作 / 创作 / 系统仍归入统一分组容器，
  **v4.300 默认完整展开**，用户可点底部「收起」主动精简；欢迎卡和深链仍会自动展开。
  组间距 12px，组标题 `faint` + `font_micro` + `padding-left:12px`。
- **品牌只出现一次**：保留侧栏 Logo + 应用名，顶栏不再重复；侧栏品牌可点击返回欢迎页。
- **铁律：分组是纯视觉的，绝不能改变 `nav_defs` 的顺序。**
  因为 `nav_defs` 顺序 == `main_stack` 页面顺序（`_switch_nav(idx) -> setCurrentIndex(idx+1)`）。
  按「好看」重排 = 军团页静默串页。
- 侧栏直接展示最近会话，不再重复提供会话搜索框；需要查找历史时使用「全部」打开会话管理器。
- 实现方式：分组写成模块级常量 `NAV_GROUPS = ((组名, (成员...)), ...)`，
  渲染时只决定「在哪一项前插组标题」，`enumerate` 出来的 `i` 不受影响。
- 新增导航项必须改**两处**：`nav_defs` 插项 + `NAV_GROUPS` 加成员。
  只改一处 → `tests/test_nav_ia_198.py` A4/A5/A6 判红（A4 抓顺序、A5 抓遗漏、A6 抓多余）。

#### 4.4.2 对话流内容列（v4.344.0）

- 工具记录、整轮任务卡和核验警示统一从助手头像右侧的内容列起排；缩进为头像 30px + 间隔 12px，即 42px。
- 任务卡与核验警示的宽度跟随助手正文列（78%），避免在宽窗口中横跨整个聊天区；统一使用 `--chat-content-indent`，不在各类记录上另设偏移。

#### 4.4.3 对话输入控制区（v4.345.0）

- 模式选择、路由/信任状态与模型选择属于同一组对话控制，收在输入框上方的单一面板内；状态提示作为面板内次级信息，不再拆成独立工具栏。
- 附件、语音、发送及任务停止/续传仍属于输入操作区，与模式和模型设置保持视觉分组。
- 交付物面板将目录打开与归档收进「产物操作」菜单；「清空」保留为独立危险操作，垂直空间优先留给交付物列表。面板宽度允许在 220–340px 内拖动调整，避免固定占宽挤压聊天区。

### 4.5 状态指示 / 标签

- 小标签：`border-radius:6px; padding:2px 6px; font-size:12px;`（危险 `danger` / 成功 `ok` / 警告 `warn` / 紫 `accent2`）
- 工具状态点：`tool_running` `#FBBC04`（黄）/ `tool_done` `#34A853`（绿）

#### 4.5.1 底部状态条（v4.198.0 修订·硬性）

- 高度 **28px**（原 24px 装不下 12px 字 + chip 内边距，字会被上下裁）。
- **状态条只放状态**：连接状态、任务状态条、计费信息。
  **不放操作说明** —— 「Enter 发送 · Shift+Enter 换行」已移入输入框 placeholder
  （用户视线在输入框，说明放那儿才有用；放状态条最右端等于没有）。
- 计费信息（要不要花钱）用 **chip 样式**抬出来：`bg` 底 + `border` 边 +
  `border-radius:10px` + `padding:3px 10px`，字色用 `dim` 而不是 `faint`。
  不能和「● 已连接」一个灰字样式混在一起。

#### 4.5.2 顶栏搜索框（v4.199.0 新增·硬性）

- **placeholder 必须写清作用域**。这条搜索框的实现是「搜当前对话」（`_search_in_chat`），
  不是全局检索。写「搜索对话、文件、工具…」就是在承诺三件事而只兑现一件 ——
  用户搜文件没结果，第一反应是「搜索坏了」而不是「我理解错了」。
  现文案：`搜索当前对话…（Enter 下一处）`；完整快捷键进 tooltip。
- **同理适用于所有"承诺 > 能力"的控件**（看起来是全局搜索其实不是、看起来可编辑
  其实只读）：必须在 placeholder / tooltip 上把边界写出来，不能只改个宽度就算改完。

#### 4.5.3 欢迎页：场景卡与最近对话（v4.199.0 修订·硬性）

- **场景卡承担的是「能力发现」，不是「AI 能做什么」**。
  旧卡「写文章 / 写代码 / 做设计」回答的是通用问题（真要写文章，输入框就在下面，
  不需要一张卡提醒），却把这里唯一该干的活儿挤没了 ——
  文件对账 / 生图 / 数字人视频 / 军团编排这些能力藏得深，不摆在首页等于没有。
- 现为 4 个轻建议（文件对账 / 生成配图 / 数字人视频 / 军团编排），图标复用 `_NAV_ICONS`。
- **v4.300 轻建议规格**：最小宽 180px、高 52px、间距 14px；图标 + 标题 + 短说明同一行，
  不再使用两行迷你说明书或大色块卡片；宽屏四列，窄窗口改为两列，避免卡片横向挤压。
- **`card_data` 与 `prompts` 必须同序等长**：卡按下标取文案，多一张少一张都不报错，
  只会「点了没反应」或「取不到文案」——典型的静默失真，由 A3 条钉死。
- **最近对话归侧栏**：保留两行标题 + 摘要结构（13px/12px、行高 56px），
  显示选中态、支持置顶和右键管理；侧栏不再重复放会话搜索框，完整历史通过「全部」进入会话管理器查找；欢迎页不重复渲染最近对话。
- **快速输入区宽度**：最大 680px；居中布局的输入卡 stretch 权重为 4、两侧各为 1，
  禁止三个等权 stretch 把它挤成可用宽度的三分之一。

---

### 4.6 创作页 / 系统页工作区骨架（v4.301.0·硬性）

- 生图、生视频、数字人、导演台、工具、任务、设置统一使用
  `ui_widgets.build_workspace_shell()`：页头标题 20px、副标题 12px，可选主操作放页头右侧。
- 页面内容边距固定为 **32/28/32/24**，正文区块间距 **16px**；需要滚动的页面由共享骨架
  创建 `QScrollArea`，`widgetResizable=True`，横向滚动条始终关闭。
- 参数与结果分区统一使用 `workspace_card()`：白底、12px 圆角、20/18/20/18 内边距、
  12px 控件间距。骨架只负责布局，不接管业务控件和信号。
- **生成工作台**（生图 / 生视频 / 数字人）：参数区与结果区并排；参数列独立纵向滚动，结果列保持在视口内；长任务状态放在结果列，避免用户滚动配置时看不到进度。
- 数字人参数窄列采用两列选项网格，生成/停止操作独立成行；不得把多个选项与主操作挤在同一横排。
- 小说编排页按“主题 → 参数 → 操作 → 流程进度 → 执行记录”纵向分区；开始/续写/暂停与参数分开，清空操作归入执行记录标题行；正文使用纵向滚动容器，避免低窗口高度压扁参数控件。
- 导演台参数按基础镜头、风格/模式、常用选项分行；增强选项用两列网格折叠展示，开始/停止与项目资料入口分组。
- 军团页项目栏与主工作区留出呼吸间距；项目栏支持在 180–320px 间拖动调整，窄窗口给工作区留出空间；“添加波次”固定在波次列表标题行，不放在列表之后。
- 自动化任务页在列表前给出任务总数/启用数；窄卡片中任务名允许收缩并通过悬停查看全名，编辑/删除入口保持可见。工具箱按分类卡片展示技能名称与简述，宽内容区两列、窄内容区单列。
- 设置页将运行状态与导出操作合并为一张卡片，长表单继续滚动并用章节标题区分基础设置、模型行为和记忆/扩展。
- 模型档位切换同步对应 API Key；启动匹配到档位时优先恢复档位密钥，保存 Key 后立即刷新聊天模型可用状态。切换到无 Key 档位时不得静默沿用已知其他服务商的 Key；自定义端点保留原 Key 时须明确提示核对。
- 数字人、导演台、设置保留滚动正文；导演台底部 `DirectorChatBar` 仍在滚动区之外。
  长说明必须 `setWordWrap(True)`，隐藏步骤页也不许把 `QStackedWidget` 最小宽度撑出视口。
- 导演台对话收起高度 **80px**、展开 **340px**。1280×820 真窗口验收钉住「开始导演」
  底边仍可命中；七页横向滚动溢出均为 0。终稿见 `_dev_history/ui_301_small_*.png`，
  导演台修正终稿为 `_dev_history/ui_301_small_director_final.png`。

### 4.7 循环收尾契约（v4.302.0·硬性）

实机事故：2026-11-14 主会话 39 次工具调用尝试、25 次真执行，回执一直是
「回收站 0 项」，最终 829280/800000 token 预算熔断；同段 87 次模型调用里
82 次带 `tool_choice=required`。

- **required 只管首步**：`ui_routing.count_prior_tool_results()` 只数最后一条真实
  用户消息之后的回执；`ui._agent_call()` 的 `_tool_intent_required` 必须等于
  「有工具意图 且 本轮回执数为 0」。`force_required` / `redo` 是主循环明确强制，
  不并入这个收敛条件。
- **证据计数只认真实删除项**：`_count_recycle_items()` 排除 `desktop.ini` 与
  `$I*` 元数据；不得退回 `len(files)` 一把全算。
- **判重看结果**：`agent_text.outcome_no_progress()` 归一化证据编号 / 时间戳 / 空白后，
  比较最近 3 条带 `name` 的真实工具回执；框架注入的无 `name` 拦截提示不计入。
  白名单 `_IDEMPOTENT_READ` 由 `agent.py` 单一真源传入 mixin，不另抄。
- **核验通过也要早停**：`verified_no_progress_sig()` 在 `verified=True` 且有回执时
  给出签名；`MAX_NO_PROGRESS_STEPS=3` 是比核验未过路径（8 步）更短的阈值。
- **文件红线**：纯判据在 `agent_text.py`，护栏接线在 `agent_exec_mixin.py`，
  `agent.py` 只留一行调用点，保持 < 2400 行。

### 4.8 启动期自动化任务契约（v4.303.0·硬性）

2026-11-14 实机 `Application Hang`（AppHangB1）之后定下三条，都是护栏，不是新功能：

1. **启动安静期**：`ChatWindow.__init__` 记录 `time.monotonic()`；
   `_on_automation_tick` 在 90 秒内只放行 `ACT_REMIND`，`ACT_RUN` 一律跳过。
   判断走 `automation.startup_grace_blocks()` 纯函数，坏值 / 时钟倒退按
   「仍在宽限」保守处理，宁可稍后再跑也不抢启动期主线程。
2. **后台不重建 DOM**：定时执行任务运行期间，`_render_messages` 对
   `follow_nav=False` 的后台渲染直接返回；用户主动点进该会话
   （`follow_nav=True`）仍照常渲染。自动化专属会话全量重建上限 40 条，
   普通会话仍 300 条，落盘历史一条不删，随时可回放。
3. **active 归一化**：启动时若 `store.active_sid` 落在 `auto_` 前缀会话，
   按 `created` 倒序切回最近的普通会话，避免上次卡死遗留的状态让首屏
   再次全量渲染几百条长证据。

三个纯函数集中在 `automation.py`，`ui.py` 只留接线。判据见
`tests/test_startup_grace_303.py`，扰动见 `_perturb/_perturb_startup_grace_303.py`。
v4.297 的模型侧薄投喂视图 `history_for_agent()` 保持不变。

### 4.9 三条安全边界契约（v4.304.0·硬性）

2026-11-20 第三方只读代码审查核实后定下三条 fail-closed 护栏，均为加固、非新功能。
判据集中在独立纯函数模块 `p1_guard_304.py`，`memory_store.py` / `search.py` / `tools.py`
只留接线，任何一处判据失效都有对应扰动用例证明会翻红。

1. **加密记忆解密失败即中止**：`_with_db` 解密 `.enc` 后必须校验 SQLite 头，
   失败直接抛错，不连接、不建表、不回写——原加密文件字节不变。附带把 `conn`
   提到 try 外初始化，避免 connect 失败时 finally 抛 `UnboundLocalError` 掩盖原始错误。
2. **网页抓取只走公网 http/https**：`http_get` 先过 `url_access_policy()`
   （禁止 file:// 与回环/私网/链路本地/保留地址），重定向逐跳复检；
   `read_response_capped()` / `gunzip_capped()` 限制原文 10 MB、解压 20 MB，
   防超大响应与 gzip bomb。搜索引擎内部调用的目标均为公网 URL，不受影响。
3. **运行时文件只读保护 + 精确敏感规则**：`write_file` 用 basename 精确名单
   拒绝 config.json / sessions.json / *.db / 记忆与自动化任务文件；
   `_is_sensitive_file` 从子串黑名单改为「路径组件 + 扩展名 + 精确文件名」，
   消除 secretary_plan.md 误伤，补上 id_ed25519、*.pem、config.json.bak 等漏判。

判据见 `tests/test_p1_guard_304.py`（61 条），扰动见
`_perturb/_perturb_p1_guard_304.py`（9 组）。报告 F-04 技能归一化问题属实但
被 `is_skill_enabled` 的 try/except 兜住、不会崩溃，留待后续随技能模块一并修正。

### 4.10 第二批小改契约（v4.305.0·可复现缺陷）

承接 §4.9，处理同一份审查报告里三个确定性可复现的 P2，均为缺陷修复、非新功能。
判据集中在 `smallfix_guard_305.py`，`config.py` / `tools.py` / `ui.py` 只留接线。

1. **技能名归一化口径唯一（F-04）**：`skill_enabled_decision()` 以注入的
   `normalize_skill_name` 为唯一归一化口径，顺序为「全禁用 → 空名 → 白名单空全放行 →
   归一化后比对」，不吞异常。旧代码把 import 藏在函数内部、`is_skill_enabled`
   用 `try/except` 回退 `.strip()`，归一化静默失效（清单显示启用却加载不了）；
   现去掉吞错分支，带 emoji / 大小写 / 首尾空格的名字在白名单两侧都归一化后比对。
2. **产物快照根与执行 cwd 同根（F-05）**：`artifact_snapshot_root(run_cwd, script_dir)`
   恒返回 `run_cwd`。旧 `tool_run_python` 把脚本写在 `USER_DATA_DIR/workspace`、
   子进程 `cwd=WORKSPACE_DIR`、快照却扫脚本目录，导致模型用相对路径生成的产物
   落在 cwd 而快照抓不到（交付物漏报）。现 before/after 快照与交付物拼接路径
   统一用 `snap_root=run_cwd`，与 legacy 路径既有口径一致（快照全目录约 0.1 s，
   无性能回退）。脚本临时文件在 after 快照前已删除，不会混入差集。
3. **同类单一事件过滤器（F-08）**：`count_event_filter_defs()` 用 AST 统计指定类里
   `eventFilter` 定义数，正常应为 1。旧 `ChatWindow` 有两个同名方法（约 1336 与 4776 行），
   Python 后者静默覆盖前者，使输入框聚焦高亮成为死代码。现合并为唯一一个，
   同时处理 input_box 的 FocusIn/FocusOut 与 search_box 的 Enter/Shift+Enter/Esc。

判据见 `tests/test_smallfix_305.py`（35 条），扰动见
`_perturb/_perturb_smallfix_305.py`（9 组）。真实 Qt 冒烟验证了合并后焦点联动与
搜索快捷键均生效（合并前焦点联动不可用）。

### 4.11 MCP 外部工具可靠性契约（v4.306.0·F-06/F-07 + 隐藏 bug）

承接 §4.10，处理审查报告最后两项 P2，均为缺陷修复、非新功能。判据集中在
`mcp_guard_306.py`，`mcp_client.py` / `config.py` / `main.py` / `ui.py` 只留接线。
大哥机器实际启用了 filesystem MCP server（`npx`），本节缺口均真实影响使用。

1. **stderr 必须被排空（F-06a）**：`stderr_policy()` 只允许 `drain` / `devnull`，
   禁止裸 `subprocess.PIPE` 无人读（写满 4~64KB 管道卡死子进程）。`McpClient._drain_stderr`
   后台线程按行读空 stderr，只保留尾部 64KB（`stderr_tail_kept` 判上限）。
2. **stdin 写必须串行（F-06b）**：`serialized_write_ok()` 要求整条 JSON 的
   `write + flush` 在同一把 `_write_lock` 内。`count_locked_stdin_writes()` 用 AST
   确认 `_send_request` / `_send_notification` 两处 write 都在锁内（应为 2）——
   纯字符串搜 `_write_lock` 会被定义/其他引用骗过，故必须 AST 计数。
3. **结果从 pending 取、不从 event 下标取（隐藏 bug）**：`pending_result()` 返回
   `entry["result"]`。旧代码 `return event["result"]` 对 `threading.Event` 下标访问，
   server 一旦正常回包即抛 `TypeError`（实测复现）——MCP 根本连不上。`count_event_subscript_return`
   用 AST 保证此类写法为 0。
4. **初始化后台化 + 单服务器短预算（F-07）**：`init_should_be_background()` 要求
   后台线程且 QApplication 已建。`config.start_mcp_init_async()` 把整段初始化丢进
   daemon 线程，主线程零阻塞（实测返回 0.007s）；`mcp_init_wait()` 供 UI 状态栏与
   `get_all_tools()` 在取工具前有界等待（实测慢服务器 2s 场景工具不漏）。
   `server_budget_ok` / `split_budget` 把单服务器 initialize+tools/list 总预算收口到
   ≤5s（旧为 30s+30s），杜绝线性叠加导致的启动白屏。

判据见 `tests/test_mcp_guard_306.py`（40 条），扰动见
`_perturb/_perturb_mcp_guard_306.py`（10 组，改坏必红）。假 MCP 子进程实测了
「持续写 10 万行 stderr 仍能回包、5 路并发不写乱、正常回包不崩溃、慢服务器不阻塞启动」。

### 4.12 网络与文件安全边界契约（v4.307.0·第三方验收不通过项）

第三方验收对 v4.306.0 判「不通过」，核心阻断项 F-02 经我方实测复现属实（且比报告
更严重：`download_bytes` 裸 `urlopen` 可读本地文件）。本版全部修复，判据集中在
`security_guard_307.py`（纯函数 + 注入式 resolver，无真实网络 I/O），业务模块只接线。

- **F-02 双层准入**：① 字面层（scheme 白名单 + 主机名规范化去尾随点，`p1_guard_304`）；
  ② DNS 层 `resolve_and_check` 解析全部 A/AAAA，任一回环/私有/链路本地即拒；
  ③ 连接后 `peer_ip_ok` 复核对端 IP 防 DNS rebinding。遇解析失败/无结果一律
  fail-closed。`web_fetch`、`download_bytes`、重定向逐跳统一走同一套；响应 10MB /
  解压 20MB 上限。`localhost.`/`localtest.me`/`127.0.0.1.nip.io` 均解析到回环被实测拦下。
- **F-01 明文库口令窗口**：`_with_db` 在 `.enc` 与明文并存时先验证 `.enc` 能否用当前
  口令解密（`plain_db_decision`），失败 fail-closed 保留两文件，杜绝错误口令重加密。
- **F-03/F-09**：受保护数据库改精确名单（用户普通 `.db` 放行）；`write_file` 临时文件 +
  `os.replace` 原子写。
- **F-04/F-05/F-07**：技能配置异常 fail-closed；legacy 快照根跟随实际 cwd；MCP 预算
  `budget_sec` 真正透传。

判据见 `tests/test_security_guard_307.py`（57 条），扰动见
`_perturb/_perturb_security_307.py`（8 组，改坏必红）。真实本机 HTTP 服务实测了
SSRF 绕过全部被拒、download 本地文件读取被拒、公网域名与 peer 复核不误伤。

### 4.13 边车文件保护与测试隔离契约（v4.308.0·验收残余 P2）

承接 §4.12，第三方验收判「通过」但留两项非阻断残余，本版一并闭合。均为防御加固
与测试卫生、非新功能；判据仍在 `security_guard_307.py`。

- **F-03 残余——SQLite 边车文件**：v4.307 只保护主库精确名单（`memory.db` 等），
  `memory.db-wal/-shm/-journal`、`agent_log.db-wal`、`task_state.db-shm` 仍返回
  False，`write_file` 可写入污染 WAL/SHM 影响 SQLite 恢复。`db_sidecar_protected`
  精确匹配「受保护库名 + 三种边车后缀」，`protected_db_name` 接线；普通库
  `notes.db-wal` 继续放行（不做 `*.db-wal` 一刀切）。经已有的
  `is_protected_runtime_path` 接线自动覆盖，业务模块零改动。
- **测试隔离——`memory.db` 污染真实目录**：验收发现既有 `test_dataloss_fix_186.py`
  只改 `MEMORY_PATH`，而 `append_memory` 的双写会经 `MEMORY_DB_PATH` 落回真实
  用户目录（留证库里全是「新记忆条目B/C」测试行）。改该测试用 `memory_store._configure`
  整体重定向（含 db/salt 路径）。判据 `test_db_isolation_ok` 为 AST 级：要求 main 内
  ≥2 处 `_configure` 且无裸 `MEMORY_PATH` 赋值，改坏任意一处即红。

判据见 `tests/test_security_guard_307.py`（70 条，A 层 +9 / B 层 +4），扰动见
`_perturb/_perturb_security_307.py`（11 组，新增边车名单/接线/测试隔离 3 组，改坏必红）。
冻结包新增 7 个标记（`db_sidecar_protected` 等）均双向验过旧 exe 常量表全缺失。

### 4.14 执行后结算链路契约（v4.309.0·第三方只读审查 P1/P2/P3）

第三方对工具调用链路做只读审查，结论：权限闸门无「拒绝后仍执行」绕过，
全部问题集中在**执行后结算层**——决策正确的调用，结算时却被记成成功。
本版全量整改，判据集中在纯函数模块 `execution_settle_309.py`，业务模块只接线。

- **结构化非成功是唯一口径**：拒绝/取消/停止/崩溃/去重统一构造
  `ToolResult.fail(error_code=DENIED/CANCELLED/STOPPED/CRASH/DUPLICATE_SKIPPED)`。
  既有 `tool_contract.tool_outcome` 单一真源据此判 `ok=False`，证据/账本/
  签名/UI/续跑五处消费自动一致（不再靠结果文案猜成败）。`should_register_sig`
  为签名登记唯一闸门：必须真走过 exec_tool + ok + 非未执行码。
- **账本检查点保真**：`TaskState.checkpoint_state/restore_state` 全字段序列化，
  检查点每步同步；续跑据此恢复，不再重建丢失已用/已败工具（P2-2）。
- **工作流双层**：`_wf_early` 让 guard 早退（缺引擎/拒绝/取消/异常）设未完成；
  `workflow_outcome_ok` 判外层 ok；`node_should_incomplete` 让子代理工具失败
  传播 INCOMPLETE_FLAG，`_finalize_workflow` 按节点终态如实上报。
- **续跑自锁**：`reset_force_after_tool` 每轮复位 force；token 熔断 `_mark_resumable`。
- **结局与收尾**：`infer_outcome_success` 四条件「且」判定 success；超时用
  `duration_over_budget`（配置预算，非硬编码 180）；`should_skip_dependents`
  传播取消下游；`is_ready_with_missing_dep` 对缺失依赖 fail-closed；停止时
  finished 事件必发（卡片不成对会永久转圈）。

拆分红线（`agent.py < 2400`）不抬阈值：新增接线一律外移到 agent_exec_mixin /
agent_task_mixin / execution_settle_309。判据 `tests/test_execution_settle_309.py`
三层（A 纯函数 47 / B 源码接线 / C 内联桩），扰动 8 组改坏必红，
冻结标记 18 个均双向验过旧 exe 常量表全缺失。

### 4.15 执行结算链路收尾（v4.310.0·第三方复验「不通过 · 差 2 P2 + 3 P3」补完）

v4.309.0 落地后第三方以真实路径桩复验，判「不通过」，指出判据未覆盖的
4 个未闭合点（2 项 P2 阻断 + 2 项 P3 非阻断）。本版逐点补完，判据升级为
79 条（B 层加 B20-B23 四条接线判据），扰动扩到 12 组改坏必红：

- **P2-1 未知工作流类型**：`_run_workflow` 的 `else`（非 research_write /
  multi_search）此前只 `_emit_status` 后 `return ""`，外层 `workflow_guard_ok`
  因早退信号为空判 `ok=True` → 假成功。现 `return _wf_early(self, "unexecuted", ...)`，
  与缺引擎/拒绝/取消/异常四分支同口径；`"unexecuted"` 归一到 `NOT_EXECUTED`。
  设计意图本已声明（guard docstring 列「未知类型」为早退），只是此前未接线。
- **P2-2 续跑收尾闸门**：续跑「说做完了」的 `break` 此前没有主循环的
  `_tstate_nudge_now`（账本未达标不再补轮）+ `_loop_summary`（账本小结）两道。
  而续跑入口已调 `_tstate_resume_reset_nudge` 放开 nudge 闸——复位动作接了、
  闸门调用没接，纯死意图。现新增 `_tstate_resume_finish`（task_mixin）镜像
  主循环两道；`should_nudge` 兜底「一轮最多补一次」，不会死循环。
- **P3-1 并发 worker 异常**：`future.result()` 异常时 `_tr=None`，`_tool_outcome`
  退回文案判据，而 `_TOOL_FAIL_MARKS` 无「异常」→ 判成功并登记成功签名。
  现构造 `_unexecuted_result(str(e), "crash")`，与崩溃分支同口径。
- **P3-2 串行决策异常卡片转圈**：`engine.decide` 抛异常时卡片已发 `started`、
  缺 `finished` → UI 永久 running。现 `_emit_tool_started/_finished` 维护
  「已开始未结束」卡片序号集，`_safe_exec_tool_calls` 异常兜底经
  `_close_open_tool_cards` 逐张补发失败收尾。

拆分红线保持 `agent.py < 2400`（本版 2396），P2-2 的闸门与小结外移为
`_tstate_resume_finish`，不抬阈值。P3-3（AgentNode 全失败才 incomplete 的
取舍）保持 fail-closed，未改语义。

### 4.16 异常兜底收卡（v4.311.0·第三方复验「只剩卡片收尾未生效」补完）

第三方对 v4.310.0 复验判「只剩 1 项：卡片收尾修复未生效」。事件确实发了，
但补发 `finished` 时把卡片名写死为 `（工具异常）`；UI `_on_tool_finished`
要求 `rec["name"] == name` 才原位替换（`ui_agent_events_mixin.py:28`），名字
不等 → 走 else 分支新建一张 done 卡（`ui_seq+1`）、原 `live-tool` 仍是
running。本版：

- **`_tool_open_cards` 由 `set` 改 `{idx: name}`**：`_emit_tool_started` 记
  `_open[idx] = name`，`_close_open_tool_cards` 按登记原名
  `_emit_tool_finished(_nm, ...)` 补发 → UI 原位替换匹配，不再新建假卡。
- **判据补强**：B23b（`{idx:name}` + 原名补发，对 v4.310.0 旧源码必红）、
  B24（续跑闸门传 `self._tstate` 而非模块形参）；扰动扩到 14 组改坏必红。
- 行为级 harness：`_close_open_tool_cards({1:"run_python",5:"web_search"})`
  补发带原名、`ok=False`、集合清空。

### 4.17 AgentNode 判定放宽（v4.312.0·P3-3 定性优化）

v4.309.0 曾为防「工具抛异常、模型口头说『报告已完成』→ 假成功」把
`node_should_incomplete` 定为 fail-closed：本轮**任一工具失败** → 节点
INCOMPLETE。第三方复验指出其副作用：**「失败一次后换法成功并交付」的节点
被误标未完整**。2026-11-20 大哥定性为非本次范围、留待后续，后拍板直接优化。
本版把判据从「有失败即不完整」放宽为「**以是否真正交付正文为核心**」：

- 模型交付了非空正文（换法成功并交付）→ 认完整，不再因中途一次工具失败误标；
- 仍保留三条防线：模型调用本身失败 → INCOMPLETE；有工具调用且失败 > 0
  **且无正文交付** → INCOMPLETE；无任何工具调用且无正文 → INCOMPLETE。
- 判据：A23 反转（失败+有正文 → 完整）、新增 A23b（失败+无正文 → 不完整）；
  扰动加 2 组改坏必红（恢复旧 fail-closed → A23 红；反向误写 → A23b 红）。

### 4.18 连接后复核须感知系统代理（v4.313.0·F-02 的代理误伤修复·硬性）

v4.307.0 为防 DNS rebinding 加了「连接后复核对端 IP」：`http_get` /
`download_bytes` 取 `getpeername()`，不是公网地址就拒。这条判据**假设直连**。
Windows 上 `urllib` 会自动采用注册表系统代理（`ProxyServer`，如 Clash 的
`127.0.0.1:7890`）——此时 `getpeername()` 返回的是**代理进程地址**而非目标
主机地址，peer 与目标 host 毫无关系。后果实测：bing / baidu / sogou /
duckduckgo / wikipedia 等 7 个搜索后端被同一句
`web_fetch 拒绝：连接对端地址未通过复核（'127.0.0.1'）` 全灭，模型只能降级
浏览器兜底（CDP 又 ECONNREFUSED）→ 定时任务连续失败。

本版把复核改为**代理感知**：

- 新增纯函数 `configured_proxy_hosts(proxies)`：从 `urllib.request.getproxies()`
  （与 urllib 同源：环境变量 + Windows 注册表）用 `urlsplit` 取 hostname，
  自动剥离 scheme / 凭据 / 端口 / 路径，再走 `normalize_host` 统一 IPv6 方括号。
  `no_proxy` 不是出口地址，跳过；取不到一律空集。
- `peer_ip_ok(peer_ip, proxy_hosts=())` 增第二参：peer 是公网 → 放行；peer 落
  回环/私网 → **仅当它恰好等于本机配置的代理出口地址**才放行（用户自配的本地
  可信出口）；否则仍按公网要求 fail-closed。第二参默认空集，向后兼容。
- `search.py` 新增 `_proxy_exit_hosts()`（异常一律空集），`http_get` 与
  `download_bytes` 两处接线都传它。

**防线不削弱**：host 级安全性仍在 `resolve_and_check` 用真实 DNS 校验（file://
由 scheme 白名单挡、目标 host 是内网由 `host_name_is_forbidden` 挡），代理出口
放行只豁免「peer 与目标 host 无关」这一层；peer 不等于任何代理地址的内网地址
仍被拒，DNS rebinding 语义完全不变。

判据：A19b-A19l（11 条纯函数）+ B19-B21（3 条接线），旧源码下 13 条全红；
扰动加 3 组改坏必红（丢白名单放行 → A19b 红；接线丢白名单 → B19 红；
代理表取错来源 → B20 红），全套 14 组。

### 4.19 memory.db 缺表必须自愈（v4.314.0·记忆搜索层静默失效修复·硬性）

`memory.md` 是长期记忆的**唯一主源**，`memory.db` 只是它的 SQLite/FTS5 搜索索引。
但索引层一旦缺表，旧代码会让整条搜索链**静默失效**——事故现场
（2026-11-20 22:46:21，大哥桌面 `debug.log`）：

    memory_store 同步SQLite失败: no such table: memories
    memory_store FTS5 搜索失败: no such table: memories_fts

`memory.db` 是 **0 字节空库**（无 SQLite header、无 `memories` 表）。调用链
`search_memory()` → `_sync_md_to_db()` → `SELECT COUNT(*) FROM memories`
直接崩；异常被 catch 成一行 `WARNING`，用户看到的是「搜索没有结果」，
而主源里 200 条真实记忆完好无损。**这种失效最危险：不报错，只是悄悄没用。**

根因不是「库被清空」，而是**没有任何路径负责在缺表时重建表**：旧代码里只有
`_ensure_db()` 会调 `_create_tables`，而 `_sync_md_to_db`（搜索主路径）自身
不建表、也没人兜底 → 缺表即永久不自愈。

本版把自愈**下沉到 `_with_db` 单点**（所有 DB 访问都经过它）：

- 打开连接后查一次 `sqlite_master` 是否存在 `memories` 表，缺则就地
  `_create_tables(conn)` 重建主表 + FTS 虚拟表 + 双向触发器。
- 查 `sqlite_master` 是**内存操作**（不读数据页），微秒级，不违背
  `_DB_READY` 的省开销设计；也不新增调用点，天然覆盖 `_sync_md_to_db` /
  `_db_append` / `_db_replace_by_topic` / FTS 查询四条路径。
- **幂等**：表已存在则跳过，健康库的条数不缩水、文件不被清空、旧记忆仍可检索。
  加密模式下同样生效（建表发生在明文工作副本上，随后照常加密回写）。
- **主源优先**：`memory.db` 丢了不丢数据——`_sync_md_to_db` 本就会从
  `memory.md` 把条目重新灌进索引。所以「重建索引」是安全动作，「删库」才是。

判据：A 层 19 条跑真实事故场景（0 字节空库 + 主源有条目 → 索引必须从主源重建；
直测 SQLite 索引层而非搜索命中数，否则 `search_memory` 的中文子串兜底会把
「FTS 崩了」伪装成「命中了」造成假绿），B 层 6 条钉源码契约（自愈检查必须真在
`sqlite3.connect` 之后、`fn(conn)` 之前，防止有人只在 `_sync_md_to_db` 里局部
补 `_ensure_db()` 让判据看起来过了）。旧源码下 9 条全红；扰动 4 组改坏必红
（删自愈块 → A3 红；建表变空操作 → A5 红；加密模式绕过 → A17 红；建表挪到
`return` 之后不可达 → A4 红）。

### 4.20 降级自动拉起 Edge 必须真正脱离父进程（v4.315.0·CDP 调试端口可靠性·硬性）

`browser_control_tools._ensure_cdp` 负责「9222 不通时自动拉起带
`--remote-debugging-port` 的 Edge 调试实例」（专属 profile
`%LOCALAPPDATA%\小臭玩AI\cdp_edge_profile`，与用户真实 Edge 不抢锁、互不影响）。
它原本用 `CREATE_NEW_PROCESS_GROUP` 作为 Popen 的 `creationflags`。

**该标志只建新进程组，不脱离父进程生命周期**。实测（2026-11-21）：
父进程（一次性子进程，如定时任务脚本）退出后，拉起的 Edge 调试实例跟着死，
9222 从就绪掉回 `ECONNREFUSED`（`_cdp_ready` False、`debug_instances` 归 0）。
app 常驻时无碍，但任何子进程调用自动开启调试端口都不可靠。

本版加固：`creationflags` 改为 `CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS(0x8)`。
对比实验：

- 改前（仅 `CREATE_NEW_PROCESS_GROUP`）：父进程退出 → 9222 `ready=False`。
- 改后（`| DETACHED_PROCESS`）：父进程退出 → Edge 独立存活、9222 `ready=True`。

判据：A 层 5 条（mock Popen 捕获 `creationflags`：必须含 0x8、必须是合并而非覆盖、
Popen 异常仍返回 `(False, '自动启动 Edge 失败…')`、9222 已通时短路不调 Popen；
flags 非 int（扰动成 tuple）时判 FAIL 不崩），B 层 3 条钉源码契约（含 0x8 常量、
`CREATE_NEW_PROCESS_GROUP | 0x00000008` 合并形式、位于 `if os.name == "nt"` 分支内）。
旧源码下 5 条先红；扰动 3 组改坏必红（删 DETACHED → A1 红；丢进程组 → A5 红；
合并改逗号 → B2 红）。

## 4.21 主线程卡死自证 watchdog（v4.316.0·纯可观测·零行为变化）

2026-11-21 现场：自动化任务中 app 主线程停响应，Windows `Application Hang(1002)` / WER `AppHangB1` 强关，最后日志停在四阶段 `_loop_summary` 之后。WER 对冻结包无符号、抓不到 Python 栈，无法定位卡点——**没有栈证据就不猜根因、不盲改核心路径**（项目铁律）。本版只补「下次卡死自证」能力。

**架构**（新增 `hang_watchdog.py`，main.py 两处接线）：

- 主线程：QApplication 建好后装 1s QTimer 接 `hang_watchdog.beat`，刷新单调时钟心跳；定时器挂到 app 上保活防 GC 腰斩。
- watchdog：daemon 线程每 1s 查心跳年龄；`is_hung` 用 `>=` 边界语义（边界也算卡死）。
- dump：超阈值（默认 20s）调 `faulthandler.dump_traceback(file=..., all_threads=True)` —— **必须 all_threads=True**，否则只能抓到 watchdog 线程自己的栈；独立日志 `USER_DATA_DIR/logs/hang_traceback.log`，`REPEAT_DUMP_SEC=30` 防日志爆炸。
- `faulthandler.enable(file=...)` 让致命信号也写同一文件；`uninstall()` 在 `app.exec()` 返回后幂等调用，先 `disable()` 再关句柄。

**为什么不用 `dump_traceback_later`**：它需要主线程喂狗 cancel+re-arm，且 repeat=True 无法随心跳恢复自动静默；自写 watchdog + 单调时钟更可控、判据更好测。

**判据 19/0 + 扰动 5/5**：A 层 mock faulthandler 验边界语义/幂等/tick dump/防爆炸；B 层 7 条源码契约。扰动覆盖：边界 `>=`→`>`、`all_threads` 改 False、删心跳接线、daemon 改 False、`faulthandler.enable(file=)` 去掉 file。**踩坑**：B 层字面量探针两度假绿——`daemon=True` / `faulthandler.enable(file=...)` 在模块 docstring 里也出现，全局子串匹配被注释文本满足；改为行首锚定正则 + 改写 docstring 示例后，5 组全部改坏必红。

## 4.22 自动化任务双止损：verify 早停 + 收尾静音 + 会话上限（v4.317.0）

2026-11-21 两次 AppHang（12:26 / 13:07）暴露三条独立问题链，各自止损、互不耦合：

**① verify 空转早停（agent_text.py + agent.py）**。v4.298 的 `MAX_VERIFY_STALL_STEPS=8` 要求「未满足项一字不变」，但现场每步工具回执 `error_code` 不同（UNVERIFIED_OUTCOME / INFERRED）、补做话术不同 → 签名每步都变 → 早停从未触发，任务空转到耗尽预算判失败（`automation_tasks.json` 记「一直卡在核验没进展」）。新增 `verify_fail_streak(prev, verified, has_report)`：`verified=True` 或无核验记录归零，否则 +1；`MAX_VERIFY_FAIL_STREAK=6`。早停条件改为「原判据 OR 新计数器」，旧判据保留（项目铁律：改判据不删判据）。

**② 自动化收尾静音（automation.py + ui.py）**。`_finish_automation_run → _notify_task_done` 原本会起 `_TTSWorker` 并在主线程 `QMediaPlayer.play()`；两次 WER 模块列表都载入音频栈（MMDevAPI / AUDIOSES / wdmaud2 / ResampleDmo）与蓝牙栈（bthprops.cpl / bluetoothapis.dll）。自动化无人值守，语音无听众却把主线程拖进音频设备调用。新增 `should_speak_on_finish(speech_enabled, degraded, is_automation)`，`_notify_task_done` 以 `is_automation=True` 守门恒不发语音；普通对话 `_speak` 走同一纯函数的 `is_automation=False` 分支，行为不变。

**③ auto 会话上限（session.py）**。auto_ 专属会话无上限膨胀（实测 636/678 条），落盘/审计/渲染全量扫，加剧收尾主线程重活。`SessionStore.save()` 落盘前对每个会话调 `trim_auto_session`，只裁 auto_ 前缀：留首条（任务目标）+ 最近 cap-1 条，砍中间旧回执；`MAX_AUTO_SESSION_MSGS=200`。普通会话 `startswith` 不匹配直接原样返回、删除 0，用户历史一条不删。裁剪量写日志可追溯。

**为什么 watchdog（v4.316）这次没自证**：`hang_traceback.log` 0 字节。对照实验证明纯 Python 死循环时 watchdog 能 dump（724 字节）；真实现场 0 字节 → 主线程卡在持 GIL 不释放的 C 层调用，watchdog 线程与 faulthandler 都要 GIL 才能 dump，一起被饿死。faulthandler 系（含 dump_traceback_later）对该场景天然无解，需外部进程（procdump / py-spy）才能抓原生栈。本版不改 watchdog，直接对三条强线索止损。

**判据 25/0 + 扰动 6/6**：A 层 18 条纯函数行为（边界/幂等/只动 auto），B 层 7 条源码契约。**踩坑**：B 层最初用全局子串查 `verify_fail_streak(` / `should_speak_on_finish(` / `trim_auto_session(`，扰动改坏调用行后因「函数定义处仍有该字符串」而假绿（3/6）；改为语义锚定（赋值行 / `if not ...(` / `= trim_auto_session(_sid`）后 6/6 真红，与 v4.316 同类坑。

## 4.23 纯查询工具的结局契约（v4.318.0）

- **问题**：只读查询工具（sys_info/log_query 等）的返回正文常含「失败/错误」字样（能力清单里的失败提示、日志正文里的 ERROR 记录）。若结果归一靠中文子串猜成败（`"失败" not in s and "错误" not in s`），就会出现「查到了完整结果却被判调用失败」的假故障噪声，误导后续排查。
- **护栏**：对「无副作用、返回值即结果」的纯查询工具登记 outcome 契约，用**结构性真实信号**判定，不看文案：exec_tool 中 handler 抛异常走 `_reject`（ToolResult.fail），进不到契约；能带 3-tuple 到达契约的查询必然正常执行完成，非空字符串即成功（"（无匹配日志）"这类空结果也是合法成功）。
- **边界**：契约函数不得对 msg 做中文子串/前缀匹配——那是把 `_infer_ok` 反模式换个地方复活。`_infer_ok` 全局兜底刻意保留（82 个未登记工具依赖），本护栏只覆盖明确无关的纯查询工具。

## 4.24 记忆层改造第一批：溯源 / changelog / 合并淘汰（v4.319.0）

本轮三项均为后端数据层工程决定，不改任何视觉表现。依据《小臭记忆层改造工单 2026-11-21》，只做低风险第一批，P1-2（jieba+BM25+RRF）、P2-1（段落级增量）、P3-2（召回注入改隐藏注记）留待后续批次。

- **溯源四件套（P1-1）**：RAG chunk 增 `type/entity_id/indexed_at/source_mtime`，旧索引加载时纯函数归一补默认值——向后兼容优先，不触碰已有 embedding。
- **changelog 独立落盘（P3-1）**：变更历史写 `memory_changelog.jsonl`，与 memory.md 主源解耦，避免动主源字节结构（为 P3-2「system prompt 缓存前缀稳定」预留）。Agent 只读，写接口仅内部变更点调用。
- **合并代替硬裁（P2-2）**：记忆超限不再删最老，而是合并成带日期区间的摘要条目 + 原条目归档——从「丢信息」改为「可追溯压缩」。

## 4.25 记忆层改造第二批：双通路检索 / 幂等增量 / 隐藏注记（v4.320.0）

本轮三项均后端数据层工程决定，不改视觉表现。延续第一批，依据同一工单。

- **检索双通路（P1-2）**：BM25 + 余弦 RRF 融合；embedding 挂了 BM25 单独兜底——「检索双通路，embedding 挂了有兜底」是工单设计原则的直接落地。jieba 有单字兜底，依赖缺失不让检索失效。
- **幂等增量（P2-1）**：按 chunk 文本 hash 复用，未变段 id+embedding 不动；「模型提议、代码落地，模型永不直写记忆」——增量规划是纯函数，落盘由代码执行。
- **隐藏注记（P3-2）**：召回走 prompt_cache 的 CONTEXT_MARK（附历史末尾、不进 system prompt、带 _internal 标记），system prompt 稳定前缀不含动态记忆；注入 ≤3000 字符 + 来源标注。

## 5. Layout Principles（间距 / 网格 / 留白）

- **v4.200.0：token 已立**（不再是建议）。空白处的荒罢了三年，现在有真身了。

| token | 值 | 用途 |
|-------|-----|------|
| xs | 4px | 紧凑间隙、角标内边距 |
| sm | 8px | 控件内边距、行间隙 |
| md | 12px | 区块内边距、卡片 padding |
| lg | 16px | 面板 padding、区块间距 |
| xl | 20px | 主按钮横向 padding、大间隙 |
| xxl | 24px | 页面级留白（对话/弹窗外边距） |

取值依据：全量扫描 ui.py + 各 panel 的 `padding`/`margin`/`setSpacing` 裸值频次，
4/8/12/16/20/24 是非 0 值的绝大多数；32 出现 12 次但都是区块级大留白，不进基座六档。

### 5.1 落地姿势（必须照做，否则等于没立）

- **真源只有一份**：写在 `ui.py` 的 `THEME['space_*']`（int）。`theme_qss.S` 是
  **派生**（`{k: THEME['space_'+k]}`），不是第二份手写字典 —— 这是刻意避开了
  v4.197.0 字号那层的坑（F 与 THEME.font_* 手写镜像，靠探针事后比对）。
- **int 与 str 分家**：layout 的 `setSpacing/setContentsMargins` 要 int → 用 `S[key]`；
  拼 QSS 的 `padding/margin` 要带单位 → 用 `gap(key)` 返回 `'16px'`。
  不要在调用处写 `f"{16}px"`，那等于又造了一份字面量。
- **存量不一次性重写**：300 处 `setStyleSheet` 按「改到哪个模块顺手 token 化哪个」
  推进，一次性重写风险远大于收益。

> ⚠️ 运维提醒：`theme_qss.py` 相对 HEAD 常有新增内容，任何
> `git checkout HEAD -- theme_qss.py` 会把间距 token 层连根拔掉
> （v4.200.0 开发时因此丢过一次 S/gap）。要回滚请用本地备份副本。

- **留白哲学**：卡片内 padding ≥ 12px；区块之间 ≥ 16px；不挤不空，信息密集但不压迫。

---

## 6. Depth & Elevation（阴影 / 表面层级）

- **现状**：扁平化。几乎无 `box-shadow`，层级靠 `1px border` + `border-radius` + 底色深浅区分。
- **焦点态**是唯一的"辉光"：`focus_glow` = `0 0 0 3px rgba(26,115,232,0.15)`。
- **规定**：
  - 不要用重阴影堆叠层数（会破坏"干净克制"气质）。
  - 浮层（弹窗/下拉）可用一层极淡阴影（`0 4px 16px rgba(0,0,0,0.08)`）做轻微抬升，但不强制。
  - 表面层级顺序：bg（最底）< panel2 < card/surface（白卡浮起）< 焦点/激活项（蓝）。

---

## 7. Do's and Don'ts（反模式护栏）

### DO
- ✅ 所有颜色引用 `THEME[key]`，不写裸 hex。
- ✅ **标签类样式一律调 `theme_qss.label_*()`**（micro/second/body/title/title_xl），
  不手写 `f"color:{THEME['dim']};font-size:12px;"`（v4.200.0 已全量收口 98 处）。
- ✅ 间距用 `S[key]`（layout，int）或 `gap(key)`（QSS，带 px），见 §5.1。
- ✅ 新增/改造控件显式设字体族 `"Microsoft YaHei", system-ui, sans-serif` 与 §3.2 字号。
- ✅ 圆角只用三档：6px（小）/ 8px（标准）/ 10px（大）。
- ✅ **矩形元素**（卡片 / 面板 / 按钮 / 标签 / 输入框）严格遵守上面三档。
- ✅ **圆形与胶囊是一类独立造型，不套三档**（见下方 §7.1 豁免清单）。
- ✅ 状态色只用 danger/ok/warn，品牌色只用 accent/accent2。
- ✅ 中文 UI 一律中文文案，字体清晰。

### DON'T
- ❌ **在业务代码里硬编码 hex**（现状 §4/§5 散落大量裸值，是待清理的反模式，不要新增）。
- ❌ 被 `THEME` 字典顶部"暗色主题"注释误导——**当前是浅色基底**。
- ❌ 重新引入 `qt_material` 而不先移除 `THEME` 整条链。
- ❌ 引入超出 accent/accent2/danger/ok/warn/magenta 之外的新颜色（除非经本文件评审追加）。
- ❌ 圆角/间距"随手写"——不遵守三档圆角与 §5 间距 token。
- ❌ **把胶囊/圆形按三档"归正"**（会把发送/停止按钮压成圆角方块、头像变方，
     是事故级视觉回退——改前先查 §7.1 豁免清单）。
- ❌ 用重阴影做层级（破坏扁平克制气质）。
- ❌ **把收好的 `label_*()` 再展开成内联 QSS**——`tests/test_tokens_200.py` 的
  C1 会红（残留裸写必须为 0）。
- ❌ 把 Web 版（HTML/CSS）的 DESIGN.md 方法直接套到 Qt 原生控件——Qt 用 QSS/THEME，不是 CSS 变量。

---

### 7.1 圆角豁免清单（v4.181.1 确立）

三档圆角管的是**矩形元素**。以下三类不套三档，**任何"圆角归一"脚本或改动都必须跳过**：

| 类别 | 规则 | 现存实例 |
|---|---|---|
| **圆形** | `radius = 尺寸 ÷ 2` | 头像（`{size // 2}px` 动态）、6×6 状态点 `3px`、8×8 状态点 `4px`、26px 缩略图 `13px` |
| **胶囊** | `radius = 高度 ÷ 2` | 34px 发送/停止/录音按钮 `17px`、44px 徽章 `22px`、36px 搜索框 `18px`、32px 输入卡 `16px`、28px 步骤徽章与**聊天气泡** `14px`、自动化 badge `9px` |

> v4.300.0：侧栏导航按新设计从 24px 大胶囊改为 8px 矩形选中态；它不是圆形按钮，
> 不再列入胶囊豁免。34px 圆形发送钮等真正圆形/胶囊元素仍按本表保护。
> v4.301.0：仅 §4.6 的 `workspaceCard` 与导演参数白卡使用登记过的 12px 矩形圆角；
> 这不是开放第四档，其它矩形仍只准 6/8/10px，守卫逐文件点名防扩散。
> v4.347.0：工具箱分类卡片（`ui.py`）与军团项目栏卡片（`legion_ui.py`）同属 §4.6 白卡，
> 按同一制度逐文件登记 12px；仍非开放第四档。
| **滚动条** | §10 明文：细滚动条宽 6px、**圆角 3px** | `ui.py` thumb `3px` / handle `4px`；`chat_web.py` thumb `5px` |

**依据**：§2 头像条目已写明「圆形，圆角 = size/2」；§10 明文规定滚动条圆角。
**代价**：误把胶囊归成 6/8/10 会把按钮压成圆角方块、头像变方，是事故级视觉回退。

**误改守卫**：`tests/test_radius_norm.py` 会扫描全项目圆角，
断言「矩形元素不得出现三档外的值」，同时断言上述豁免项**保持在豁免值**。

> **v4.206.0 补充**：44px 徽章的真源从 `ui.py` 搬进了 `theme_qss.empty_badge()`
> （空状态组件化，§12），圆角写成 `size // 2` 的计算式而不是字面量 `22px`。
> 所以它不再出现在"按文件扫字面量"的那张表里 —— 守卫改到 `test_radius_norm.py`
> 的 2b 段，扫"工厂表达式 + `BADGE_SIZE = 44`"两处，语义等价。
> 胶囊/圆形的语义一条没变，只是**真源换了地方**。

---

## 8. Responsive Behavior（Qt 桌面适配）

- **无传统 Web 断点**。桌面窗口为主，关键适配点：
  - **高 DPI**：程序应启用 `Qt.AA_EnableHighDpiScaling`（Qt6 默认开），QSS 用 px 即可自动缩放。
  - **最小窗口**：建议主窗口 min width ≥ 960px；窄于该值时侧栏可折叠为图标。
  - **侧栏折叠（v4.198.0 已落地）**：窗口宽度 `< NAV_COLLAPSE_WIDTH(1100)` 自动收成
    64px 图标栏（`NAV_COLLAPSED_W`），≥ 该值恢复 256px（`NAV_EXPANDED_W`）。
    纯视觉切换：不动页面栈、不动导航下标。实现要求两条 ——
    ① 必须有**状态短路**（`_nav_collapsed` 比对），否则拖动边框每帧重排会卡；
    ② 折叠时**文字必须隐藏**（组标题 / 导航文字 / Logo 名 / 用户名），
    否则 64px 栏里文字被裁。守卫见 `tests/test_nav_ia_198.py` B 组、D 组。
  - **触控目标**：可点击控件最小 28–32px 高（按钮 padding 已满足）；图标按钮至少 32×32。
  - **顶栏搜索框可伸缩（v4.199.0 已落地）**：`setFixedHeight(36)` +
    `setMinimumWidth(200)` / `setMaximumWidth(480)`，按下标带 `stretch=1` 加入布局，
    与右侧 `addStretch(1)` 对半分剩余空间。
    ⚠️ **不许再写 `setFixedSize(480,36)`** —— 顶栏里 Logo/头像/三个系统按钮的必需宽度约
    320px，写死 480 会让窗口一窄就挤出可视区。守卫见 `tests/test_welcome_ia_199.py` B 组。
  - **滚动条**：细滚动条样式（宽 6px、圆角 3px、轨道 `rgba(148,163,184,0.25)`，见 ui.py 实测），保持克制。
  - **折叠策略**：面板（编排页/对话页）按功能切换，日常只面对对话页，不堆所有面板于同一屏。

---

## 9. Agent Prompt Guide（给 AI 改 UI 的快速约束）

> 最后同步：v4.353.0（与 §3.2.1 / §5.1 逐字一致；今后改 §3/§5 必须同步本节）。

> 当让 AI agent（含 WorkBuddy 自身）修改小臭 UI 时，把下面这段作为 prompt 前缀注入：

```
你是小臭玩AI（PySide6 桌面端）的 UI 改造助手。视觉规则见仓库根 DESIGN.md，必须严格遵守：
1. 颜色只从 ui.py 的 THEME 字典取 key，绝不写裸 hex。
2. 圆角只用 6/8/10px 三档；间距只用 4/8/12/16/20/24px 六档。
3. 字体族 "Microsoft YaHei", system-ui, sans-serif；任何可见文字字号不低于 12px。
4. 状态色仅 danger(#EA4335)/ok(#34A853)/warn(#FBBC04)；品牌色仅 accent(#1A73E8)/accent2(#A142F4)。
5. 当前为浅色基底（bg #F7F8FC，surface #FFFFFF），不要改成深色。
6. 不要引入 qt_material；不要加重阴影。
7. 改动后自检：是否引用了 THEME key？是否守住三档圆角？中文文案是否清晰？
```

---

## 10. 三期「组件收口」进度（v4.200.0 起）

三期三件事：① 间距 token ② 样式分批进 theme_qss ③ 弹窗/toast/空状态统一。
执行口径：**渐进式，改到哪收哪；视觉零变化是硬指标**。

### 轮次

| 版本 | 收了什么 | 量化 | 验证 |
|------|---------|------|------|
| v4.200.0 | 间距 token 立起来 + **标签族**全量收口 | 98 处调用点 / 4 文件 | before-after 属性快照 538 条全等价 |
| v4.201.0 | **控件族**：透明滚动区 + 复选框去重 | 15 处调用点 / 3 文件 | 555 条全等价（判据口径升级后重拍） |
| v4.202.0 | **12px+text 非标组合**收口 | 4 处调用点 / 2 文件 | 555 条全等价 |
| v4.203.0 | **加粗变体**收口（label 族加 `weight` 参数） | 31 处调用点 / 4 文件 | 555 条全等价；探针 36/36、扰动 13/13 |

### 收口顺序凭什么排

不看直觉，看 `_qss_dup_scan.py` 的量化结果（按跨文件重复规则排序）。
标签族排第一，是因为它在 4 个文件里重复得最多：`dim+12px` 一种语义就有 38 处，
还散着 `color` 在前 / `font-size` 在前两种写法。

### 剩余 backlog（按优先级）

1. ~~**控件族**~~ **v4.201.0 已收**：透明滚动区实测 **13 处**（不是原先估的 8 处 ——
   估数来自人工 grep，f-string 的双花括号让它只看到 7 处，漏了一半）。
   另有 2 处复选框去重（digital_twin L266 复用本地 `_chk_style()`；
   ui.py:7838 的 12px+dim 并入 `label_second()`）。
   **有意不动**（不是漏收，别当 backlog 处理）：
   - `automation_panel.py:390` `QCheckBox{color:text;}` —— 只有一条属性，
     并进 `label_body()` 会凭空多出 `font-size:13px`，属性集合变 = 视觉风险。
   - `director_panel.py:212` chip 型复选框（indicator 0×0 + hover/checked 态）
     —— 是**另一种设计**，不是 `chk_style` 的重复。
2. ~~**12px + text 色的裸标签 4 处**~~ **v4.202.0 已收** → `label_second("text")`。
   结论是**不新增函数**：`label_second` 本来就有 `color_key` 参数，传 `"text"`
   正好是这个组合，再加个 `label_second_text()` 只是薄壳。
   ⚠️ 其中 3 处还挂着 `background:transparent;`（ui.py 那 3 处），
   替换形态与另 1 处不同 —— 硬套同一种写法会**丢属性 = 真视觉回归**。
   （旧记录里的行号 4182/4186/5202/2994 已漂移，实测为 4183/4187/5205/2995。）
3. ~~**加粗变体**~~ **v4.203.0 已收 31 处 / 4 文件**（记录里的「约 15 处」是估的，
   实测 25 处裸写 + 6 处挂额外属性的，共 31 处；`_dump_bold_202.py` 的 25 处口径偏窄，
   漏了带 margin/padding 的那 6 处 —— 以 `_rewrite_bold_203.py` 的口径为准）。
   做法：给 `label_*` 加 `weight` 参数（**默认 None 不输出**，102 处旧调用零影响）。
   **残留 4 处孤例**（16px×3 + 28px×1）—— 这两档字号没有 label token，
   为一个调用点新建层级不划算，标为豁免，由 G2 锁住不许长大。
   ⚠️ 16px 目前只有 `icon_btn` 一档且语义是「纯图标按钮」，不适合当文本层级。
4. ~~**toast**~~ **v4.204.0 建成 + v4.205.0 接上调用点**（见 §11，接线记录 §11.10）。
   **空状态**仍是新建项，**v4.205.0 已排期 → 见 §12**（清点后是 7 处、4 种形态，
   不是原先估的 6 处；分 3 波，v4.206 起落地）。
   这两项属「新建」而非「收口」，风险性质不同，单独排期。

> backlog 有锁：`test_tokens_200.py` 的 C3 断言「12px+text 非标残留恒为 0」
> （v4.202.0 收口后从「恒为 4」改判）。写回裸写或新增非标都会立刻变红。
> 控件族另有 F1/F2 锁（残留 0 / 调用点 13）。

### 加粗变体层级表（v4.203.0 定稿）

四个决策的**本轮取值**（保守默认：凡涉及视觉变化的都不自动做）：

| 决策 | 取值 | 理由 |
|------|------|------|
| A 形态 | 给 `label_*` 加 `weight` 参数 | 一个函数覆盖有/无字重；新增 `_*_strong` 会让函数数翻倍 |
| B 500 字重 | **保留 500，不归一** | 归一 = `font-weight` 真变 = 非视觉零变化，须明确批准 |
| C 特殊色 | 走 `color_key` 参数 | 紫 `accent2` / 蓝 `accent` / 白 `white` 都进 token 层 |
| D 12px/400 | **保留**（收口成 `weight="normal"`） | 显式「正常字重」是作者意图，删除会改变属性集合 |

> B 与 D 都按「视觉零变化优先」取了保守值。若要改，属于**视觉变更**，
> 需单独批准并同步更新 `test_tokens_200.py` 的 G5/G6 锁（它们现在锁着 500/600/700 都在）。

实测分布（`_dump_bold_202.py`）：

| 字号 | 字重 | 色 | 处数 | 拟定归属 |
|------|------|----|------|---------|
| 12px | 600 | text | **12** | 小号加粗（最大一族） |
| 13px | 600 | text | 3 | 正文加粗 |
| 13px | 500 | text | 2 | 500 vs 600 待裁定 |
| 13px | 500 | dim | 2 | 同上 |
| 12px | 600 | dim / faint / accent2(紫) | 各 1 | 特殊色走 `color_key` |
| 12px | 400 | accent(蓝) | 1 | 显式「正常字重」，等价于不加 |
| 15px | 600 | white | 1 | 白底上的区块标题 |
| 16px | 600 | text | 1 | 16px 目前只有 `icon_btn` 一档 |

**收口后的形态**（额外属性不丢，原序拼在调用后面）：

```python
label_second(color_key="text", weight="semibold")                     # 12px/600/text（12 处）
label_body(color_key="dim", weight="medium") + "background:transparent;"
label_title(color_key="white") + "background:transparent;"            # 15px/600 白字标题
```

> ⚠️ 色值反查必须**一对多**：本项目同值色键是常态（`#6B7280` 对应
> `faint`/`placeholder`/`weak`/`tpl_marker_user`，`#202124` 对应 `text`/
> `user_text`/`asst_text`/`avatar_user`）。用 `{v: k}` 建反查表会被最后一个键
> 覆盖 —— v4.200.0 就因此漏收过 11 处，本轮差点又踩。

---

## 11. Toast 设计规范（v1 · 已定稿并落地于 v4.204.0）

> **落地情况**：2026-10-02 v4.204.0 已实现并发布。新增 `toast.py`，
> 样式进 `theme_qss`（`toast_card/bar/dot/close_btn` + `TOAST_KIND_COLOR`），
> 主窗口 `ChatWindow.__init__` 末尾注册一次。
> 验收：`tests/test_toast_204.py` 37 条；判据扰动 `_perturb_toast_204.py` 9/9。
> 下面 11.7 的决策已按建议取值，保留原文以便回溯「当时为什么这么定」。
> **实现偏离设计的两处**（都写在代码注释里）：
> ① 位置仍属右下角，但浮层底边锚在**输入区上边缘之上**而非距底 24px ——
> 实测距底 24 会压住输入框；② 增加了宿主 resize 监听，否则窗口缩放后浮层停在旧位置。

### 11.1 为什么需要它 —— 现状的三档反馈缺了中间那档

实测（`_dump` 前的全量 grep）：

| 现有手段 | 处数 | 问题 |
|---------|------|------|
| `QMessageBox`（information/warning/question） | **33** | **模态**，会打断操作流；"保存成功"这种也要点一下确定 |
| 系统托盘 `showMessage` | 5 | 在窗口**外面**，用户盯着窗口时看不见 |
| `TaskStatusStrip`（任务状态条） | 1 处常驻 | 只管长任务进度，不管一次性操作结果 |
| 空状态文案 | 6 处 | 是**常驻占位**，不是反馈 |

**空档**：轻量、非模态、自动消失的「操作结果」反馈 —— 这就是 toast 要补的。

⚠️ **toast 不替代 QMessageBox**。删除、覆盖、清空这类**不可逆操作**仍然必须模态确认；
toast 只用于「已经发生了、你知道一下就行」的结果通知。

### 11.2 语义分档

| kind | 语义色 | 用途 | 默认时长 | 自动消失 |
|------|--------|------|---------|---------|
| `success` | `ok` #34A853 | 保存/复制/导出成功 | 2.5s | ✅ |
| `info` | `accent` #1A73E8 | 中性提示（"已切换到第 2 页"） | 2.5s | ✅ |
| `warn` | `warn` #FBBC04 | 已继续但有折损（"超时，已重试 2 次"） | 4s | ✅ |
| `error` | `danger` #EA4335 | 操作失败 | 6s | ❌ **带关闭按钮** |

error 不自动消失的理由：失败信息通常需要**读完并且可能要复制**，
2 秒就消失等于没提示。给关闭按钮，用户读完自己关。

### 11.3 视觉规格

```
┌────────────────────────────────────────┐
│ ┃ ●  已保存到云端                       │   ← 左侧 3px 语义竖条 + 12px 图标点
│ ┃    文件 · 12.4 KB                     │   ← 可选副标题，label_second()
└────────────────────────────────────────┘
  3px    12px        13px/400 text
```

| 项 | 取值 | 来源 |
|----|------|------|
| 最小宽 / 最大宽 | 280 / 420 | 超过 420 换行，不做省略号（提示必须读全） |
| 内边距 | `12px 16px`（`space_lg` / `space_xl`） | 间距 token |
| 圆角 | **8px** | 与现有 card/控件一致 |
| 背景 | `card` #FFFFFF | 不做整块语义色底，理由见下 |
| 边框 | `1px solid border` #E5E7EB | |
| 左侧竖条 | 3px 语义色 | |
| 主文字 | 13px/400 `text` → `label_body()` | 复用现有 token |
| 副标题 | 12px `dim` → `label_second()` | |
| 阴影 | **v1 不做** | Qt QSS 无 `box-shadow`；`QGraphicsDropShadowEffect` 是新增依赖，v1 用边框够用 |

> ⚠️ **为什么不用整块语义色做背景**：`warn = #FBBC04` 是亮黄，
> 配白字对比度不足、配黑字又太刺眼。语义色只用在**左侧竖条 + 图标点**，
> 底色恒为 `card` —— 这样四种语义下主文字都是 `text` 色，可读性一致。

### 11.4 位置与堆叠

- **挂靠**：作为主窗口 `central` 的**子控件**（不新开顶层窗口 ——
  顶层窗口会带来任务栏图标、多屏、窗口失焦等问题）。
- **位置**（待批，见 11.7-A）：右下角，距右/距底各 24px（`space_xxl`）。
- **堆叠**：最多同时 **3** 条。第 4 条到来时**丢弃最旧**的那条（不排队 ——
  排队会让提示延迟到已经不相关时才出现）。新条在下方，旧条上移。
- **z 序**：`raise_()`，且 `setAttribute(Qt.WA_TransparentForMouseEvents)` 只对
  **非 error** 条设置（error 要能点关闭）。

> 注意：主窗口底部是聊天输入区。右下角 toast 会浮在输入区上方 ——
> 2.5s 内不遮挡输入光标，可接受；若实测遮挡，备选方案是**顶部居中**（11.7-A）。

### 11.5 行为

| 行为 | 规则 |
|------|------|
| 悬停暂停 | 鼠标进入 → 暂停消失计时；移出 → **重新计时**（不是续算） |
| 关闭 | error 必带 ✕；其他悬停时才显示 ✕ |
| 动效 | 淡入 120ms / 淡出 160ms（见 11.7-B） |
| 同内容合并 | 2s 内相同 `kind` + 相同文案 → 不新增，只把已有的重置计时 |
| 线程安全 | **复用 `TaskStatusStrip` 的既有模式**：任意线程只 `emit` 信号，GUI 线程渲染 |

线程安全这条是硬约束，不是建议 —— 项目里后台线程（HTTP 回调、工作线程）完成任务后
最需要弹提示，直接碰控件会崩。

### 11.6 API 形态

```python
# 模块级函数，任意线程可调用（内部 emit → GUI 线程）
toast("已保存到云端", kind="success")
toast("网络超时，已重试 2 次", kind="warn")
toast("导出失败：磁盘空间不足", kind="error", detail=str(e))

# 主窗口注册一次
ChatWindow.__init__:  register_toast_host(self)
```

**panel 里怎么调**：`director_panel` 等是子控件，拿不到主窗口引用。
方案是全局单例持 `weakref` 指向已注册的 host；**未注册时降级为写日志，不抛异常**
—— 单元测试和离屏环境下不该因为没注册就崩。

### 11.7 决策（5 条 · 已按建议取值并落地）

> A 右下角 ✅（实现时改为锚在输入区上边缘之上，见节首注记）
> B 淡入淡出 ✅（`QGraphicsOpacityEffect` + `QTimer` 分步，未引入 `QPropertyAnimation`）
> C error 不自动消失、带 ✕ ✅
> D 只在新代码用，存量 33 处 QMessageBox 不动 ✅
> E 左侧竖条 + 图标点，不做整块色底 ✅

| # | 决策 | 选项 | 建议 |
|---|------|------|------|
| A | **位置** | ① 右下角（业界最常见）② 顶部居中（绝不挡输入区） | ①，但需实测确认不遮输入框光标 |
| B | **动效** | ① 无动画（零风险、零新增依赖）② 淡入淡出（用 `QGraphicsOpacityEffect` + `QTimer` 分步，**不需要** `QPropertyAnimation`） | ② —— 项目已有 `QTimer`，分步改 opacity 约 20 行 |
| C | **error 自动消失** | ① 不自动消失（带 ✕）② 6s 后消失 | ① —— 失败信息要能读完/复制 |
| D | **是否改造现有 33 处 QMessageBox** | ① 只在新代码用 toast，存量不动 ② 批量把 success/info 类改掉 | ① —— 存量改造面太大，且判定"哪些算轻量"本身有主观风险 |
| E | **语义色表现** | ① 左侧竖条 + 图标点 ② 整块语义色底 | ① —— 亮黄 `warn` 做底色会毁掉文字可读性 |

### 11.8 明确不做（边界）

- 不做**进度型** toast（那是 `TaskStatusStrip` 的活）
- 不做**可交互** toast（除关闭按钮；不塞"撤销"按钮 —— 撤销另有入口）
- 不做**系统级** toast（不跨窗口、不出 Windows 通知中心，那个用现有托盘）
- 不做**空状态**组件化（空状态是常驻占位，与 toast 是两回事，单独排期）

### 11.9 验收判据（写给实现时用）

与前三期同一套口径 —— **视觉零变化不是判据**（这是新建，就是要变），
但下面这些必须是可执行的：

1. 四种 kind 的**颜色/圆角/间距全部走 token**，不写死 hex（复用现有 E1 判据的扫描器）
2. 任意线程调用 `toast()` 不崩（起 3 个工作线程并发弹 50 次）
3. 同内容 2s 内合并：弹 5 次相同文案，界面上始终 1 条
4. 同时最多 3 条：连弹 6 条，稳定后界面上 3 条
5. 悬停暂停：鼠标进入后计时停止，移出重新计时
6. 未注册 host 时调用不抛异常

### 11.10 接线（v4.205.0）

组件做完不等于用上了。v4.204.0 只注册了 host，**一个调用点都没接**。
本轮按「最典型」优先接了 5 类，并顺手修掉一个挂载点错误。

**挂载点必须是 `main_stack`，不能是 `chat_col`。**
`chat_col` 只属于对话页，切到设置页就整体隐藏 —— 而设置页恰恰是
"保存成功 / 复制成功"的高发地。这是接线时才暴露的：不接调用点永远不会发现。

**判定"该不该换成 toast"的三条**（写死，避免逐个拍脑袋）：

1. **不可逆操作 → 保留模态确认**。toast 不阻塞，删完了才知道删错了。
2. **信息需要被复制 → 保留弹窗**。toast 的文案是 QLabel，不可选中。
   典型：导出路径、错误堆栈、诊断包位置。
3. **只是一次性结论 → 换 toast**。保存/复制/导出/删除的结果、
   "已是最新版本"这类一句话结论，不值得为它打断操作。

失败提示走 `error` 档（不自动消失 + ✕），但 detail 一律过 `_brief_err()`
压成一行 ≤160 字 —— 长堆栈在 toast 上既读不完也抄不走，
需要完整堆栈的照旧走 QMessageBox。

**已知边界（留给实测）**：设置弹层是 `Qt.Popup` **独立窗口**，
在里面按回车保存 API Key 时，toast 仍弹在主窗口右下角。
弹层 360px 宽、位置随触发点，通常不压住右下角，但这是**推断不是实测**；
若真机发现被遮，再排期"弹层期间临时换 host"（toast 是全局单例，
换 host 要配套处理弹层关闭后的复位，本轮不预支这个复杂度）。

## 12. 空状态组件化（排期草案 · v4.206 起）

§11.8 里把它划出 toast 范围时说过"单独排期"，这里是那份排期。
**本轮（v4.205.0）不动代码**，先定形态与波次。

### 12.1 现状清点（2026-10-02）

> 行号是清点当时的值；**重新定位一律重跑 grep**（L175：行号会漂移）。

| # | 位置 | 形态 | 现在的写法 |
|---|------|------|-----------|
| 1 | `ui.py` 会话区「还没有对话」 | 单行 QLabel + 副文案 | 就地 `QLabel("还没有对话")` |
| 2 | `ui.py` 长期记忆 | 文本控件占位 | `setPlainText("（暂无长期记忆…）")` |
| 3 | `ui.py` 会话搜索无结果 | 列表内单行 | `QLabel("没有匹配的会话")` |
| 4 | `ui.py` 会话预览 | 行内兜底串 | `QLabel(preview or "暂无内容")` |
| 5 | `ui.py` 技能审核 | 单行 QLabel | `QLabel("暂无待审核技能…")` |
| 6 | `automation_panel.py` 任务列表 | 单行 QLabel（带行动提示） | `QLabel("还没有任务。点击上方「＋ 新建任务」…")` |
| 7 | `legion_ui.py` 成员 / 授权记录 | 单行 QLabel ×2 | `QLabel("（本波还没有成员…）")` 等 |

四种形态（单行标签 / 文本占位 / 行内兜底 / 带行动按钮），
文案语气也不统一：有带句号的整句、有括号注记、有直接引导下一步的。

> **v4.208.0 回扫后修正**：实际是**五种**，漏了「操作无结果的一次性回执」
> （`_set_status` / `QMessageBox.information` / `chat_panel.say`，全项目约 30 处）。
> 它不描述任何一块空白显示区，只报告"刚才那操作没结果"，没有区域可占 ——
> 详见 §12.6.2。

### 12.2 组件草案

```python
empty_state(title, hint=None, action=None, on_action=None, icon=None, icon_color=None) -> QWidget
```

- `title` 主文案（必填）；`hint` 次文案（灰、更小）；`action` + `on_action` 行动按钮
- 图标走现有 SVG 表（`_NAV_ICONS`，23 个），不新增图形资产 —— 三个调用点
  正好各有一个对应的（对话 / 技能 / 任务）
- 颜色/字号/间距**全部走 token**（`theme_qss.empty_badge / empty_title /
  empty_hint / empty_action_btn`），组件内不写 hex、不写字号
- 不依赖主窗口 —— #6 #7 在独立面板窗口里，组件必须能自洽

**v4.206.0 实现注记（与草案的两处偏差，都是有意为之）**：

1. **不做 `compact` 形态**。草案里写了 `compact=True`（列表内单行），
   但波次 1 的三个调用点全是"面板正中大空态"。现在写就是死代码，
   而死代码会被后来的人误当成"已覆盖"。等 v4.207 真出现列表内场景再加。
2. **多两条防御**（草案没写，实现时发现必须补）：
   - 图标名拼错时 `_nav_icon_pixmap` 返回**空 QPixmap 而不抛异常**，
     直接 `setPixmap` 会留下一个 44×44 的浅色空圆点 → 显式判空后降级纯文字；
   - 给了 `action` 却没给 `on_action` → **按钮置灰**并写 warning，
     不做"点了没反应"的死按钮。

### 12.3 排期（3 波）

| 波次 | 版本 | 内容 | 状态 |
|------|------|------|------|
| 1 | v4.206.0 | 组件落地 + 高频 3 处（#1 会话空态、#6 自动化任务、#5 技能审核） | ✅ 已完成 |
| 2 | v4.207.0 | compact 形态 + #3 搜索无结果（**接1 处**）；#2 #4 只统一文案（**不接**，理由见 §12.5） | ✅ 已完成 |
| 3 | v4.208.0 | #7a 军团波次成员（**接 1 处**）；#7b 授权记录 + 导演台 2 处**不接**；**全项目回扫验收**（口径 4 类→5 类，见 §12.6） | ✅ 已完成 |

> **波次 2 缩了范围**（2026-10-02，大哥确认）：原排期是 #2 #3 #4 三处全接，
> 读完代码后判定其中两处不该接组件 —— 详见 §12.5。**排期表里的数字服从设计判断，
> 不反过来**：把7 处凑成"7/7 全接"只会让人误以为 #2 #4 也被覆盖了。

### 12.4 验收判据（v4.208.0 修订）

> **第 1 条已改写**（2026-10-02）。原文是"7 处全部走组件" ——
> 实操发现 7 处里有 4 处**不该**接（#2 #4 #7b + 导演台 2 处同类），
> 硬凑 7/7 只会让人误以为它们都被覆盖了。
> **排期表服从设计判断，不反过来。**

1. **接组件的 5 处全部走组件，且不接的每处都有可查理由 + 判据守护**
   （而不是"全部 7 处都接"）
2. 样式全部走 token（复用 `tests/_qss_scan_lib.py`）
3. 每处文案 ≤ 2 行，主/次层级与 `label_body()` / `label_second()` 一致
4. 带行动的（#6）按钮可点且真的触发对应动作；**已有真按钮的地方（#7a）不再重复给**
5. 面板内（#6 #7a）不依赖主窗口 —— 独立窗口里实例化不崩
6. **接入文件白名单**：只允许 `ui.py` / `automation_panel.py` / `legion_ui.py`
   三个文件 import 组件，防止"到处顺手接"（判据 206-D7 / 208-E2）

**波次 1 已落地的判据**（`tests/test_empty_state_206.py`，43 条）：
组件契约（真造一个 + 真点按钮 + 喂坏图标名）／token 输出值**写死**
（不拿被测常量当基准）／会话空态与 v4.112 原值逐项对账（视觉零变化的证明）／
接线（自动化面板桩 app 真跑，ui.py 走 AST）／边界（旧文案零残留、
接入文件白名单）。扰动 10/10 命中。

**波次 2/3 追加**：compact 形态接入后，把 #2 #3 #4 #7 四处的旧写法清零
（`setPlainText("（暂无…")` / `QLabel("暂无内容")` 等）也纳入同一套反向判据。

### 12.5 波次 2 的范围修正：为什么 #2 #4 不接组件（2026-10-02）

原排期写的是"波次 2 接 #2 #3 #4 三处"。动手前逐个读代码，发现**两处接了会做坏**，
经确认后缩小范围。记在这里是为了以后翻回§12.3 的人知道这是**决定**，不是遗漏。

判断依据只有一条：**空状态组件的语义是「这个区域是空的」**。
不满足这条的，套上去就是把"提示"升格成了"空态"，语义反而错位。

| # | 位置 | 实际形态 | 决定 | 理由 |
|---|------|---------|------|------|
| #3 | 会话搜索无结果 | 侧栏列表内单行 | ✅ **接组件** | 区域确实是空的、容器窄、需要 compact 形态 |
| #2 | 长期记忆 | `QTextEdit` 内的占位串 | ❌ **不接** | 见下 |
| #4 | 会话预览 | 每行标题下的第二行 | ❌ **不接** | 见下 |

**#2 为什么不能接**：那是`QTextEdit` 里的**占位文字**，记忆框本身
（带边框、可滚动、高 150px）就是内容容器。没记忆时把框换成一张徽章卡，
等于**把功能容器删掉换成装饰** —— 用户看到的是一个"这里什么都没有"的卡片，
而不是"这里有个记忆库在等着被攒起来"。记忆框必须在。

**#4 为什么不能接**：那是**行内字段兜底**（标题下面那行 20px 高的摘要位），
不是空区域。行内元素的高度被行高锁死，而空状态组件的最小形态
（徽章 44 + 主文案 + 副文案 + 按钮）至少要 120px —— 套上去会把会话行顶变形。
"还没有消息"是**字段值**，不是**区域状态**。

**顺带修的一个真问题**（与组件化无关，是文案在说谎）：
`all_sorted` 返回空有两种原因 ——「搜的词没匹配上」和「一个会话都没有」，
原来两种共用同一句「没有匹配的会话」。新用户第一次打开（搜索框是空的、
一个会话都没有）看到「没有匹配的会话」会懵：明明没搜任何东西。
现在按**有没有搜索词**分两句：

- 有搜索词 → `没有匹配「{q}」的会话`（回显关键词，让人知道搜的是什么）
- 无搜索词 → `还没有会话` + 副文案「在主界面发起对话后会出现在这里」

>副文案特意**不写**"点上方「＋ 新建」" —— 会话管理对话框里只有搜索框和分组筛选，
> **没有新建按钮**，写了就是指引一个不存在的控件（第一版草稿就是这么错的，
> 被判据 C9 拦下）。

**compact 形态规格**（因 #3 而加，§12.2 草案里只提了一句 `compact=True`）：

| 项 | 完整形态 | compact | 为什么不同 |
|----|---------|---------|-----------|
| 徽章底色圆 | 44px有底 | **不画** | 侧栏仅 200px 宽，44px 圆底吃掉 1/4 宽度 |
| 图标 | 20px | 18px | 无底色的画法视觉更轻，尺寸跟着降才不抢 |
| 排列 | 竖排 | **横排** | 竖排会把单行场景高度顶到 3 倍 |
| 对齐 | 居中 | **左对齐** | 行内元素居中像"浮在中间"，应跟正文一样贴左 |
| 行动按钮 | 渲染 | **忽略** | 行内 32px 高塞不下 32px 按钮，硬塞会顶变形 |
| 主文案 | 13px/600 | 12px/400 | 窄栏里 13px/600 过重；`empty_title` 的 4px 上留白是给徽章让位的，没徽章时那段留白就是莫名其妙的空白 |
| **副文案** | 12px/faint | **12px/faint** | v4.209.2 补登记。两形态**同值**：`F['micro']` 与 `F['second']` 都是 12px（v4.197 归一的结果），主副只能靠颜色分 dim/faint。规格表原先只列到主文案，是因为 compact 初版用法不带 hint（见下方"为什么会漏"） |
| 整行高 | 内容自适应 | 固定 32 | 与被替换的旧写法 `padding:12px 0` 视觉等价 |

> 字号从 13px 降到 12px 是**有意的视觉变化**，不是零变化 ——
> 窄栏里更轻才对。留白 8+8 与旧的 12px上下 padding 是视觉等价的。

**v4.209.2 修的 P1-1（副文案没走 token）与"为什么会漏"**

`_compact_state` 里副文案原来只写了 `background:transparent;` —— **既无 color 也无
font-size**，Qt 回退到系统默认。实测（真起 Qt 读 QPalette / QFont，不是看代码猜）：

| 位置 | 修前实测 | 修后实测 |
|------|---------|---------|
| compact 主文案 | `#5F6368`（dim）/ 12px | 同左（未动） |
| compact 副文案 | **`#000000` 纯黑 / 未指定（系统默认）** | **`#6B7280`（faint）/ 12px** |

**修正审核报告的一处说法**：报告写"字号回退成系统默认 9pt，比主文案小一圈"。
实测 9pt 在 96 DPI 下**正好等于 12px**（9 × 96 ÷ 72 = 12），与 token 值**碰巧相等**
—— 所以字号其实没变，真正可见的症状只有"副文案变成纯黑、比主文案更抢眼"。
修的价值因此不在"把字变大"，而在**不再依赖系统默认值**：换 DPI / 换系统默认字体时
它才会真的跑偏，那时候没人会想起这一行。

**为什么会漏**（与 #3 同源，记下来防止重演）：compact 当初是为「搜索无结果」做的，
原计划用法 `empty_state("没有匹配的会话", compact=True)` **不带 hint**，所以规格表
只定义到主文案。v4.207 为修"文案说谎"加了「有/无搜索词」两个分支，无搜索词那支
**带上了 hint** —— 撞进了规格表外、实现里没覆盖的组合。
教训：**加分支时要回头看规格表的"未覆盖组合"**，只看"我加的这条路对不对"不够。

### 12.6 波次 3：#7 的两处 + 全项目回扫（2026-10-02）

| # | 位置 | 决定 | 理由 |
|---|------|------|------|
| #7a | 军团波次成员为空（`legion_ui.py`） | ✅ **接组件**（完整形态） | 整个 `QGroupBox` 就是"本波成员"这块区域，区域是空的；容器宽约 560px 够放徽章 |
| #7b | 授权记录为空（`legion_ui.py`） | ❌ **不接** | 一次性回执，不占区域。v4.269.0 起载体从 `QMessageBox.information` 改成 toast，仍然不接空态卡 |

**#7a 有一个容易做错的细节**：组件**不给行动按钮**。因为波次框下方 2798 行
已经存在真实的「+ 添加成员」按钮，组件里再给一个就是**重复入口** ——
用户会看到两个意义相同的按钮，且不知道该点哪个。

> 这也是上一轮 #3 那个错误的反面：v4.207 里组件副文案写了"点上方「＋ 新建」"，
> 指向一个**不存在**的按钮，被判据 C9 拦下。本轮 #7a 的引导句经核实
> 「+ 添加成员」真实存在（2798 行）才敢写。

### 12.7 v4.209.2：BUG 审核的两条 P1（compact 副文案 / 回归入口假绿）

2026-10-02 的独立复审（只读 + 实测）抓出两条 P1，都跟本组件/本系列有关：

| # | 问题 | 修法 | 判据 |
|---|------|------|------|
| P1-1 | compact 副文案只写了 `background:transparent;`，无 color 无 font-size → Qt 回退系统默认 **纯黑**，比主文案更抢眼（层级倒置） | 新增 token `empty_hint_compact()`（12px/faint），`_compact_state` 改用之；§12.5 规格表补「副文案」行 | `test_bugfix_2092.py` A1–A16（渲染实测 QPalette/QFont） |
| P1-2 | `tests/test_v4102_image_compress.py` 有 OK 横幅却 0 条断言输出，`run_all` 返回 `PASS=0 status=ok` **假绿** | ① `run_all` 横幅分支加 `_n == 0` 判 EMPTY ② 判定逻辑抽出 `classify()` 便于注入测试 ③ 该脚本改计数式判据 + 输出 `PASS=/FAIL=` | `test_bugfix_2092.py` B1–B12（喂合成输出的行为级验证） |

**两条 P1 的共同根因**：都靠"模式匹配"来把关 —— P1-1 是规格表只覆盖到主文案
（组合漏登记），P1-2 是判据只数"有没有横幅"（约定写了没人执行）。
所以本波的补判据一律做成**行为级 / 集合登记式**（B11：第 4 个同类文件出现即红），
不再新增"源码里有没有某个字符串"这种判据。

### 12.6.2 全项目回扫：清点口径从 4 类改成 5 类

§12.3 把"全项目回扫验收"挂在波次 3。实扫的结果不是"发现漏接"，
而是发现**§12.1 的清点表本身漏了一类**。

新增的第 5 类：**操作无结果的一次性回执**，全项目约 30 处。

| 载体 | 例子 | 为什么不是空状态 |
|------|------|----------------|
| `_set_status(app, ...)` | 导演台 3887/4129/4233/4675 等 | 状态栏一行字，说完就留在那|
| `QMessageBox.information(...)` | 授权记录空、团队是空的 | 模态回执，点掉即消失 |
| `chat_panel.say("系统", ...)` | 军团 2192/2196/2561 | 聊天区的一行系统消息 |

共同点是**没有"区域"可占** —— 它们不描述任何一块空白的显示区，
只报告"刚才那个操作没有结果"。要给它套空状态组件，等于为它新造一个对话框。

顺带扫出导演台 2 处（2938/ 2980 `setPlainText(prompt or "（暂无…")`），
与 #2 长期记忆**完全同类**（`QTextEdit` 内的占位串、框本身是内容容器），
按已定原则不接，只统一文案口径（去括号）。

### 12.6.3 三波收口后的最终状态

| 形态 | 处数 | 处置 |
|------|------|------|
| 面板正中大空态 | 3 | ✅ 全接组件（#1 会话、#5 技能审核、#6 自动化任务） |
| 容器内单行（窄） | 1 | ✅ 接组件 compact 形态（#3 搜索无结果） |
| GroupBox 内区域空 | 1 | ✅ 接组件完整形态（#7a 波次成员） |
| `QTextEdit` 内占位串 | 4 | ❌ 不接，只统一文案（#2 长期记忆、导演台×2、#4 预览行内兜底） |
| 一次性回执 | ~30 | ❌ 不接（无区域可占） |

**合计接组件 5 处，不接约 34 处。** 5/5 这个数字不重要 ——
重要的是每一处"不接"都有可查的理由，且理由写在 §12.5 / §12.6 与代码注释里，
并有判据守护（`test_empty_state_207.py` E 段13 条 + `test_empty_state_208.py` C/D 段）。

### 12.8 v4.210.0：BUG 审核的 P2-2 / P2-3（两处"文案说谎 / 无提示"）

这两处**不在 §12.1 的清点表里** —— 表是按"面板/容器"列的，而这两处的成因是
**数据源被过滤 / 数据为空**，属于清点口径的又一类盲区（第 6 类：**过滤后的空结果**）。

| # | 位置 | 症状 | 处置 |
|---|------|------|------|
| P2-2 | 最近对话空态（`ui.py`） | 旧 `recent` 过滤当前会话，单会话时会把「有会话」误说成「还没有对话」 | **v4.300 新契约**：最近对话归侧栏且当前会话保留选中态，旧伪空态删除；真空才显示「还没有对话」+ 新建按钮，搜索无匹配单独提示，「全部」为真实 32px 按钮并连接会话管理器 |
| P2-3 | 军团波次区（`legion_ui.py`） | 新建项目默认带 1 个空波，所以"0 波"只在**删光最后一波**后出现。此时 for 循环一次不执行，只剩 `addStretch`，整片空白像"加载失败" | 补空态"还没有波次"，指引顶部「+ 添加波次」 |

**两条共通的原则**（写下来是因为它们会被反复违反）：

1. **空态文案必须描述"为什么空"，而不是一律说"还没有X"。**
   "没有"有两种：真的一个都没有 / **有，但不在这里**。混用就是说谎。
   这里的判法很简单：判断条件是过滤后的集合还是全集 —— 用了过滤条件，
   就必须考虑"全集非空、过滤后为空"这个分支。
2. **指引的控件必须在同一屏真实存在且可点。**
   207 的 C9 判据专门守这条。本波两处的指引（「查看全部」`ui.py`、
   「+ 添加波次」面板顶部）都先 `grep` 确认过绑定了真实槽函数。

> P2-2 的分叉里**故意不给「新建对话」按钮**：用户已经在一个新会话里，
> 再给一个"新建"是噪音。空态不是"有空就塞个按钮"。

## 13. 回执类提示的文案口径（v4.209.0 起）

§12 波次 3 的回扫发现项目里还有一类提示没被统一过：**「用户点了查看，
进去发现没东西可看」**。全项目回执类提示共 153 处，但绝大多数是
**操作前校验**（"先勾选要删除的会话"）与**操作结果**（"已收回信任记录"）——
那些该用模态弹窗、措辞本身没问题。真正需要统一的只有 12 处。

### 13.1 范围（12 处，三波里的波 A）

| 文件 | 处数 | 载体 |
|------|------|------|
| `director_panel.py` | 6 | `_set_status` 状态栏（单行 12px） |
| `legion_ui.py` | 4 | 模态弹窗 / 聊天区系统消息 |
| `skill_market_ui.py` | 1 | 模态弹窗 |

> 授权记录那条（`_on_view_auth`）**不接空态组件**（v4.208 的结论）。
> v4.269.0 起空记录改成 toast（「还没有授权记录」+「跑一次带验收的军团后这里就有。」），
> 仍然不是空态卡。缺成员、没有报告同样走状态条或 toast，不再弹 information。

### 13.2 三条口径

1. **句式统一「还没有X」**。三种旧句式（还没有X／没有X／X还没有）混用，
   选"还没有"是因为它**唯一带时间感** —— 暗示"等会儿就有了"，
   而另两种是纯陈述语气。技能市场那条本来就是最好的范本
   （唯一给了两条替代路径的），其余向它对齐。
2. **结构**：两段用句号断开，**不用破折号**（`——` 在同一产品里
   与 `「」按钮名`、emoji、`✎改 / ↻` 符号四种风格混用）；
   按钮名一律用「」，不带emoji。
3. **颜色：`err=True` 只留给真失败**。这是清点时的意外发现 ——
   `_set_status(app, text, err=True)` 会把字染成 `danger_text` 红色，
   而导演台 6 处里有 **4 处**是"还没开始做"的状态却传了 `err=True`：
   用户看到的是**红色**的"还没有工程可导出"，会以为刚才那步失败了。
   改成默认色后才是"提示"的语气。
   **唯一保留 `err=True` 的是「回滚失败」** —— 它真的是失败。

### 13.3 波 A / 波 B 的分工

| 波次 | 内容 | 状态 |
|------|------|------|
| A | 11 处文案 + 4 处误用 `err=True`（**只改文案与颜色语义，不动布局**） | ✅ v4.209.0 |
| B | ~~状态栏开 `setWordWrap` + 限高~~ → **降级**，见 §13.4 | ⛔ 已降级 |
| A' | 把那条唯一贴边的长文案改短 | ✅ v4.209.1 |

### 13.4 波 B 降级 + 阈值是怎么定出来的（v4.209.1）

波 A 收尾时我断言"改完的 20~28 字**大概率仍被截断**"，据此排了波 B
（开 `setWordWrap` + 限高 2 行）。**实测之后这个假设不成立**，波 B 降级。

**错在哪**：没量就下结论。而且把导演台状态栏**当成了窄栏**——
它其实是全宽的（`build_director_panel` 里 `lay` 直接挂在主窗口的 page 上），
窄栏的那套约束（徽章要让位、限高怕顶变形）在全宽场景根本不成立。

**实测数据**（真造 `QLabel` 放进不同宽度容器跑一遍，`QFontMetrics.horizontalAdvance`，
不是估宽公式）：

| 容器宽 | 标签可用宽 | 结论 |
|-------|----------|------|
| 700px | 668px | 完整显示 |
| 620px | 588px | 完整显示 |
| 520px | 488px | 完整显示 |
| 460px | 432px | **卡满点**（阈值来源） |

**阈值 `460px` 的来历**：导演台 50 条去重后的 `_set_status` 文案里，
改前最长那条 432px（"已回滚上游资产：下游关键帧/视频/成片…"）正好贴在这条线上。

**最终只做了一件事**：把那条去掉「下游」二字（前面已有"上游资产"，
"下游"是冗余限定词），432px → **408px**，余量 52px。
改完 50 条里 **0 条 ≥460px**。

**为什么不开 wordWrap**：
- 全宽场景余量充足，长文案不会自然换行；
- 开了反而让超长文案挤成两行、**把下面的步骤区顶下去** ——
  等于为了一个不存在的问题引入一个新问题。

> 教训已进 LEARNINGS L197：**"先量再定"不只是"量完再做"，
> 还要允许量完的结论是"原方案取消"。** 承认假设不成立，
> 比硬把方案做出来更值钱。

### 13.5 v4.210.0：动态文案必须压缩后再进状态栏 + 「还没有X」的判定规则

#### 一、动态文案（P2-4）

§13.4 量过的是**写死的 50 条文案** —— 最长 432px，安全。
但状态栏还有一类：`f"导出失败：{e}"`、`f"出错：{e}"`、后端 msg、文件路径 ——
**长度完全不可控**，异常串和路径动辄上百字。而状态栏是单行 QLabel，
**既没开 wordWrap 也没加 elide**（§13.4 的结论：这个场景不该开换行），
所以超长部分是**直接被裁掉**，用户看到半句话。

处置：新增 `_status_dyn(text)`（`director_panel.py`），进状态栏前统一过一遍。

| 项 | 值 / 说明 |
|----|----------|
| 上限 `_STATUS_MAX` | **36 字** —— 不是拍的：§13.4 实测 460px 是贴边阈值，12px 中文约 12px/字 → 460/12≈38，留 2 字余量 |
| 截断形态 | 尾部 `…`（复用 `ui._brief_err`） |
| 只压哪一份 | **只压状态栏那一份**；`_log()` / `_director_agent_error` 仍记原文，排障去日志找 |
| 兜底 | `msg` 可能为 None，调用侧要写 `_status_dyn(msg or "未产出成片文件")`，否则状态栏显示 "None" |

**改这个数之前先重算**：状态栏宽度或字号一变，上限就失效。

#### 二、「还没有X」 vs 「没有X」的判定规则（P2-1 登记表用）

波 A 只立了"统一用「还没有X」"，没说**什么时候不该用**。本波扫出 6 处
审核没点名的旧句式，逐条定夺时立了这条规则：

| 句式 | 用于 | 判法 |
|------|------|------|
| **还没有X** | **待办语义** —— X 是用户接下来能补上/该有的东西 | 正文里是否（或是否应该）给出"去补一个"的指引 |
| **没有X** | **状态说明** —— X 在此场景本就不存在或不适用 | 补上 X 是**没有意义**的，甚至荒谬 |

反例（本波按这条判为"留"）：
- "口播模式没有跨镜道具" —— 口播模式本就不抽道具，说"还没有"等于暗示去补一个用不上的东西。
- "没有可用麦克风" —— 设备不存在不是用户"还没做的事"，后半句已给动作指引。
- "没有可清的内容" —— 说"还没有可清的内容"等于暗示去制造垃圾。

#### 三、`err=True` 的边界：拒绝执行 ≠ 状态说明

P2-1 扫描时发现 `director_panel.py`「口播模式没有跨镜道具」带着 `err=True`。
第一反应是"又一处误红"，但读代码后**判定保留**：

- 这条是用户**主动点了「抽道具」，而当前模式不支持** → 拒绝执行，标红合理；
- 它和旁边的「本剧本没有跨镜复用的关键道具（不影响后续流程）」不是一类 ——
  后者是"抽了但没结果"，是状态说明，所以没标红。

**写进规格以免下次被误改**：判断 `err` 不看文案里有没有"没有"，
看**用户发起的操作是否被拒绝**。

## 附：与 Web 化分支的视觉继承

- `digital-twin`（数字分身）与 `video-agent`（视频 Agent）的 **Web 版**直接复用本文件的颜色 token：把 §2 的 `key→hex` 平移为 CSS 变量（如 `--accent: #1A73E8`），字体栈复用 §3.1 Web 栈，圆角/间距复用 §4/§5。
- 这样桌面端（Qt）与 Web 端共享同一套视觉语言，跨端一致。

---

*本文件由视觉现状（`ui.py` THEME 字典 + 内联 QSS）抽取整理而成，作为小臭视觉唯一真源。改动视觉后请同步更新本文件对应章节。*

## §15. 附件输入与任务解锁规则（v4.352.0）

- 粘贴图片通过唯一可见标记关联输入框图片；用户删除某张图片标记后，该图片不得继续发送。图片落盘失败时必须显示失败提示，不得生成看似成功的占位标记。
- Agent 执行期间排队发送必须保留图片路径；带图消息不能注入为纯文本补充，应自动进入发送队列。
- 音频附件转写期间，欢迎页与对话页都不得发送当前草稿；转写完成或失败并写入可见结果后才允许继续，原有文本必须保留。
- Agent 运行超过 UI 超时阈值时，先请求停止并保持任务互斥；只有 Agent 完成收口或工作线程结束兜底后才能解锁输入，避免旧任务与新请求并跑。
- Agent `done` 信号是正常收口入口，QThread `finished` 是兜底入口；同一 worker 的收口必须幂等。
