# -*- mode: python ; coding: utf-8 -*-

datas = [('config.example.json', '.'), ('agent_rules.md', '.'), ('skills', 'skills'), ('images', 'images'), ('icon.ico', '.'), ('browser_runner.py', '.'), ('browser_extension', 'browser_extension'),
          # 统一视频内核：video-agent/core 整包随附为 exe 同目录下的 `core` 包
          ('../video-agent/core', 'core'),
          # v4.275.0：Silero VAD 模型，打包后离线做语音端点。不进 torch。
          ('models/silero_vad.onnx', 'models')]
binaries = []
hiddenimports = ['jieba', 'toast', 'empty_state', 'PySide6', 'PySide6.QtPrintSupport', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineCore', 'chat_web', 'requests', 'psutil', 'watchdog', 'skill_manager_ui', 'clipboard_monitor', 'mcp_client', 'rag', 'ui', 'agent', 'agent_node', 'tools', 'config', 'skill_loader', 'memory_store', 'context_manager', 'session', 'browser_control_tools', 'chart_generator', 'database_tools', 'sandbox', 'search', 'skill_installer_tools', 'software_control_tools', 'step_tracer', 'structured_logger', 'system_control_tools', 'task_graph', 'token_compressor', 'voice', 'webhook_server', 'permissions', 'risk', 'cryptography', 'docx', 'perf_baseline', 'onboarding', 'harness', 'task_resume', 'trace_log', 'skill_review', 'digital_twin_panel', 'director_panel', 'video_pipeline', 'automation', 'automation_panel', 'browser_bridge', 'route_log', 'prompt_cache', 'tool_schema_budget',
               # v4.111 工具管理器：与 skill_manager_ui 同为函数内延迟导入，
               # 静态分析扫不到，必须显式登记，否则打包后点菜单报 ModuleNotFoundError。
               'tool_manager_ui',
               # 统一内核桥接 + video-agent/core 包（让 PyInstaller 静态收集 core.*）
               'core_agnes', 'core', 'core.agnes', 'core.media', 'core.config', 'core.models', 'core.pipeline', 'core.script', 'core.zhipu', 'core.__init__',
               # v4.120.1 补漏：数字人分身 + 视频导演台共用的 VLM QC 模块，打包前缺失导致启动崩溃
               'vision_qc',
               # v4.265.0 WebEngine 白名单：chat_web.acceptNavigationRequest 内延迟导入，
               # 静态分析扫不到。漏登记则打包后导航白名单整段按拒绝（聊天区外链全灭）。
               'webengine_policy',
               # v4.121 Agent 军团：数据层 + 波次执行器 + 面板界面。
               # legion_ui 在 ui.py 里是函数内延迟导入（防御式），静态分析扫不到，必须显式登记，
               # 否则打包后点「⚔️ Agent 军团」按钮会报 ModuleNotFoundError。
               'legion', 'legion_worker', 'legion_ui', 'legion_feedback',
               # v4.128 Agnes 文本模型调用层：在 ui._agent_call / video_pipeline 里
               # 均为函数内延迟导入，静态分析扫不到，必须显式登记，否则打包后
               # 军团与导演台的文本环节会 ModuleNotFoundError。
               'agnes_text',
               # v4.129 产物分层落盘：tools._products_dir / ui 归档 / video_pipeline
               # 全是函数内延迟导入，不登记则打包后新产物退回旧平铺路径（静默降级，最难查）。
               'product_layout',
               # v4.195 批⑨ 证据登记处：agent._handle_tool_result 内为延迟导入
               # （与本清单里 tool_manager_ui / legion / agnes_text 同一个坑：
               # 函数内 import 静态分析扫不到）。漏登记的表现是打包后工具调用
               # 照常执行但**没有任何证据入账**，回验全线静默降级 —— 难查且无声。
               'evidence',
               # v4.196 批⑫ 记忆准入关 / 批⑬ 不确定性决策表：同为函数内延迟导入
               # （agent._auto_remember / ui._audit_tone_evidence）。漏登记的表现
               # 不同但一样静默：前者「所有提炼条目都写不进去」，后者「语气层整体不生效」。
               'memory_gate', 'uncertainty',
               # v4.216.0 拆分 ui.py / agent.py 拆出的 6 个新模块。
               # 虽然目前都是顶层 import（静态分析能扫到），但 ui_audit_mixin /
               # agent_text 是本轮新引入的间接层，显式登记以杜绝
               # 「源码能跑、打包后 ModuleNotFoundError」这类只在 exe 上出现的坑。
               'theme_tokens', 'ui_widgets', 'ui_workers', 'ui_msg',
               'ui_audit_mixin', 'agent_text',
               # v4.264.0 专注对话：纯逻辑 + ChatWindow mixin。顶层 import，
               # 仍显式登记，避免打包后 ModuleNotFoundError。
               'ui_focus', 'ui_focus_host',
               # v4.291.0 任务容器 + 气泡格式化族（ui.py 顶层 import，仍显式登记）
               'ui_task_container_mixin',
               # v4.336.0 导出族从 ui.py 外移（ui.py 顶层 import，仍显式登记）
               'ui_export_mixin',
               # v4.267.0 路由纯判定从 ChatWindow 外移。ui.py 顶层 import，
               # 仍显式登记，避免打包后 ModuleNotFoundError。
               'ui_routing',
               # v4.225.0 新增两个模块：intent（统一意图对象）+
               # task_state（任务账本）。两者都是 agent.py / ui.py 里的动态 import，
               # 显式登记以杜绝（静态分析扫不到，打包后 exe 报 ModuleNotFoundError）。
               'intent', 'task_state',
               # v4.225：任务账本接线 mixin（从 agent.py 抽出以守住 <2400 红线）
               'agent_task_mixin',
               # v4.226.0 新增三个模块：agent_loop（四阶段循环判定层）+
               # skill_meta（技能元数据分级校验）。agent.py 顶层 import agent_loop，
               # 但 agent_loop 由 agent_loop_mixin 在运行时按需调用，混合场景下
               # 静态分析可能漏扫 —— 与 v4.225 同理显式登记，杜绝 exe 报
               # ModuleNotFoundError（源码能跑、打包后炸，是最难查的一类坑）。
               'agent_loop', 'agent_loop_mixin', 'skill_meta',
               # v4.226~v4.227 新增模块，显式登记以杜绝 exe 报 ModuleNotFoundError
               # （源码能跑、打包后炸，是最难查的一类坑）：
               #   agent_result_mixin  —— agent.py 承接 _handle_tool_result 的 mixin，
               #                          让完整 ToolResult 贯穿 UI/账本/证据三处判定。
               #   untrusted_boundary   —— 不可信内容边界（规则驱动清单 + 伪造闭合标签中和）。
               #                          agent.py 只做 re-export，但真实实现在此，
               #                          PyInstaller 静态分析对 re-export 的追踪不稳。
               #   tool_verifiers_227   —— 执行后验证器注册表（db 三写 / write_file 硬验）。
               #                          由 tools.py 在**导入期** import 才生效
               #                          （注册是模块级副作用，晚于首次 exec_tool 调用就失效），
               #                          漏登记的表现是「验证链静默空转」——不报错，只是永不验证。
               'agent_result_mixin', 'untrusted_boundary', 'tool_verifiers_227',
               #   agent_memory_mixin    —— v4.236 自动记忆接线（从 agent.py 尾部抽出）。
               #                          agent.py 顶层 import 就会带上类本体，但
               #                          AUTO_REMEMBER_PROMPT 那段提示词是**模块级常量**，
               #                          漏登记的表现最阴：不报错，只是提取提示词变空，
               #                          自动记忆从此永远提炼不出任何条目。
               'agent_memory_mixin',
               # v4.282.2：v4.275.0 的连续对话(VAD)已在 v4.282.0 回退，
               # voice_vad/voice_turn/voice_session 三模块随之删除（死代码清理），
               # onnxruntime 仅被 voice_vad 使用，一并撤下。
               ]


