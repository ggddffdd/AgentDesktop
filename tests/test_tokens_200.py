# -*- coding: utf-8 -*-
"""test_tokens_200 —— 三期①间距 token + 三期②标签族收口 的守卫

    python tests/test_tokens_200.py

判据设计原则（沿用 L160/L161 的教训）
----------------------------------
判据打在**性质**上，不打在源码字面量上；每条都要能被「注入一个真实会犯的错」
打红（`_perturb_200.py` 负责验证这一点，全绿不等于有效）。

四条主防线：
A 间距 token 的派生关系（不是第二份手写字典）
B 标签族改写前/后的 QSS **属性集合等价**（视觉零变化的可执行定义）
C 收口干净度（残留裸写只能等于已豁免的 backlog 数，新增即红）
D label_* 必须联动字号 token（证明它们不是写死的字符串副本）
"""
import ast
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAIL = []


TOTAL = 0


def check(name, ok, extra=""):
    global TOTAL
    TOTAL += 1
    tag = "OK  " if ok else "FAIL"
    print(f"  [{tag}] {name}" + (f"  — {extra}" if extra and not ok else ""))
    if not ok:
        FAIL.append(name)


# ---------------------------------------------------------------- 环境
try:
    import theme_qss as tq
    from ui import THEME
except Exception as e:  # pragma: no cover
    print(f"环境不可用：{e}")
    sys.exit(1)

import _qss_scan_lib as Q  # noqa: E402

print("\n=== A 间距 token：派生而非镜像 ===")
EXPECT_S = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 20, "xxl": 24}
src_th = open(os.path.join(ROOT, "ui.py"), encoding="utf-8").read()
src_tq = open(os.path.join(ROOT, "theme_qss.py"), encoding="utf-8").read()

check("A1 THEME 有六档 space_*", all("space_" + k in THEME for k in EXPECT_S))
check("A2 取值 == 设计稿 §3.3", {k: THEME.get("space_" + k) for k in EXPECT_S} == EXPECT_S,
      f"实际 {({k: THEME.get('space_' + k) for k in EXPECT_S})}")
check("A3 派生关系成立（S 来自 THEME，不是第二份手写）",
      all(tq.S[k] == THEME["space_" + k] for k in EXPECT_S))
check("A4 S 是 int / gap 是带 px 的 str",
      all(isinstance(tq.S[k], int) and isinstance(tq.gap(k), str)
          and tq.gap(k) == f"{tq.S[k]}px" for k in EXPECT_S))
# 若 theme_qss.py 里又写死一份数字，说明退化成了 F 那种双源镜像
check("A5 theme_qss 没有第二份间距字面量",
      not any(f'"{k}": {v}' in src_tq or f"'{k}': {v}" in src_tq
              for k, v in EXPECT_S.items()),
      "theme_qss.py 里出现了写死的间距数字")
check("A6 gap() 落到实处能拼出 QSS 片段",
      all(tq.gap(k).endswith("px") and tq.gap(k)[:-2].isdigit() for k in EXPECT_S))

print("\n=== B 标签族：改前/改后属性集合等价（视觉零变化）===")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "labels_200_before.json")
check("B0 改前冻结夹具存在",
      os.path.isfile(FIXTURE), f"缺失 {FIXTURE}")


def snap_of(src_dir):
    env = Q.build_env(src_dir, tq=tq)
    out = {}
    for fn in Q.SCAN_TARGETS:
        path = os.path.join(src_dir, fn)
        if not os.path.isfile(path):
            continue
        # 补本文件的本地样式 helper（v4.201.0：`_chk_style()` 这类不在 theme_qss
        # 里的函数若解析不出来，整条 setStyleSheet 会从快照里消失，B1 直接假红）。
        # 必须每文件单独补 —— 不同文件的同名 helper 实现不同，共用 env 会串。
        fenv = dict(env)
        fenv.update(Q.local_qss_funcs(src_dir, fn, fenv))
        calls, _ = Q.parse_calls(src_dir, fn, fenv)
        bag = []
        for c in calls:
            for sel, props in c["rules"]:
                if props:
                    bag.append((sel, json.dumps(props, sort_keys=True)))
        out[fn] = bag
    return out


