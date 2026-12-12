# 小臭玩AI

一个常驻 Windows 桌面的**本地 AI Agent 工作台**：系统托盘常驻 + 全局快捷键一键呼出 + 多步推理 Agent 循环 + 84 个内置工具（以 `tool_defs.TOOL_DEFS` 为准）+ 多模型智能路由 + MCP 可扩展。

技术栈：**Python + PySide6 + OpenAI 兼容 API + Chroma 向量库**，配合 pyautogui / pywinauto 做系统与软件自动化。免费可跑、代码可改可练手。

> 当前版本 **v4.354.0**。本项目由个人桌面助手迭代而来，经脱敏后以源码可获得（Source Available，禁止商用）方式公开，供学习参考与二次开发。许可见 [LICENSE](LICENSE)。
>
> 版本变更与发布说明见 [CHANGELOG.md](CHANGELOG.md)。

---

## 核心能力

### 🧠 Agent 循环引擎
- 多步推理：LLM 自主决定调用哪条工具链，最多 8 步，边想边做。
- 权限引擎（5 档风险模式）：危险操作（写文件 / 执行命令 / 系统操控）逐个确认，安全工具自动放行，支持并发执行。自动模式下只读与半自主写入可直行；标成手动的本地写（如写文件）和执行类仍要确认。
- 子代理并行（TaskGraph DAG）：`run_workflow` 可将任务拆成多节点并行跑（如多角度研究），结果归并喂回模型。

### 🔧 84 个内置工具
- **联网**：`web_search`（多后端自动降级）、`web_fetch`（含敏感文件拦截）
- **文件/代码**：`read_file`（支持长文档分段）、`read_xlsx_json`（表格按行返回 JSON）、`write_file`、`run_command`、`run_python`
- **知识库**：`rag_index` / `rag_search`（Chroma 本地向量库）、Obsidian 异步冷启动
- **多模态**：`image_gen` / `video_gen` / `analyze_image`（生图、生视频、识图）
- **自动化**：`schedule`、`create/list/delete_automation`（一次性/每日/每周/间隔定时任务）
- **系统操控**（15 个）：截屏、鼠标、键盘、剪贴板、窗口、进程
- **软件操控**（11 个）：应用启动/强杀/聚焦、控件树枚举、UI 自动化
- **浏览器**：`browser_open/read/click/fill`（带确认机制）
- **其他**：邮件发送、数据库增删改查、Webhook 收发、图表生成、系统信息、上下文压缩/摘要
- **记忆**：`remember` / `search_memory`（会话级与长期记忆）
- **技能**：`use_skill` / `create_skill`（技能热插拔 + 待审核队列）

### 🎛️ 多模型 + 智能路由
- 内置预设：DeepSeek、Agnes（永久免费）、硅基流动、智谱 GLM、腾讯混元、魔搭 ModelScope，可自定义任意 OpenAI 兼容端点。
- 智能路由：简单问题走免费模型，命中关键词或消息超长自动升级到复杂模型，复杂模型无 key 自动回退，不中断。

### 🧬 记忆与自进化
- 三层记忆：会话记忆 + 操作经验库（harness，支持版本回滚）+ 长任务轨迹记忆（few-shot 注入）。
- 软自进化：经验库自动沉淀 refine；模型自动创建的技能先进「待审核」目录，人工通过后才生效。

### ⚙️ 工程韧性
- 长任务断点续跑 + 心跳 + 自动重试（崩了能续，卡了会换写法重试）。
- 任务完成通知（托盘弹窗 + 语音），仅长任务/定时任务触发。
- 启动性能埋点、崩溃日志兜底、记忆文件自愈。

### 🎤 语音与数字人（进阶）
- 实时语音对话（ASR / TTS）。说完自动发送；朗读时可以直接插嘴。端点检测不可用时仍是按住说话。
- 数字人分身面板、导演台 + 视频流水线（剧本 → 分镜 → 逐镜生成 → 合成）。

### 🎖️ Agent 军团（多智能体协作）
- **项目经理 = 调度器不是领导**：拆任务、排波次（wave）、逐波验收汇总，不抢写手/选品官的活。
- **逐波执行**：开工前出《执行计划》→ 每波成员并行产出 → 项目经理验收 → PASS 放行 / FAIL 带【打回指令】重跑（有上限）。
- **组队审批**：项目经理只拟方案不授权，理解/阵容/缺角三段式给用户批；缺角色草案可一键入角色库，缺技能点「去 GitHub 找」才联网。
- **人手授权闸门**（宪法第二章）：重要节点放行权始终在用户手里，三档模式 off/advisory/human，审计账本 + 信任围栏 + 一键收回。
- **断点续传**：每波自动落盘 checkpoint，中断后可从上次波次「续跑」，授权账本沿用同一谱系不断代。

---

## 快速开始

### 1. 环境
- Windows 11
- Python 3.10+（加入 PATH）

### 2. 安装依赖
```bash
pip install -r requirements.txt
```

### 3. 配置 API Key
首次运行会在 `~/Documents/小臭玩AI/` 下生成 `config.json`，填入模型密钥即可。默认走 DeepSeek（`https://api.deepseek.com`），也可在界面顶部「模型」下拉里切换预设。

> 想零成本：切换到 **Agnes**（永久免费）或 **硅基流动**（注册送额度）等预设即可，无需改代码。

