# -*- coding: utf-8 -*-
"""v4.322.0 扰动：P0 四项修复（自检收紧 / 伪造带上下文 / 续跑护栏 / 续跑多轮）。

逐条改坏源码，tests/test_p0_resume_guards_322.py 必须翻红。零哑弹。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
AG = os.path.join(ROOT, "agent.py")
AT = os.path.join(ROOT, "agent_text.py")
MX = os.path.join(ROOT, "agent_loop_mixin.py")
JUDGE = os.path.join(ROOT, "tests", "test_p0_resume_guards_322.py")

CASES = [
    ("K1 弱词不再要求指向自身/无对象", AT,
     "        check = (any(x in s for x in _SELF_TARGET)\n"
     "                 and not has_obj)\n",
     "        check = True  # 扰动：弱词不再要求指向自身/无对象\n"),
    ("K2 agent.py 不接自检判据", AG,
     "_force_sys_info, _persist_cap = agent_text.self_check_flags(last_text)",
     "_force_sys_info, _persist_cap = (False, False)  # 扰动：不接判据"),
    ("K3 写声明不看上下文", AT,
     "    if not wrote_ok and any(m in t for m in _FAKE_CLAIM_WROTE):\n",
     "    if any(m in t for m in _FAKE_CLAIM_WROTE):  # 扰动：写声明不看上下文\n"),
    ("K4 主循环伪造判据不传上下文", AG,
     "agent_text._looks_like_fake_tool_call(content, *self._fake_ctx()):",
     "agent_text._looks_like_fake_tool_call(content):  # 扰动：不传上下文"),
    ("K5 续跑前置护栏被短路", AG,
     "if self._resume_pre_guard(resp, _round_t0, MAX_DURATION):",
     "if False and self._resume_pre_guard(resp, _round_t0, MAX_DURATION):  # 扰动：短路"),
    ("K6 续跑工具后护栏被短路", AG,
     "if self._resume_post_tool_guard(mw, _round_t0, MAX_DURATION, agent_loop):",
     "if False and self._resume_post_tool_guard(mw, _round_t0, MAX_DURATION, agent_loop):  # 扰动：短路"),
    ("K7 续跑不查伪造", AG,
     "_fk = self._resume_fake_guard(content)  # v4.322.0 P0-3：伪造检测",
     "_fk = \"\"  # 扰动：续跑不查伪造"),
    ("K8 续跑复读阈值失效", MX,
     "            if self._repeat_steps >= 2:\n",
     "            if self._repeat_steps >= 99:  # 扰动：复读阈值失效\n"),
    ("K9 续跑连败早停失效", MX,
     "            if self._fail_steps >= self._RS_MAX_FAIL:\n",
     "            if False:  # 扰动：连败早停失效\n"),
    ("K10 续跑退回单轮（while→if）", AG,
     "            while self._resume_budget > 0:\n",
     "            if self._resume_budget > 0:  # 扰动：续跑退回单轮\n"),
    ("K11 续跑轮耗尽不再开下一轮", AG,
     "                    if self._resume_budget > 0:\n"
     "                        continue\n",
     "                    if self._resume_budget > 0:\n"
     "                        pass  # 扰动：配额不续\n"),
]


def run_judge():
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("PYTHONUTF8", "1")
    p = subprocess.run([PY, JUDGE], capture_output=True, text=True, cwd=ROOT, env=env)
    return p.returncode, p.stdout + p.stderr


def main():
    files = [AG, AT, MX]
    G.arm(files)
    snaps = {}
    for fp in files:
        with open(fp, "r", encoding="utf-8", newline="") as f:
            snaps[fp] = f.read()  # newline="" 保住 CRLF，否则还原时整份文件变 LF
    total = 0
    hits = 0
    try:
        rc0, out0 = run_judge()
        if rc0 != 0:
            print("基线判据不绿，先修判据/实现再跑扰动：\n" + out0[:1500])
            print("PERTURB PASS=0 FAIL=%d" % len(CASES))
            sys.exit(1)
        for name, fp, old, new in CASES:
            total += 1
            src = snaps[fp]
            if "\r\n" in src:
                old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
            if old not in src:
                print("SKIP %s: old 串未命中（可能已改）" % name)
                continue
            cnt = src.count(old)
            assert cnt == 1, "old 串在 %s 出现 %d 次，非唯一" % (os.path.basename(fp), cnt)
            mutated = src.replace(old, new, 1)
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(mutated)
            rc, out = run_judge()
            failed = (rc != 0) and ("FAIL" in out)
            if failed:
                hits += 1
                print("HIT  %s" % name)
            else:
                print("MISS %s（哑弹！判据未翻红）" % name)
                print("---- judge output ----\n" + out[:1500])
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src)
    finally:
        for fp, src in snaps.items():
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src)
    print("PERTURB PASS=%d FAIL=%d" % (hits, total - hits))
    sys.exit(0 if hits == total else 1)


if __name__ == "__main__":
    main()