if os.path.isfile(FIXTURE):
    before_raw = json.load(open(FIXTURE, encoding="utf-8"))["bag"]
    # before 快照是按 {file: [[(sel, props_json)]]} 存的（snap 脚本 double-wrap 了）
    before = {fn: [tuple(x) for x in items] for fn, items in before_raw.items()}
    after_raw = snap_of(ROOT)
    after = {fn: v for fn, v in after_raw.items()}

    # v4.206.0（空状态组件化）**有意**把 8 条 QSS 从调用点搬进了组件工厂
    # （empty_state.py + theme_qss.empty_*）。这些不是走样，是搬家 ——
    # 逐条登记在下面，判据时先扣除，剩下的必须完全相等。
    # ⚠️ 为什么不直接重拍基线：重拍会把「收口零变化」这个历史锚点一起丢掉，
    #    以后再动样式就没人拦了。登记制保住了锚点，也留下了可审计的差异清单。
    # 生成方式：python _diff_206.py（差异必须全部是 before-only，无新增）
    KNOWN_MIGRATIONS_206 = {
        "ui.py": collections.Counter({
            # 会话空态（v4.112 那段内联 QSS）→ empty_state / theme_qss.empty_*
            ("", '{"QPushButton": "hover"}'): 1,
            ("QPushButton:hover", '{"background": "#1765CC"}'): 1,
            ("", '{"color": "#6B7280", "font-size": "12px"}'): 1,
            ("", '{"background": "rgba(26,115,232,0.08)", "border-radius": "22px"}'): 1,
            ("", '{"color": "#5F6368", "font-size": "13px", "font-weight": "600",'
                 ' "padding-top": "4px"}'): 1,
            ("QPushButton", '{"background": "#1A73E8", "border": "none",'
                            ' "border-radius": "16px", "color": "#FFFFFF",'
                            ' "font-size": "12px", "font-weight": "600",'
                            ' "padding": "0 16px"}'): 1,
        }),
        "automation_panel.py": collections.Counter({
            # 自动化空态那一行居中灰字 → empty_state（有意变化：补了徽章+按钮）
            ("", '{"color": "#5F6368", "font-size": "13px", "padding": "24px"}'): 1,
        }),
    }

    # v4.207.0：会话管理搜索空态从内联 QLabel 迁到 empty_state(compact=True)。
    # 旧写法 `color:#6B7280; font-size:13px; padding:12px 0`（13px 灰字）
    # → compact 形态（12px/dim，无背景）—— 属**有意的视觉变化**（窄栏需要更轻），
    # 所以按登记制扣除，而不是重拍基线（重拍会丢掉 v4.200 的历史锚点）。
    KNOWN_MIGRATIONS_207 = {
        "ui.py": collections.Counter({
            ("", '{"color": "#6B7280", "font-size": "13px", "padding": "12px 0"}'): 1,
        }),
    }

    # v4.216.0（大文件拆分）：ui.py 拆出 ui_widgets / ui_workers / ui_msg /
    # ui_audit_mixin（THEME 唯一真源迁 theme_tokens.py）。其中对话框族 /
    # TaskStatusStrip / 图标与头像工厂等 **33 条直接 setStyleSheet 词条（47 个
    # 实例）随代码原样搬进 ui_widgets.py** —— 纯搬家、零属性变化。
    # 取证（_diff_216.py，扣除 206/207/215 既有登记后）：残余差异恰好
    # ui.py before-only 与 ui_widgets.py after-only 两侧互为镜像 == True，
    # 其余文件残余为零。搬出侧 / 搬入侧分别登记，各吃 B1b / B1c 反向判据
    # （登记条目必须真被消耗，塞空条目蒙混会翻红）。
    # ⚠️ 与 KNOWN_ADDITIONS 性质不同：那边是「已存在词条 +1 实例」，
    #    这里是整条搬家 —— ui_widgets.py 是新文件，词条对新文件而言全新，
    #    但对项目而言是旧词换了住处。
    # 生成方式：python _diff_216.py
    KNOWN_MIGRATIONS_216 = {
        "ui.py": collections.Counter({
            ("", '{"QComboBox": "focus"}'): 1,
            ("", '{"QLineEdit": "focus"}'): 1,
            # v4.300 会话搜索框替代旧欢迎输入框，QSS 净迁移继续按实测消耗数锁定。
            # v4.300 侧栏导航重构再消耗两条旧 hover 标记，净迁出是 2。
            ("", '{"QPushButton": "hover"}'): 2,
            ("", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "10px"}'): 1,
            ("", '{"color": "#1A73E8", "font-size": "12px"}'): 2,
            # v4.301 生图/生视频新增两个结果标题，抵消原净迁出 3 中的两条，净迁出为 1。
            ("", '{"color": "#34A853", "font-size": "12px"}'): 1,
            # v4.264 有一处 12px 次级字留在 ui.py，净迁出是 2。
            ("", '{"color": "#5F6368", "font-size": "12px"}'): 2,
            ("", '{"color": "#5F6368", "font-size": "13px", "line-height": "1.6"}'): 2,
            ("", '{"color": "#6B7280", "font-size": "12px"}'): 1,
            ("", '{"color": "#EA4335", "font-size": "12px"}'): 2,
            ("QCheckBox", '{"color": "#202124", "font-size": "13px"}'): 1,
            ("QComboBox", '{"background": "#F7F8FC", "border": "1px solid #E5E7EB", "border-radius": "6px", "color": "#202124", "font-size": "12px", "padding": "0 8px"}'): 1,
            ("QComboBox", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "color": "#202124", "font-size": "13px", "padding": "0 8px"}'): 1,
            ("QComboBox:focus", '{"border": "1px solid #1A73E8"}'): 1,
            ("QDialog", '{"background": "#F7F8FC"}'): 1,
            ("QDialog", '{"background": "#FFFFFF", "border": "1px solid #D2D5DA", "border-radius": "10px"}'): 1,
            ("QLineEdit", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "color": "#202124", "font-size": "13px", "padding": "0 12px"}'): 1,
            ("QLineEdit", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "color": "#202124", "font-size": "13px", "padding": "8px 12px"}'): 1,
            ("QLineEdit:focus", '{"border": "1px solid #1A73E8"}'): 2,
            ("QPushButton", '{"background": "#1A73E8", "border": "none", "border-radius": "8px", "color": "#FFFFFF", "font-size": "13px", "font-weight": "500", "padding": "0 16px"}'): 1,
            ("QPushButton", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "color": "#EA4335", "font-size": "13px", "padding": "0 12px"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none", "border-radius": "6px", "color": "#6B7280", "font-size": "16px", "font-weight": "600"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none", "color": "#1A73E8", "font-size": "12px", "padding": "0 4px"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none", "color": "#202124", "font-size": "13px", "padding": "0 4px", "text-align": "left"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none", "color": "#6B7280", "font-size": "12px", "padding": "0 4px"}'): 1,
            ("QPushButton:hover", '{"background": "#E4E8F2", "color": "#EA4335"}'): 1,
            ("QPushButton:hover", '{"background": "#FCE8E6", "border-color": "#EA4335"}'): 1,
            ("QPushButton:hover", '{"color": "#5F6368"}'): 1,
        }),
    }
    # 搬入侧（after 方向登记，走 known_add 通道吃 B1c 反向判据）：
    # 内容与上面 ui.py 侧**逐字相同** —— 这是"纯搬家"的可审计证明。
    KNOWN_MIGRATION_TARGETS_216 = {
        "ui_widgets.py": collections.Counter({
            ("", '{"QComboBox": "focus"}'): 1,
            ("", '{"QLineEdit": "focus"}'): 2,
            ("", '{"QPushButton": "hover"}'): 6,
            ("", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "10px"}'): 1,
            ("", '{"color": "#1A73E8", "font-size": "12px"}'): 2,
            ("", '{"color": "#202124", "font-size": "15px", "font-weight": "600"}'): 3,
            ("", '{"color": "#34A853", "font-size": "12px"}'): 1,
            ("", '{"color": "#5F6368", "font-size": "12px"}'): 3,
            ("", '{"color": "#5F6368", "font-size": "13px", "line-height": "1.6"}'): 2,
            ("", '{"color": "#6B7280", "font-size": "12px"}'): 1,
            ("", '{"color": "#EA4335", "font-size": "12px"}'): 2,
            ("QCheckBox", '{"color": "#202124", "font-size": "13px"}'): 1,
            ("QComboBox", '{"background": "#F7F8FC", "border": "1px solid #E5E7EB", "border-radius": "6px", "color": "#202124", "font-size": "12px", "padding": "0 8px"}'): 1,
            ("QComboBox", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "color": "#202124", "font-size": "13px", "padding": "0 8px"}'): 1,
            ("QComboBox:focus", '{"border": "1px solid #1A73E8"}'): 1,
            ("QDialog", '{"background": "#F7F8FC"}'): 1,
            ("QDialog", '{"background": "#FFFFFF", "border": "1px solid #D2D5DA", "border-radius": "10px"}'): 1,
            ("QLineEdit", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "color": "#202124", "font-size": "13px", "padding": "0 12px"}'): 1,
            ("QLineEdit", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "color": "#202124", "font-size": "13px", "padding": "8px 12px"}'): 1,
            ("QLineEdit:focus", '{"border": "1px solid #1A73E8"}'): 2,
            ("QPushButton", '{"background": "#1A73E8", "border": "none", "border-radius": "8px", "color": "#FFFFFF", "font-size": "13px", "font-weight": "500", "padding": "0 16px"}'): 1,
            ("QPushButton", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "color": "#EA4335", "font-size": "13px", "padding": "0 12px"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none", "border-radius": "6px", "color": "#6B7280", "font-size": "16px", "font-weight": "600"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none", "color": "#1A73E8", "font-size": "12px", "padding": "0 4px"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none", "color": "#202124", "font-size": "13px", "padding": "0 4px", "text-align": "left"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none", "color": "#6B7280", "font-size": "12px", "padding": "0 4px"}'): 1,
            ("QPushButton:hover", '{"background": "#1765CC"}'): 1,
            ("QPushButton:hover", '{"background": "#E4E8F2", "color": "#EA4335"}'): 1,
            ("QPushButton:hover", '{"background": "#FCE8E6", "border-color": "#EA4335"}'): 1,
            ("QPushButton:hover", '{"color": "#1765CC"}'): 1,
            ("QPushButton:hover", '{"color": "#1A73E8"}'): 1,
            ("QPushButton:hover", '{"color": "#5F6368"}'): 1,
            ("QScrollArea", '{"background": "transparent", "border": "none"}'): 1,
        }),
    }

    # 与上面两条**不同性质**的一类登记：不是「旧样式迁走了」，而是
    # **同一个已知属性多了一个实例** —— 新加了一个页面外壳。
    #
    # 背景（2026-10-03）：节点画布集成步 dfd1fd8 把「画布」作为第 3 页挂进主窗口。
    # 本文件里**每一页**都按既有约定写同一句
    # `X_page.setStyleSheet(f"background:{THEME['bg']};")`
    # （welcome / chat / orchestrate / legion / image / video 全如此），
    # 画布页只是照办。B1 用**多重集**比较，同一 (sel, props) 由 6 份变 7 份也会红。
    # 但这不是样式词条变更 —— 词条早就在，配色没动过一丝；多的是「一个页面实例」。
    # 若为此去删掉画布页那一句，反而会让它成为唯一不遵守约定的页面（更糟）。
    # 所以按既有登记制显式登记，并配 B1b 同款反向判据（登记条目必须真被消耗），
    # 既保住 v4.200 历史锚点，也留下可审计的清单。
    # ⚠️ 注意边界：**全新 (sel, props) 词条仍然一律红、没有登记机制** —— 那才是样式走样。
    #    这里只吸收「已存在词条的 +1 实例」，且写死条数（多来一份照样红）。
    # v4.212.0：原唯一一条登记（画布页外壳 `{"background": "#F7F8FC"}`）随画布模块
    # 一并移除 —— 那一页没了，它的 setStyleSheet 实例也消失，留着登记会触发 B1c
    # 「登记了却没被消耗」。登记制本身保留：以后再有有意新增照此登记。
    # v4.215.0：自动化任务编辑器新增「允许执行类工具」复选框（full_tools_chk，
    # 样式与 enabled_chk 同款 label_body()）——同词条 +1 实例，照此登记。
    # v4.278.0：再加「等到空闲时段再跑」复选框（offpeak_chk），仍是同一条
    # label_body()，同词条再 +1。条数写死 2，再多一枚照样红。
    # v4.264.0 专注对话改了侧栏和输入区按钮，旧图标按钮样式从 ui.py 消失。
    # 不是重拍基线：只登记净减少的那几条。
    KNOWN_MIGRATIONS_264 = {
        "ui.py": collections.Counter({
            ("QPushButton", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB",'
                            ' "border-radius": "8px", "padding": "0"}'): 4,
            # v4.355.0：欢迎卡 hover 收敛为「只变边框」。原先这处走的是
            # KNOWN_ADDITIONS_300 的 rgba 蓝蒙版 hover 条目（已随之归零），
            # 本次实测 before→after 的纯边框 hover 净差为 3（改前 3 处，改后 4 处，
            # 但其中 1 处由 299 的额度承担），故本条由 3 调为 2。
            ("QPushButton:hover", '{"border-color": "#1A73E8"}'): 2,
            ("QPushButton", '{"background": "#FFFFFF", "border": "none",'
                            ' "border-radius": "8px", "color": "#202124",'
                            ' "font-size": "12px", "padding": "8px",'
                            ' "text-align": "left"}'): 1,
            ("QPushButton:hover", '{"background": "#D2D5DA"}'): 1,
        }),
    }

    # v4.299.0（界面美化第 1 波）：顶栏「重命名/删除」两个 32×32 按钮撤下、收进「⋯」，
    # 其样式从 ui.py 消失（before-only），按登记制扣除。生成：_dev_history/_diff_299.py。
    KNOWN_MIGRATIONS_299 = {
        "ui.py": collections.Counter({
            ("", '{"QPushButton": "hover"}'): 1,
            ("QPushButton", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "8px", "padding": "0"}'): 2,
            ("QPushButton:hover", '{"background": "#FCE8E6", "border-color": "#EA4335"}'): 1,
            ("QPushButton:hover", '{"border-color": "#1A73E8"}'): 1,
        }),
    }

    # v4.300.0（布局第 2 波）：侧栏改为「新对话 + 搜索 + 最近会话 + 轻导航」，
    # 欢迎页改为居中输入区与轻建议。下列是旧大胶囊导航、卡片墙和重复会话区
    # 撤下后的净减少；由 _dev_history/_diff_300.py 从冻结基线逐条计算，非重拍基线。
    KNOWN_MIGRATIONS_300 = {
        "ui.py": collections.Counter({
            # 顶栏重复品牌撤下，唯一品牌保留在侧栏。
            ('', '{"background": "transparent", "color": "#202124", "font-size": "16px", "font-weight": "600"}'): 1,
            ('', '{"background": "transparent", "border": "none", "color": "#202124", "font-size": "16px", "font-weight": "600"}'): 1,
            ('', '{"background": "transparent", "color": "#34A853", "font-size": "12px"}'): 1,
            ('', '{"background": "transparent", "color": "#5F6368", "font-size": "13px"}'): 1,
            ('', '{"background": "transparent", "color": "#6B7280", "font-size": "12px", "margin-top": "1px"}'): 1,
            ('', '{"background": "transparent", "color": "#6B7280", "font-size": "12px", "padding-left": "16px", "padding-top": "2px"}'): 1,
            ('', '{"background": "transparent", "color": "#FFFFFF", "font-size": "15px", "font-weight": "600"}'): 1,
            ('', '{"color": "#1A73E8", "font-size": "12px", "font-weight": "400"}'): 1,
            ('', '{"color": "#1A73E8", "font-size": "15px", "font-weight": "600", "margin-bottom": "4px"}'): 1,
            ('', '{"color": "#202124", "font-size": "28px", "font-weight": "700", "letter-spacing": "-0.5px", "margin-bottom": "24px"}'): 1,
            ('', '{"color": "#6B7280", "font-size": "12px", "font-weight": "600", "letter-spacing": "0.5px", "text-transform": "uppercase"}'): 1,
            ('QFrame', '{"color": "#E5E7EB", "max-height": "1px"}'): 1,
            ('QPushButton', '{"background": "#1A73E8", "border": "none", "border-radius": "24px", "color": "#FFFFFF"}'): 1,
            ('QPushButton', '{"background": "#1A73E8", "border": "none", "border-radius": "8px", "color": "#FFFFFF", "font-size": "15px", "font-weight": "500", "padding": "0"}'): 1,
            ('QPushButton', '{"background": "transparent", "border": "none", "border-radius": "24px", "color": "#5F6368"}'): 1,
            ('QPushButton', '{"background": "transparent", "border": "none", "border-radius": "6px", "color": "#6B7280", "font-size": "16px", "font-weight": "600"}'): 1,
            ('QPushButton:hover', '{"background": "#1765CC", "color": "#FFFFFF"}'): 1,
            ('QPushButton:hover', '{"background": "#E4E8F2", "color": "#EA4335"}'): 1,
        }),
    }

    # v4.301.0（布局第 3 波）：七页页头与滚动骨架收口到 ui_widgets，
    # 工具/任务主操作迁入共享页头。以下是旧页头、重复按钮和独立滚动区撤下后的
    # 净减少；逐条由冻结基线多重集计算，未重拍历史基线。
    KNOWN_MIGRATIONS_301 = {
        "automation_panel.py": collections.Counter({
            ('', '{"color": "#202124", "font-size": "20px", "font-weight": "700"}'): 1,
        }),
        "digital_twin_panel.py": collections.Counter({
            ('', '{"color": "#202124", "font-size": "20px", "font-weight": "700"}'): 1,
        }),
        "director_panel.py": collections.Counter({
            ('QScrollArea', '{"background": "transparent", "border": "none"}'): 1,
            ('', '{"color": "#202124", "font-size": "20px", "font-weight": "700"}'): 1,
            ('QGroupBox', '{"background": "transparent", "border": "1px solid #E5E7EB", "border-radius": "10px", "color": "#202124", "font-size": "13px", "padding": "16px 16px 12px"}'): 1,
        }),
        "ui.py": collections.Counter({
            ('', '{"color": "#5F6368", "font-size": "12px"}'): 1,
            ('QScrollArea', '{"background": "transparent", "border": "none"}'): 1,
            ('', '{"QPushButton": "hover"}'): 1,
            ('QPushButton', '{"background": "#1A73E8", "border": "none", "border-radius": "8px", "color": "#FFFFFF", "font-size": "13px", "font-weight": "500", "padding": "0 16px"}'): 1,
            ('QPushButton:hover', '{"background": "#1765CC"}'): 1,
            ('', '{"background": "#F7F8FC"}'): 1,
            ('', '{"color": "#202124", "font-size": "20px", "font-weight": "700"}'): 3,
            ('', '{"background": "transparent", "color": "#202124", "font-size": "20px", "font-weight": "700"}'): 1,
        }),
    }

    # v4.344.0（界面打磨）：删除输入框下方重复的快捷键提示 QLabel（input_hint），
    # 其 setStyleSheet 实例从 ui.py 消失（before-only 净减少 1 条）。
    # 快捷键说明仍保留在输入框 placeholder，仅去掉重复占行；登记净减少，非样式走样。
    KNOWN_MIGRATIONS_344 = {
        "ui.py": collections.Counter({
            ('', '{"color": "#6B7280", "font-size": "12px", "padding-left": "8px"}'): 1,
        }),
    }

    # v4.346.0：删除侧栏重复搜索框 —— QLineEdit:focus 样式块净减少 1。
    # 反向判据 B1b 禁止空条目：若搜索框样式仍在，此登记变未消耗触发 B1c 红。
    KNOWN_MIGRATIONS_346 = {
        "ui.py": collections.Counter({
            ('', '{"QLineEdit": "focus"}'): 1,
        }),
    }

    KNOWN_ADDITIONS = {
        "automation_panel.py": collections.Counter({
            ("QCheckBox", '{"color": "#202124", "font-size": "13px"}'): 2,
        }),
        # v4.263.0（P2 数字人自定义背景图）：数字人面板新增「自定义背景（可选）」
        # 区 —— 一个 QGroupBox 外壳（带 title 子控件，故展开为 QGroupBox +
        # QGroupBox::title + QGroupBox:title 标记 3 条）+ 一张背景预览 QLabel +
        # 一行灰字说明。这些样式全部复用既有 token（THEME['bg'] 等），属「新增
        # 控件实例」而非「样式走样」，按登记制吸收；P2 那 5 条写死，多来一份照样红。
        # v4.265.0：缺视觉 key 横幅（导演台 + 数字人各一处）。琥珀底是「跳过 ≠ 通过」
        # 的产品色，不是主题漂移；各文件条数写死 1，多挂一份照样红。
        "director_panel.py": collections.Counter({
            ('', '{"background": "#FFF4D6", "border": "1px solid #E8C36A",'
                 ' "border-radius": "8px", "color": "#9A6700",'
                 ' "font-size": "12px", "font-weight": "600",'
                 ' "padding": "6px 10px"}'): 1,
            # v4.270 需求卡旁白说明仍在；v4.301 共享页头替换旧导演台副标题后，
            # 相对冻结基线的净新增回到 0，旧 +1 登记同步撤掉，防止过期豁免。
        }),
        "digital_twin_panel.py": collections.Counter({
            ('', '{"background": "#FFF4D6", "border": "1px solid #E8C36A",'
                 ' "border-radius": "8px", "color": "#9A6700",'
                 ' "font-size": "12px", "font-weight": "600",'
                 ' "padding": "6px 10px"}'): 1,
            ('', '{"color": "#5F6368", "font-size": "12px"}'): 1,
            ('QGroupBox', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB",'
                          ' "border-radius": "10px", "color": "#202124",'
                          ' "font-size": "13px", "margin-top": "8px",'
                          ' "padding": "12px 12px"}'): 1,
            ('', '{"QGroupBox": ":title"}'): 1,
            ('QGroupBox::title', '{"left": "10px", "padding": "0 8px",'
                                 ' "subcontrol-origin": "margin"}'): 1,
            ('QLabel', '{"background": "#F7F8FC", "border": "1px solid #E5E7EB",'
                       ' "border-radius": "8px", "color": "#5F6368",'
                       ' "font-size": "12px"}'): 1,
            # v4.271.0：「更多选项」多一枚复选框，样式仍是既有 _chk_style()。
            # 五条是这一枚展开出来的，再多一枚照样红。
            ('QCheckBox', '{"color": "#202124", "font-size": "13px", "spacing": "6px"}'): 1,
            ('', '{"QCheckBox": ":indicator"}'): 1,
            ('QCheckBox::indicator', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB",'
                                     ' "border-radius": "6px", "height": "16px",'
                                     ' "width": "16px"}'): 1,
            ('', '{"QCheckBox": ":indicator:checked"}'): 1,
            ('QCheckBox::indicator:checked', '{"background": "#1A73E8",'
                                             ' "border": "1px solid #1A73E8"}'): 1,
        }),
        # v4.264.0 专注对话：侧栏「更多」、工具进度条、输入区按钮。
        # 词条是新的，配色仍是既有 THEME 值。条数写死，多一份照样红。
        "ui.py": collections.Counter({
            ("QPushButton", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB",'
                            ' "border-radius": "8px", "color": "#202124",'
                            ' "font-size": "16px", "font-weight": "600",'
                            ' "padding": "0"}'): 1,
            ("QFrame", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB",'
                       ' "border-radius": "10px"}'): 1,
            ("", '{"background": "transparent", "color": "#202124",'
                 ' "font-size": "13px"}'): 1,
            ("QPushButton", '{"background": "transparent", "border": "none",'
                            ' "color": "#1A73E8", "font-size": "12px",'
                            ' "padding": "0 8px"}'): 1,
            ("QPushButton:hover", '{"color": "#1765CC"}'): 1,
            ("", '{"background": "transparent", "color": "#5F6368",'
                 ' "font-size": "12px"}'): 1,
            ("QPushButton", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB",'
                            ' "border-radius": "16px", "color": "#5F6368",'
                            ' "font-size": "12px", "padding": "0 12px"}'): 1,
            ("QPushButton:hover", '{"border-color": "#EA4335", "color": "#EA4335"}'): 2,
            ("QPushButton:hover", '{"background": "#E4E8F2", "color": "#202124"}'): 1,
            # v4.271.0：高级五档里多一句 route_complex_v1 提示，复用 12px 灰字。
            # v4.274.0：高级选项上方再加一句「日常用上面三档就够」，同一条样式 +1。
            ("", '{"color": "#6B7280", "font-size": "12px", "padding-left": "4px"}'): 4,
            ("QPushButton", '{"background": "transparent", "border": "none",'
                            ' "color": "#5F6368", "font-size": "12px",'
                            ' "padding": "0 4px", "text-align": "left"}'): 1,
            ("QPushButton:hover", '{"color": "#202124"}'): 1,
            ("", '{"color": "#202124", "font-size": "13px", "font-weight": "600",'
                 ' "padding-top": "4px"}'): 1,
            ("QPushButton", '{"background": "#FFFFFF", "border": "1px solid #E5E7EB",'
                            ' "border-radius": "8px", "color": "#202124",'
                            ' "font-size": "12px", "padding": "0 12px",'
                            ' "text-align": "left"}'): 1,
            ("", '{"color": "#6B7280", "font-size": "12px", "padding-left": "20px"}'): 1,
            # v4.300：欢迎页圆形发送钮仍保留；旧输入框、白卡和大胶囊导航已由新结构替代。
            ('QPushButton', '{"background": "#1A73E8", "border": "none", "border-radius": "17px", "color": "#FFFFFF", "font-size": "16px", "font-weight": "600"}'): 1,
        }),
        "ui_widgets.py": collections.Counter({
            # v4.330.0：ConfirmDialog._list 加等宽字体（纯文本差异预览），旧 line-height 词条被带
            # font-family 的新词条替换；只是换样式串， Still 走既有 THEME token，无写死色值。
            ("", '{"color": "#202124", "font-family": "Consolas,\'Microsoft YaHei UI\',monospace", "font-size": "13px", "line-height": "1.55"}'): 1,
        }),
    }

    # v4.300.0 新增侧栏会话行、搜索框、轻导航及欢迎页快速操作条。
    # 23 个词条、25 个实例全部使用既有 THEME/token；写死数量，后续多一条仍会红。
    # v4.345.0（对话主页控制项整理）：新增单一控制面板 + 生成工作台并排布局。
    # 全部复用既有 THEME token，属「新增控件实例」非「样式走样」，按登记制吸收。
    # 各条数写死，多来一份照样红。
    KNOWN_ADDITIONS_345 = {
        "ui.py": collections.Counter({
            ('QFrame#chatControlPanel', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "10px"}'): 1,
        }),
        "ui_widgets.py": collections.Counter({
            ('QScrollArea', '{"background": "transparent", "border": "none"}'): 1,
            ('QSplitter', '{"background": "transparent", "border": "none"}'): 1,
            ('', '{"QSplitter": ":handle"}'): 1,
            ('QSplitter::handle', '{"background": "#E5E7EB", "margin": "0 2px"}'): 1,
        }),
        "digital_twin_panel.py": collections.Counter({
            ('', '{"background": "transparent"}'): 1,
        }),
    }

    KNOWN_ADDITIONS_300 = {
        "ui.py": collections.Counter({
            ('', '{"background": "rgba(26,115,232,0.08)", "border-radius": "10px", "color": "#1A73E8", "font-size": "12px", "font-weight": "600", "padding": "6px 12px"}'): 1,
            ('', '{"background": "transparent", "border": "none", "color": "#202124", "font-size": "13px", "font-weight": "600"}'): 1,
            ('', '{"background": "transparent", "border": "none", "color": "#6B7280", "font-size": "12px"}'): 1,
            ('', '{"background": "transparent", "color": "#1A73E8", "font-size": "13px", "font-weight": "600"}'): 1,
            # v4.301 工具页旧副标题撤下后，这条透明灰字的净新增由 2 调整为 1。
            ('', '{"background": "transparent", "color": "#5F6368", "font-size": "12px"}'): 1,
            ('', '{"background": "transparent", "color": "#6B7280", "font-size": "12px", "font-weight": "600"}'): 1,
            ('', '{"background": "transparent", "color": "#6B7280", "font-size": "12px", "padding-left": "12px", "padding-top": "2px"}'): 1,
            ('', '{"color": "#202124", "font-size": "32px", "font-weight": "700", "letter-spacing": "-0.5px", "line-height": "1.3"}'): 1,
            ('QFrame#welcomeQuickBox', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "16px"}'): 1,
            ('QLineEdit', '{"background": "transparent", "border": "none", "color": "#202124", "font-size": "15px", "padding": "10px 0"}'): 1,
            ('QPushButton', '{"background": "#1A73E8", "border": "none", "border-radius": "10px", "color": "#FFFFFF", "font-size": "13px", "font-weight": "600"}'): 1,
            ('QPushButton', '{"background": "#F1F3F4", "border": "none", "border-radius": "8px", "color": "#5F6368", "font-size": "12px", "padding": "0 12px"}'): 1,
            ('QPushButton', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "10px", "text-align": "left"}'): 1,
            ('QPushButton', '{"background": "rgba(26,115,232,0.08)", "border": "none", "border-radius": "8px", "color": "#1A73E8"}'): 1,
            ('QPushButton', '{"background": "transparent", "border": "none", "border-radius": "8px", "color": "#5F6368"}'): 2,
            ('QPushButton', '{"background": "transparent", "border": "none", "color": "#1A73E8", "font-size": "12px", "padding": "0 6px"}'): 1,
            ('QPushButton', '{"background": "transparent", "border": "none", "color": "#202124", "font-size": "15px", "font-weight": "600", "padding": "0 4px", "text-align": "left"}'): 1,
            ('QPushButton:hover', '{"background": "#E4E8F2"}'): 1,
            # v4.355.0：欢迎卡 hover 收敛为「只改边框」，这条 rgba 蓝蒙版 hover 随之消失
            # （1 → 0）。登记额度同步扣除，保证 B1c「登记必须被消耗」仍守得住。
            ('QPushButton:hover', '{"background": "rgba(26,115,232,0.08)", "border-color": "#1A73E8"}'): 0,
            ('QPushButton:hover', '{"background": "rgba(26,115,232,0.08)", "color": "#1A73E8"}'): 1,
        }),
    }

    # v4.301.0 新增共享工作区页头、白卡和结果标题；导演台参数卡有意改为
    # 白底 12px 圆角。所有颜色/字号仍来自既有 THEME/token，数量写死防继续膨胀。
    KNOWN_ADDITIONS_301 = {
        "digital_twin_panel.py": collections.Counter({
            ('', '{"color": "#202124", "font-size": "15px", "font-weight": "600"}'): 1,
        }),
        "director_panel.py": collections.Counter({
            ('QGroupBox', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "12px", "color": "#202124", "font-size": "13px", "padding": "16px 16px 12px"}'): 1,
        }),
        "ui_widgets.py": collections.Counter({
            ('', '{"background": "transparent"}'): 3,
            ('', '{"background": "transparent", "color": "#202124", "font-size": "20px", "font-weight": "700"}'): 1,
            ('', '{"background": "transparent", "color": "#5F6368", "font-size": "12px"}'): 1,
            ('QFrame#workspaceCard', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "12px"}'): 1,
            # v4.330.0：ConfirmDialog 确认内容放进 _list_box 滚动区，透明滚动区实例 +1（1→2）。
            ('QScrollArea', '{"background": "transparent", "border": "none"}'): 2,
            ('QPushButton', '{"background": "#1A73E8", "border": "none", "border-radius": "10px", "color": "#FFFFFF", "font-size": "13px", "font-weight": "600", "padding": "0 16px"}'): 1,
            ('', '{"QPushButton": "focus"}'): 1,
            ('QPushButton:focus', '{"border": "2px solid #FFFFFF"}'): 1,
            ('', '{"QPushButton": "hover"}'): 1,
            ('QPushButton:hover', '{"background": "#1765CC"}'): 1,
            ('', '{"QPushButton": "disabled"}'): 1,
            ('QPushButton:disabled', '{"background": "#A6C4F0", "color": "#FFFFFF"}'): 1,
        }),
    }

    # v4.347.0：六页布局整理（导演台分行 / 军团留白 / 自动化计数 / 工具箱卡片 / 设置合卡 / 编排分区）。
    # 新增样式实例与净迁出按冻结基线多重集实测登记；反向判据 B1b/B1c 禁止空条目。
    KNOWN_ADDITIONS_347 = {
        "ui.py": collections.Counter({
            ('', '{"background": "#F1F3F4", "border-radius": "10px", "color": "#6B7280", "font-size": "12px", "padding": "2px 8px"}'): 1,
            ('', '{"background": "transparent", "border": "none", "color": "#5F6368", "font-size": "12px"}'): 1,
            ('', '{"background": "transparent", "color": "#202124", "font-size": "15px", "font-weight": "600"}'): 4,
            ('', '{"color": "#202124", "font-size": "12px", "font-weight": "600"}'): 1,
            ('', '{"color": "#202124", "font-size": "15px", "font-weight": "600"}'): 1,
            ('', '{"color": "#5F6368", "font-size": "12px", "font-weight": "600"}'): 1,
            ('QFrame', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "10px"}'): 1,
            ('QFrame', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "12px"}'): 1,
            ('QPushButton', '{"background": "transparent", "border": "none", "color": "#202124", "font-size": "13px", "font-weight": "600", "padding": "0 2px", "text-align": "left"}'): 1,
            ('QPushButton:hover', '{"color": "#1A73E8"}'): 1,
            ('QWidget#settingsInfoCard', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "10px"}'): 1,
        }),
        "director_panel.py": collections.Counter({
            ('', '{"color": "#5F6368", "font-size": "12px"}'): 1,
        }),
    }
    KNOWN_MIGRATIONS_347 = {
        "ui.py": collections.Counter({
            ('', '{"QPushButton": "hover"}'): 1,
            ('', '{"color": "#202124", "font-size": "20px", "font-weight": "700"}'): 1,
            ('', '{"color": "#6B7280", "font-size": "12px", "font-weight": "600"}'): 1,
            ('QPushButton', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "10px", "color": "#202124", "font-size": "13px", "font-weight": "500", "padding": "8px 12px", "text-align": "left"}'): 1,
            ('QPushButton', '{"background": "#FFFFFF", "border": "none", "border-radius": "8px", "color": "#202124", "font-size": "13px", "padding": "8px 8px", "text-align": "left"}'): 1,
            ('QPushButton:hover', '{"background": "#D2D5DA"}'): 1,
            ('QPushButton:hover', '{"background": "#FFFFFF", "border-color": "#1A73E8"}'): 1,
            ('QWidget#settingsInfoCard', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB", "border-radius": "10px", "padding": "16px"}'): 1,
        }),
        "director_panel.py": collections.Counter({
            ('', '{"color": "#202124", "font-size": "13px"}'): 4,
            ('', '{"color": "#6B7280", "font-size": "12px"}'): 1,
        }),
    }

    # v4.348.0：欢迎页能力卡窄窗口两列 / 交付物面板操作收进菜单+可拖宽 / 编排页纵向滚动。
    # 迁移侧 = 三个旧底部按钮（打开产物 / 军团图表 / 归档）合并为一个「产物操作」按钮；
    # 新增侧 = 卡片宿主透明底 + 新产物操作按钮样式。按冻结基线多重集实测登记。
    KNOWN_ADDITIONS_348 = {
        "ui.py": collections.Counter({
            ('', '{"background": "transparent"}'): 1,
            ('QPushButton', '{"background": "transparent", "border": "1px solid #E5E7EB", "border-radius": "10px", "color": "#5F6368", "font-size": "13px", "padding": "0 12px", "text-align": "left"}'): 1,
        }),
    }
    KNOWN_MIGRATIONS_348 = {
        "ui.py": collections.Counter({
            ('', '{"QPushButton": "hover"}'): 2,
            ('QPushButton', '{"background": "transparent", "border": "1.5px solid #E5E7EB", "border-radius": "10px", "color": "#5F6368", "font-size": "13px", "font-weight": "500", "padding": "0 12px", "text-align": "left"}'): 3,
            ('QPushButton:hover', '{"background": "#F1F3F4", "border-color": "#D2D5DA", "color": "#202124"}'): 2,
        }),
    }


    # v4.355.0：欢迎卡 hover 由「边框色 + 背景色同变」收敛为「只变边框色」。
    # 搬出侧 = 白底+蓝边框的 hover 词条少 1 条（before-only 实测）；
    # 搬入侧 = 纯边框 hover 词条多 1 条（after-only 实测）。
    # 这是**有意的视觉变更**（用户明确选定「只改边框不改背景」），不是重拍基线。
    # 生成方式：_diff355.py 直接调 _qss_scan_lib 复算 before/after 多重集差，
    # 逐条与 before-only / after-only 清单对齐，不做任何猜测。
    KNOWN_MIGRATIONS_355 = {
        "ui.py": collections.Counter({}),
    }
    KNOWN_ADDITIONS_355 = {
        "ui.py": collections.Counter({
            # v4.356.0：tooltip 样式作用域收口。欢迎卡与会话行都自设 setStyleSheet，
            # 中间容器层截断了祖先 QToolTip 规则 → tooltip 回落成纯黑底（实测取证，
            # v4.357.0 修正了归因：与控件自身是否自设样式表无关，见 test_tooltip_scope_356
            # 模块头的四组对照）。各处拼上 theme_qss.tooltip_qss()，产出同一
            # (sel, props) 词条 → 实例累加。属「新增控件实例」非样式走样：色值全部取
            # THEME token，无写死色值。
            # 注意：本波同时把 tooltip_qss 加进 _qss_scan_lib.QSS_FUNCS 白名单——
            # 之前它不在白名单，eval_expr 求不出 → **整条 setStyleSheet 从快照消失**，
            # 那些语句会变成护栏盲区（以后写死色值也没人拦）。白名单补上才看得到。
            # 计数 3 = 欢迎卡（v4.356.0）+ 会话行（v4.356.0）+ 工具箱技能卡片（v4.357.0）。
            # v4.357.0 接入的欢迎页发送按钮与导演台 _StepChip 产出同一 (sel, props) 词条
            # 且都在 ui.py 里，净增计到的是「词条数 + 实例数」——实测净增后值为 3。
            # 数的是快照里出现的实例数，不是接入点个数。
            # ⚠️ 每接一处先实测再改这里，不要凭接入点个数直接 +1。
            ('QToolTip', '{"background": "#FFFFFF", "border": "1px solid #E5E7EB",'
                         ' "border-radius": "8px", "color": "#202124",'
                         ' "font-size": "12px", "padding": "8px 12px"}'): 3,
        }),
    }


    files = sorted(set(before) | set(after))
    for fn in files:
        cb = collections.Counter(before.get(fn, []))
        ca = collections.Counter(after.get(fn, []))
        # 三批迁移登记合并：v4.206 的 8 条 + v4.207 的 1 条 + v4.216 的 47 条（搬出侧）
        known = (KNOWN_MIGRATIONS_206.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_207.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_216.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_264.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_299.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_300.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_301.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_344.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_346.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_347.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_348.get(fn, collections.Counter())
                 + KNOWN_MIGRATIONS_355.get(fn, collections.Counter()))
        # known_add 通道：既吸收「同词条 +1 实例」，也吸收 v4.216 搬入侧（新文件词条）
        known_add = (KNOWN_ADDITIONS.get(fn, collections.Counter())
                     + KNOWN_ADDITIONS_300.get(fn, collections.Counter())
                     + KNOWN_ADDITIONS_301.get(fn, collections.Counter())
                     + KNOWN_ADDITIONS_345.get(fn, collections.Counter())
                     + KNOWN_MIGRATION_TARGETS_216.get(fn, collections.Counter())
                     + KNOWN_ADDITIONS_347.get(fn, collections.Counter())
                     + KNOWN_ADDITIONS_348.get(fn, collections.Counter())
                     + KNOWN_ADDITIONS_355.get(fn, collections.Counter()))

        # 扣掉已登记的有意迁移后，剩下的差异必须为零
        rest_before = cb - ca - known
        # 扣掉已登记的「同词条 +1 实例」后，剩下的**新增**一律红
        rest_after = ca - cb - known_add
        check(f"B1[{fn}] 属性多重集等价（已扣除登记的 {sum(known.values())} 条迁移"
              f" + {sum(known_add.values())} 条新增实例）",
              (not rest_before) and (not rest_after),
              f"未登记改前差异 {len(rest_before)} / 改后差异 {len(rest_after)}"
              + (f" | 例 {list(rest_before)[:2]}" if rest_before else ""))
        # 反向判据：登记的条目必须真的被消耗 —— 清单里塞一条不存在的差异蒙混过关
        unused = known - (cb - ca)
        check(f"B1b[{fn}] 登记的迁移条目都被真正消耗（不许塞空条目）",
              not unused, f"未被消耗 {len(unused)} 条：{list(unused)[:1]}")
        # 反向判据（新增实例同理）：登记了却没多出来 → 说明这行登记已经过期/写错，
        # 会悄悄放宽后续的判断（拉高阈值后真实走样就溜过去了）。
        unused_add = known_add - (ca - cb)
        check(f"B1c[{fn}] 登记的新增实例/搬入词条都被真正消耗（不许塞空条目）",
              not unused_add, f"未被消耗 {len(unused_add)} 条：{list(unused_add)[:1]}")
    check("B2 快照非空（防止负负得正的空比对）",
          sum(len(v) for v in before.values()) > 400,
          f"before 仅 {sum(len(v) for v in before.values())} 条")

print("\n=== C 收口干净度：不许回到裸写 ===")
# 重跑一次勘查，剩下的「可自动收口却还是裸写」的条目应当正好等于豁免数
# 12px + text 色这 4 处是非标组合（theme_qss 无对应默认函数），本期显式留白；
# 因为不在上表的语义集合里，count_raw_labels 不会统计它们，故豁免数为 0。
EXEMPT = 0


def _uses_theme_qss(node):
    """参数的 AST 里有没有调用 theme_qss 的标签函数（= 已收口）。

    必须看**源码形态**而不是求值结果：收口后的 `label_second()` 求值出来仍是
    `color:dim;font-size:12px`，用结果判「是否裸写」会把已收口的 83 处全算成残留。
    """
    for n in ast.walk(node):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id in Q.QSS_FUNCS):
            return True
    return False


def count_raw_labels(src_dir):
    """仍在裸写（没走 theme_qss）的标准标签族数目。"""
    env = Q.build_env(src_dir, tq=tq)
    color2key = {v: k for k, v in env["THEME"].items()
                 if k in ("faint", "dim", "text")}
    table = {("12px", None, "faint"), ("12px", None, "dim"),
             ("13px", None, "text"), ("15px", "600", "text"),
             ("20px", "700", "text")}
    n = 0
    for fn in Q.SCAN_TARGETS:
        path = os.path.join(src_dir, fn)
        if not os.path.isfile(path):
            continue
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "setStyleSheet" and node.args):
                continue
            val = Q.eval_expr(node.args[0], env)
            if not isinstance(val, str):
                continue
            rules = list(Q.iter_rules(val))
            if len(rules) != 1:
                continue
            sel, props = rules[0]
            p = dict(props)
            if p.get("background") == "transparent":
                p.pop("background")
            if not set(p) <= {"color", "font-size", "font-weight"}:
                continue
            if "color" not in p or "font-size" not in p:
                continue
            combo = (p["font-size"], p.get("font-weight"), color2key.get(p["color"]))
            if combo in table and not _uses_theme_qss(node.args[0]):
                n += 1
    return n


left = count_raw_labels(ROOT)
check(f"C1 残留裸写 == 豁免数 {EXEMPT}", left == EXEMPT, f"实测残留 {left}")
calls_after = sum(1 for fn in Q.SCAN_TARGETS
                  if os.path.isfile(os.path.join(ROOT, fn))
                  for line in open(os.path.join(ROOT, fn), encoding="utf-8")
                  if "label_second()" in line or "label_body()" in line
                  or "label_title()" in line or "label_title_xl()" in line
                  or "label_micro()" in line)
check("C2 收口调用点不少于 80 处", calls_after >= 80, f"实测 {calls_after}")
# backlog 也要有锁：非标组合只准是那已知 4 处，不许悄悄长大
_backlog = 0
_env = Q.build_env(ROOT, tq=tq)
for _fn in Q.SCAN_TARGETS:
    _p_ = os.path.join(ROOT, _fn)
    if not os.path.isfile(_p_):
        continue
    _t = ast.parse(open(_p_, encoding="utf-8").read())
    for _n in ast.walk(_t):
        if not (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Attribute)
                and _n.func.attr == "setStyleSheet" and _n.args):
            continue
        _v = Q.eval_expr(_n.args[0], _env)
        if not isinstance(_v, str):
            continue
        _r = list(Q.iter_rules(_v))
        if len(_r) != 1:
            continue
        _props = _r[0][1]
        # 属性必须只是「字号+色值」组合（可外挂 background:transparent）；
        # 带 border/padding 的是「卡片式标签」，属控件族，不算这批 backlog；
        # 12px+600+text 是另一类（加粗小标签），同样不在内。
        if (_r[0][0] == ""
                and set(_props) <= {"font-size", "color", "background"}
                and _props.get("background", "transparent") == "transparent"
                and _props.get("font-size") == "12px"
                and _props.get("color") == THEME["text"]
                and _props.get("font-weight") is None
                and not _uses_theme_qss(_n.args[0])):
            _backlog += 1
