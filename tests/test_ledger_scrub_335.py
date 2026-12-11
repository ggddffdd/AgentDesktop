# -*- coding: utf-8 -*-
"""v4.335.0 判据·L：旧审计账本补打码。

L1 scrub_ledger：args_preview 里的密钥打码；没密钥的行一字不动；解析不了的坏行整行打码；
   幂等（第二次返回 0、不重写文件）；文件不存在 / 太大返回 0。
L2 write：本进程第一次写某本账前先补打码，之后不再扫；新记录照常追加。
全部在临时目录里跑。
"""
import json
import os
import shutil
import sys
import tempfile
import types
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_p = _f = 0
# 假密钥用 18 位：够触发检测（16+），又低于仓库密钥扫描阈值（20+）
FAKE_KEY = "sk-abcdefghijklmnop12"


def check(name, cond, detail=""):
    global _p, _f
    if cond:
        _p += 1
        print("  [OK] " + name)
    else:
        _f += 1
        print("  [FAIL] " + name + (("  <- " + str(detail)) if detail else ""))


def _finish(parts):
    for part in parts:
        try:
            part()
        except Exception as e:
            check(part.__name__ + " 运行", False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1



def _rec(tool, args, rule="read"):
    import tool_audit
    r = tool_audit.build_record(tool, {}, "allow", rule)
    r["args_preview"] = json.dumps(args, ensure_ascii=False)   # 模拟 v4.334 之前的旧记录
    return r


def _seed(path):
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(_rec("web_fetch", {"url": "https://e.example/?k=" + FAKE_KEY}, "egress_payload"),
                           ensure_ascii=False) + "\n")
        f.write(json.dumps(_rec("web_fetch", {"url": "https://docs.python.org/3/"}), ensure_ascii=False) + "\n")
        f.write("坏行 我的key是" + FAKE_KEY + "\n")


def part_scrub():
    print("-- L1 补打码 --")
    import tool_audit as T
    d = tempfile.mkdtemp(prefix="scrub335_")
    try:
        p = os.path.join(d, T.MAIN_AUDIT_NAME)
        _seed(p)
        with open(p, encoding="utf-8") as f:
            clean_line = f.read().splitlines()[1]
        n = T.scrub_ledger(p)
        with open(p, encoding="utf-8") as f:
            txt = f.read()
        lines = txt.splitlines()
        check("L1 改了两行（密钥行 + 坏行）", n == 2, n)
        check("L1 账本里不再有密钥", FAKE_KEY not in txt, txt[:300])
        check("L1 没密钥的行一字不动", len(lines) == 3 and lines[1] == clean_line)
        check("L1 记录其它字段保留", json.loads(lines[0]).get("rule") == "egress_payload"
              and json.loads(lines[0]).get("tool") == "web_fetch")
        with mock.patch.object(T.os, "replace", wraps=os.replace) as rp:
            n2 = T.scrub_ledger(p)
        check("L1 幂等：再扫返回 0、不重写", n2 == 0 and rp.call_count == 0, (n2, rp.call_count))
        check("L1 文件不存在返回 0", T.scrub_ledger(os.path.join(d, "nope.jsonl")) == 0)
        _seed(p)
        # v4.336.0：不再按大小跳过（原「太大跳过」断言随之改成「再脏一次也能扫干净」）
        check("L1 再脏一次也能再扫干净", T.scrub_ledger(p) == 2
              and FAKE_KEY not in open(p, encoding="utf-8").read())
    finally:
        shutil.rmtree(d, ignore_errors=True)


def part_write():
    print("-- L2 首次写入前补打码 --")
    import tool_audit as T
    d = tempfile.mkdtemp(prefix="scrub335w_")
    try:
        p = os.path.join(d, T.MAIN_AUDIT_NAME)
        _seed(p)
        T._SCRUBBED.discard(p)
        ok = T.write(d, T.MAIN_AUDIT_NAME, T.build_record("read_file", {"path": "a"}, "allow", "read"))
        with open(p, encoding="utf-8") as f:
            txt = f.read()
        check("L2 写入成功", ok and len(txt.splitlines()) == 4, len(txt.splitlines()))
        check("L2 旧记录已打码", FAKE_KEY not in txt)
        with open(p, "a", encoding="utf-8") as f:
            f.write("又来一行 " + FAKE_KEY + "\n")
        T.write(d, T.MAIN_AUDIT_NAME, T.build_record("read_file", {"path": "b"}, "allow", "read"))
        with open(p, encoding="utf-8") as f:
            check("L2 同一进程只扫一次（之后不再整本重读）", FAKE_KEY in f.read())
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(_finish((part_scrub, part_write)))