a = Analysis(
    ['main.py'],
    pathex=['../video-agent'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 以下重型 ML 库 app 运行时从不 import（源码无 torch/transformers/sklearn 引用），
        # 仅是 scipy→array_api_compat 的传递依赖。PyInstaller 在「找二进制依赖」的隔离子进程里
        # import torch 会 0xC0000005 崩溃（3221225477）。排除后 scipy/numpy/pandas/matplotlib 不受影响。
        'torch', 'torchvision', 'torchaudio',
        'tensorflow', 'keras',
        'scipy._lib.array_api_compat.torch',
        'scipy._lib.array_api_compat.cupy',
        'scipy._lib.array_api_compat.dask',
        'cupy', 'dask', 'sympy',

        # ---------- v4.152 打包面瘦身 ----------
        # 这四个包在**全部 349 个源码文件（含 core/）里零 import**，却出现在包里，
        # 实测占 _internal 约 298.6 MB / 1076 MB（28%）：
        #     cv2 138.1 MB | pyarrow 77.3 MB | scipy 67.1 MB(含 libs) | pandas 16.1 MB
        # 反向依赖查证：requires 它们的只有 modelscope / paddleocr / streamlit / altair /
        # scikit-learn / easyocr / sentence-transformers 等 —— **这些包同样没被打进包**，
        # 与本程序无运行关系（推测是某条 hook 的传递收集）。
        #
        # ⚠️ 以下三个虽然也"体积可疑"，但是**真传递依赖**，绝不能一起排：
        #     lxml         ← python-docx (docx) 依赖
        #     pdfminer.six ← pdfplumber 依赖
        #     numpy        ← matplotlib / sounddevice / rag 依赖
        #
        # 排除后必须验证：启动冒烟 + 全量回归（尤其 chart_generator→matplotlib、
        # rag→docx/pdfminer、voice→sounddevice/numpy 这几条链）。
        'cv2', 'pyarrow', 'scipy', 'pandas',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='小臭玩AI',
    icon='icon.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # v4.147: 关 UPX 压缩——Qt DLL 巨大，UPX 既拖长构建又吃内存峰值（易触发后台 Job 回收），还可能和 Qt6Core 运行时加载不兼容导致 0xc0000409 崩溃
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,  # v4.147: 关 UPX 压缩——Qt DLL 巨大，UPX 既拖长构建又吃内存峰值（易触发后台 Job 回收），还可能和 Qt6Core 运行时加载不兼容导致 0xc0000409 崩溃
    upx_exclude=[],
    name='小臭玩AI',
)