# v4.202.0：12px+text 非标 4 处已收口 → 走 label_second("text")，残留应为 0。
# 锁的**性质没变**（不许回到裸写、不许悄悄长大）：以前是「恒为 4」，现在是「恒为 0」；
# 一旦有人再写回裸写，或新增一处非标，这里立刻 > 0。
check("C3 12px+text 非标已收口（残留 == 0）", _backlog == 0, f"实测残留 {_backlog}")

print("\n=== F 控件族收口（v4.201.0：透明滚动区 13 处）===")


def _env_for(src_dir, fn):
    e = Q.build_env(src_dir, tq=tq)
    e.update(Q.local_qss_funcs(src_dir, fn, e))
    return e


def _scan_scroll(src_dir):
    """返回 (裸写残留数, 走了 scroll_transparent 的处数)。

    判「是否裸写」看**源码形态**不看求值结果（与 C 同理）：收口后求值出来仍是
    `QScrollArea{border:none;background:transparent;}`，用结果判会把已收口的
    13 处全算成残留。
    """
    want = frozenset({"border": "none", "background": "transparent"}.items())
    raw = collected = 0
    for fn in Q.SCAN_TARGETS:
        p = os.path.join(src_dir, fn)
        if not os.path.isfile(p):
            continue
        tree = ast.parse(open(p, encoding="utf-8").read())
        env = _env_for(src_dir, fn)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "setStyleSheet" and node.args):
                continue
            val = Q.eval_expr(node.args[0], env)
            if not isinstance(val, str):
                continue
            for sel, props in Q.iter_rules(val):
                if sel != "QScrollArea" or frozenset(props.items()) != want:
                    continue
                if _uses_theme_qss(node.args[0]):
                    collected += 1
                else:
                    raw += 1
    return raw, collected


