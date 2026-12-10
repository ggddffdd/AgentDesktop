# -*- coding: utf-8 -*-
"""v4.334.0 判据·G：老用户 MCP 文件服务器根目录迁移（~/Documents → 产物目录）。

G1 _migrate_mcp_default_root：只迁一字未改的旧默认（含展开后的绝对路径、末尾斜杠）；
   加了别的目录 / 换了目录 / 已是产物目录 一律不动；其它字段保留；坏形态不崩。
G2 load_config：老配置迁移后返回值与磁盘都改了、API Key 等原样保留、标记置位；
   标记已置位时用户手动改回 ~/Documents 也尊重；自定义目录不动但标记置位；坏档不写盘。
G3 DEFAULT_CONFIG 与 config.example.json 的迁移标记默认 False（否则老配置被 setdefault 填成 True，
   迁移永远不跑）。
全部在临时目录里跑（替换 config.CONFIG_PATH / LEGACY_CONFIG_PATH），不碰真实配置。
"""
import json
import os
import shutil
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_p = _f = 0
PKG = "@modelcontextprotocol/server-filesystem"
KEY = "_mig_v4334_mcp_root"


def check(name, cond, detail=""):
    global _p, _f
    if cond:
        _p += 1
        print("  [OK] " + name)
    else:
        _f += 1
        print("  [FAIL] " + name + (("  <- " + str(detail)) if detail else ""))


def _srv(*args, **kw):
    d = {"name": "filesystem", "command": "npx", "args": list(args), "enabled": True}
    d.update(kw)
    return d


def _root(cfg, i=0):
    try:
        return cfg["mcp_servers"][i]["args"][-1]
    except Exception:
        return None


def part_helper():
    print("-- G1 迁移判断 --")
    import config as C
    M = C._migrate_mcp_default_root
    home_docs = os.path.join(os.path.expanduser("~"), "Documents")
    for label, arg in (("~/Documents", "~/Documents"), ("展开后的绝对路径", home_docs),
                       ("末尾带斜杠", "~/Documents/")):
        cfg = {"mcp_servers": [_srv("-y", PKG, arg)]}
        n = M(cfg)
        check("G1 旧默认（%s）迁到产物目录" % label, n == 1 and _root(cfg) == C.PRODUCTS_DIR, (n, _root(cfg)))
    for label, args in (("加了别的目录", ("-y", PKG, "~/Documents", "D:/x")),
                        ("换了目录", ("-y", PKG, "D:/work")),
                        ("已是产物目录", ("-y", PKG, C.PRODUCTS_DIR)),
                        ("换了参数", ("--foo", PKG, "~/Documents"))):
        cfg = {"mcp_servers": [_srv(*args)]}
        n = M(cfg)
        check("G1 %s 不动" % label, n == 0 and cfg["mcp_servers"][0]["args"] == list(args),
              cfg["mcp_servers"][0]["args"])
    cfg = {"mcp_servers": [_srv("-y", PKG, "~/Documents", enabled=False, env={"A": "1"}),
                           _srv("-y", PKG, "D:/work")]}
    n = M(cfg)
    s0 = cfg["mcp_servers"][0]
    check("G1 只迁匹配的那项", n == 1 and _root(cfg, 1) == "D:/work", (n, _root(cfg, 1)))
    check("G1 其它字段保留", s0.get("name") == "filesystem" and s0.get("enabled") is False
          and s0.get("env") == {"A": "1"} and s0.get("command") == "npx", s0)
    ok = True
    for bad in ({}, {"mcp_servers": "x"}, {"mcp_servers": [1, None, {"args": "x"}]}, None):
        try:
            ok = ok and M(bad) == 0
        except Exception:
            ok = False
    check("G1 坏形态不崩、不改", ok)


def _write(p, obj):
    with open(p, "w", encoding="utf-8") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, ensure_ascii=False)


def _read(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def part_load():
    print("-- G2 load_config --")
    import config as C
    d = tempfile.mkdtemp(prefix="mig334_")
    cp = os.path.join(d, "config.json")
    try:
        with mock.patch.object(C, "CONFIG_PATH", cp), \
                mock.patch.object(C, "LEGACY_CONFIG_PATH", os.path.join(d, "legacy.json")):
            _write(cp, {"api_key": "sk-KEEP-334", "_mig_v484_self_evolve": True,
                        "mcp_servers": [_srv("-y", PKG, "~/Documents")]})
            cfg = C.load_config()
            disk = _read(cp)
            check("G2 返回值已迁移", _root(cfg) == C.PRODUCTS_DIR, _root(cfg))
            check("G2 磁盘已迁移", _root(disk) == C.PRODUCTS_DIR, _root(disk))
            check("G2 API Key 原样保留", disk.get("api_key") == "sk-KEEP-334")
            check("G2 标记置位", disk.get(KEY) is True, disk.get(KEY))

            disk["mcp_servers"][0]["args"][-1] = "~/Documents"
            _write(cp, disk)
            cfg2 = C.load_config()
            check("G2 标记已置位：手动改回也尊重", _root(cfg2) == "~/Documents"
                  and _root(_read(cp)) == "~/Documents", _root(cfg2))

            _write(cp, {"api_key": "k", "_mig_v484_self_evolve": True,
                        "mcp_servers": [_srv("-y", PKG, "D:/work")]})
            cfg3 = C.load_config()
            disk3 = _read(cp)
            check("G2 自定义目录不动", _root(cfg3) == "D:/work" and _root(disk3) == "D:/work")
            check("G2 自定义目录也置标记", disk3.get(KEY) is True, disk3.get(KEY))

            for x in os.listdir(d):
                os.remove(os.path.join(d, x))
            _write(cp, "{ 坏档 ")
            C.load_config()
            check("G2 坏档不写盘", not os.path.exists(cp), os.listdir(d))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def part_default():
    print("-- G3 默认标记 --")
    import config as C
    check("G3 DEFAULT_CONFIG 标记默认 False", C.DEFAULT_CONFIG.get(KEY, "缺") is False,
          C.DEFAULT_CONFIG.get(KEY, "缺"))
    with open(os.path.join(ROOT, "config.example.json"), encoding="utf-8-sig") as f:
        ex = json.load(f)
    check("G3 config.example.json 标记默认 false", ex.get(KEY, "缺") is False, ex.get(KEY, "缺"))


def main():
    for part in (part_helper, part_load, part_default):
        try:
            part()
        except Exception as e:
            check(part.__name__ + " 运行", False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
