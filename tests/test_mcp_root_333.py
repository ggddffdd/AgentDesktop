# -*- coding: utf-8 -*-
"""v4.333.0 判据·M：MCP 文件服务器默认根目录收窄到产物目录。

M1 DEFAULT_CONFIG 的根目录是产物目录，不再是 ~/Documents；配置 / 会话文件不在根目录之下。
M2 config.example.json 合法、根目录同样收窄。
M3 默认根目录不存在时先建好再预检（否则文件工具被整个跳过）；别的目录不代建。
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



def _norm(p):
    return os.path.normcase(os.path.abspath(os.path.expanduser(p)))


def _within(child, parent):
    c, p = _norm(child), _norm(parent)
    return c == p or c.startswith(p.rstrip(os.sep) + os.sep)


def _fs_root(servers):
    for s in servers or []:
        args = [a for a in (s.get("args") or []) if isinstance(a, str)]
        if any("server-filesystem" in a for a in args):
            return args[-1]
    return None


def part_default():
    print("-- M1 默认配置 --")
    import config as C
    root = _fs_root(C.DEFAULT_CONFIG.get("mcp_servers"))
    check("M1 有默认文件服务器", bool(root), root)
    check("M1 不再是 ~/Documents", root and _norm(root) != _norm("~/Documents"), root)
    check("M1 是产物目录", root and _norm(root) == _norm(C.PRODUCTS_DIR), root)
    for fn in ("config.json", "sessions.json"):
        check("M1 %s 不在根目录下" % fn, root and not _within(os.path.join(C.USER_DATA_DIR, fn), root))


def part_example():
    print("-- M2 示例配置 --")
    with open(os.path.join(ROOT, "config.example.json"), encoding="utf-8-sig") as f:
        try:
            ex = json.load(f)
        except ValueError as e:
            check("M2 config.example.json 是合法 JSON", False, e)
            return
    check("M2 config.example.json 是合法 JSON", True)
    root = _fs_root(ex.get("mcp_servers"))
    check("M2 根目录收窄到产物目录", root and _norm(root) == _norm("~/Documents/小臭玩AI/产物"), root)
    check("M2 配置文件不在根目录下", root and not _within("~/Documents/小臭玩AI/config.json", root))


def part_ensure():
    print("-- M3 首次启动建目录 --")
    import config as C
    import mcp_client
    d = tempfile.mkdtemp(prefix="mcp333_")
    prod = os.path.join(d, "产物")
    other = os.path.join(d, "别的")
    try:
        with mock.patch.object(C, "PRODUCTS_DIR", prod):
            check("M3 别的目录不代建", C._ensure_default_mcp_root(["-y", other]) is False
                  and not os.path.exists(other) and not os.path.exists(prod))
            seen = []

            def _pf(command, args=None):
                seen.append(os.path.isdir(prod))
                return False, "测试：不真的启动"
            cfg = {"mcp_servers": [{"name": "filesystem", "enabled": True, "command": "npx",
                                    "args": ["-y", "@modelcontextprotocol/server-filesystem", prod]}]}
            with mock.patch.object(mcp_client, "preflight", _pf):
                C.init_mcp_clients(cfg, force=True)
            check("M3 预检前产物目录已建好", seen == [True], seen)
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(_finish((part_default, part_example, part_ensure)))