_raw_scroll, _n_scroll = _scan_scroll(ROOT)
check("F1 透明滚动区裸写残留 == 0", _raw_scroll == 0, f"实测残留 {_raw_scroll}")
# v4.301.0：导演台/设置两处独立滚动区收进共享骨架（14 - 2 + 1 = 13）。
# v4.330.0：ConfirmDialog 确认内容滚动区新增 1 处（13 + 1 = 14）。
# v4.345.0：workspace_columns 生成工作台配置列滚动区 +1（14 + 1 = 15）。
check("F2 scroll_transparent 调用点 == 15", _n_scroll == 15, f"实测 {_n_scroll}")
_sr = dict(Q.iter_rules(tq.scroll_transparent())).get("QScrollArea", {})
check("F3 scroll_transparent 输出属性集合正确",
      frozenset(_sr.items())
      == frozenset({"border": "none", "background": "transparent"}.items()),
      f"实际 {_sr}")
# 锁住本轮补的基建：本地 helper 必须能静态求值，否则快照会静默丢规则
_lf = Q.local_qss_funcs(ROOT, "digital_twin_panel.py", Q.build_env(ROOT, tq=tq))
check("F4 本地 helper `_chk_style` 可被静态求值（判据不再失明）",
      "_chk_style" in _lf and "QCheckBox" in _lf["_chk_style"]())