### 4. 运行
```bash
python main.py
```

### 5. 使用
| 操作 | 快捷键 |
|------|--------|
| 呼出 / 隐藏（系统级，写在 `main.py`） | `Ctrl + Alt + X` |
| 呼出 / 隐藏（可配置，默认） | `ctrl+shift+d`（`config.json` 的 `hotkey`，与 `config.py` 的 `DEFAULT_CONFIG` 同一份） |
| 技能管理器 | `Ctrl + Alt + S` |
| 工作流模板 | `Ctrl + Alt + W` |
| 发送消息 | `Enter`（`Shift + Enter` 换行） |
| 切换导航页（对话/编排/军团/…/设置，共 10 页） | `Ctrl+1` … `Ctrl+9`、`Ctrl+0` |
| 聚焦顶栏搜索框 | `Ctrl+K`（框内 `Esc` 清空并返回输入框） |

- 关窗口不退出，缩回系统托盘；托盘右键 → 退出 才真正关闭。
- 对话自动保存到 `~/Documents/小臭玩AI/`，下次打开自动恢复。

---

## 目录结构

```
小臭玩AI/
├── main.py                 # 主入口（托盘/热键/网关自启/新手引导）
├── ui.py                   # 主界面（对话/流式渲染/多面板导航）
├── agent.py                # Agent 循环 + 工具调用分发 + 模型路由
├── config.py               # 配置、模型预设、工具 schema、MCP/RAG 初始化
├── tools.py                # 核心工具实现与注册
├── tool_defs.py            # 工具 schema 定义
├── risk.py                 # 权限引擎（风险分级）
├── permissions.py          # 权限决策
├── system_control_tools.py # 系统操控（15 工具）
├── software_control_tools.py # 软件操控（11 工具）
├── browser_control_tools.py  # 浏览器自动化
├── automation.py           # 定时/自动化任务
├── task_graph.py           # 子代理并行 DAG
├── harness.py              # 操作经验库
├── trace_log.py            # 轨迹记忆
├── task_resume.py          # 断点续跑
├── memory_store.py         # 记忆存储与自愈
├── skill_loader.py         # 技能热插拔
├── rag.py                  # 向量知识库
├── voice.py                # 语音 ASR/TTS
├── digital_twin_panel.py   # 数字人分身
├── director_panel.py       # 导演台
├── video_pipeline.py       # 视频流水线
├── legion.py               # Agent 军团数据层（项目/角色库/波次/授权审计/断点续传）
├── legion_ui.py            # 军团面板（组队审批/项目编排/续跑入口）
├── legion_worker.py        # 军团执行器（逐波调度 + 人手授权闸门）
├── search.py               # 搜索路由（多后端自动降级 + 中英文分流）
├── core_agnes.py           # Agnes 视频/图像主链
└── ...
```

---

## 打包成 exe（可选）

仓库提供 `小臭玩AI.spec`（PyInstaller），可打包为免装 Python 的独立程序：

```bash
pip install pyinstaller
pyinstaller 小臭玩AI.spec
```

产物在 `dist/小臭玩AI/`。首次运行会在 `~/Documents/小臭玩AI/` 生成 `config.json`，填好 key 即可用。

> ⚠️ **一个边界要说明白**：exe 本身免装 Python，但「写代码 / 做 PPT / 数据分析」这类
> **代码执行能力，需要本机有 Python 解释器**。程序会从 PATH 和常见安装位置自动探测
> （也可在设置里指定路径），并按「装了更多常用库」择优；没装时其余功能照常，
> 启动时会**明确提示该能力不可用**，而不是等你用到才报错。所需库见 `requirements.txt` 末节。

打进产物目录的只有 `config.example.json`（脱敏模板），**不含真实配置**；
分发前建议先跑一次发布门禁：

```bash
python release_check.py     # 语法 / 回归 / 密钥扫描(含二进制) / 版本三方一致 / 打包卫生
```

---

## 安全提醒

- `config.json` 含你的 API Key，**别分享、别上传公网**。
- `~/Documents/小臭玩AI/` 下有聊天记录、记忆、技能等本地数据，注意保护。
- 危险工具（执行命令、系统/软件操控、浏览器点击）默认需要确认；请勿在不受信环境开启「免确认」模式。
- 工具审计有两本账：`logs/tool_audit.jsonl`（主对话）和 `logs/legion_tool_audit.jsonl`（军团）。字段相同（`ts` / `time` / `origin` / `tool` / `args_digest` / `args_preview` / `decision` / `rule` / `reason` / `by`），用 `origin` 区分通道。只读合并见 `tool_audit.merge_ledgers`。
- 聊天页 WebEngine **只放行** `localres://`、工作区内的 `file://`，以及 `config.json` 里显式列出的 `webengine_allow_hosts`。页面自己的加载（主框架 `data:text/html`，且不是点击）可以过；点开的 `data:` 链接和其余外链不会留在页面里。
- **只有冻结打包**（`sys.frozen`）才会设置 `QTWEBENGINE_DISABLE_SANDBOX=1`。源码运行默认不关 Chromium 沙箱；你自己设了该环境变量则尊重原值。

---

## 许可证

源码可获得（Source Available），**禁止商用**。全文见 [LICENSE](LICENSE)。二次开发与分发请同时遵守相关法律法规与各模型服务商条款。