print("\n=== D label_* 必须联动字号 token（不是写死副本）===")


def props_of(q):
    return dict((sel, props) for sel, props in Q.iter_rules(q))


pm = props_of(tq.label_micro())
ps = props_of(tq.label_second())
pb = props_of(tq.label_body())
pt = props_of(tq.label_title())
px = props_of(tq.label_title_xl())
for name, d, want_key in (("label_micro", pm, "micro"), ("label_second", ps, "second"),
                          ("label_body", pb, "body"), ("label_title", pt, "title"),
                          ("label_title_xl", px, "title_xl")):
    body = d.get("", {})
    check(f"D[{name}] 字号取自 F['{want_key}']", body.get("font-size") == tq.F[want_key])
check("D[label_*] 色值取自 THEME token",
      ps.get("", {}).get("color") == THEME["dim"]
      and pb.get("", {}).get("color") == THEME["text"])
check("D[title/title_xl] 带 600/700 字重",
      pt.get("", {}).get("font-weight") == "600"
      and px.get("", {}).get("font-weight") == "700")
# 改 token 必须能带动输出（写死副本就带不动）
_old = tq.F["second"]
tq.F["second"] = "99px"
_follow = props_of(tq.label_second()).get("", {}).get("font-size") == "99px"
tq.F["second"] = _old
check("D2 改 F['second'] 能带动 label_second 输出（证明是真引用）", _follow)

print("\n=== E UI 源码合规 ===")
# 裸 hex 由 ui_hex_guard.py 专管，这里不重复管辖（L161：护栏范围重叠必出假红）
guarded = len([l for l in src_tq.splitlines() if "THEME[" in l])
check("E1 theme_qss 全部走 THEME token（无写死色值）", guarded > 30, f"仅 {guarded} 行引用 THEME")
tree_tq = ast.parse(src_tq)
_has_space_literal = any(
    isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
    and not isinstance(n.value, bool) and n.value in EXPECT_S.values()
    and any(isinstance(p, ast.Dict) for p in [getattr(n, "_parent", None)])
    for n in ast.walk(tree_tq))
check("E2 theme_qss 未把间距数字写进自己的字典", not _has_space_literal)

# run_all 靠输出里的 `PASS=<n>` / `FAIL=<n>` 判定结果（tests/run_all.py L15 的约定）；
# 缺了这两行会被判 [EMPT] 并计入失败套件 —— 探针内部全绿也会被算成失败。
print("\n=== G 加粗变体收口（v4.203.0：31 处 / 4 文件）===")

_BY_SIZE = ("12px", "13px", "15px", "20px")   # 有对应 label_* token 的字号
_bold_left = 0      # 有 token 却仍裸写 → 必须 0
_no_token = 0       # 无 token 的孤例（16px/28px）→ 锁住不许长大


def _count_weight(bag, w):
    return sum(1 for fn in bag for sel, pj in bag[fn]
               if json.loads(pj).get("font-weight") == w)


for _fn in Q.SCAN_TARGETS:
    _p = os.path.join(ROOT, _fn)
    if not os.path.isfile(_p):
        continue
    _e = _env_for(ROOT, _fn)
    for _n in ast.walk(ast.parse(open(_p, encoding="utf-8").read())):
        if not (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Attribute)
                and _n.func.attr == "setStyleSheet" and _n.args):
            continue
        _v = Q.eval_expr(_n.args[0], _e)
        if not isinstance(_v, str):
            continue
        _r = list(Q.iter_rules(_v))
        if len(_r) != 1 or _r[0][0] != "" or "font-weight" not in _r[0][1]:
            continue
        if _uses_theme_qss(_n.args[0]):
            continue                      # 已收口
        if _r[0][1].get("font-size") in _BY_SIZE:
            _bold_left += 1
        else:
            _no_token += 1

check("G1 有字号 token 的加粗变体已收口（残留 == 0）", _bold_left == 0,
      f"实测残留 {_bold_left}")
# v4.300.0：欢迎主标题按设计用 32px；旧 28px 标题和卡片裸 16px 标题消失。
# 孤例只剩侧栏 Logo 16px + 欢迎主标题 32px，继续锁死不许长大。
check("G2 无字号 token 的孤例恒为 2（侧栏 Logo 16px + 欢迎标题 32px）",
      _no_token == 2, f"实测 {_no_token}")

check("G3 label_second 默认不带 font-weight（102 处旧调用零影响）",
      "font-weight" not in tq.label_second())
check("G4 weight 取自 W 字典（不是写死数字）",
      "W[weight]" in open(os.path.join(ROOT, "theme_qss.py"), encoding="utf-8").read())

_bag_now = snap_of(ROOT)
# 写「快照里还有 500」是弱判据 —— 别处恰好有 500 就永远绿（扰动 ⑬ 实测确实没红）。
# 改成直接问 token：走 medium 出来的必须还是 500。
check("G5 500 字重保留（未归一到 600 —— 归一属视觉变更，须明确批准）",
      "font-weight:500;" in tq.label_second(weight="medium"),
      f"label_second(weight='medium') 输出 {tq.label_second(weight='medium')!r}")
check("G6 600/700 字重仍在（收口没有把字重抹平）",
      _count_weight(_bag_now, "600") >= 1 and _count_weight(_bag_now, "700") >= 1)

print(f"\n=== 汇总：{len(FAIL)} 条失败 ===")
for f in FAIL:
    print("   ✗", f)
# 总数改成实测计数：写死 24 时每加一条判据都要人肉改，忘了就会出现
# 「PASS 数比实际少」的假象（v4.201.0 加 F 段时就会踩到）。
print(f"PASS={TOTAL - len(FAIL)} FAIL={len(FAIL)}")
sys.exit(1 if FAIL else 0)
