# -*- coding: utf-8 -*-
"""v4.334.0 扰动·G：老用户 MCP 根目录迁移。

逐条改坏源码，tests/test_mcp_migrate_334.py 必须翻红。零哑弹。
读写一律 newline=""，用例的 \\n 按文件实际换行转换（不制造整文件换行假 diff）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import _perturb_guard as G  # noqa: E402

PY = sys.executable
CF = os.path.join(ROOT, "config.py")
EX = os.path.join(ROOT, "config.example.json")
JUDGE = os.path.join(ROOT, "tests", "test_mcp_migrate_334.py")

CASES = [
    ('V1 不迁移', CF,
     '        _n = _migrate_mcp_default_root(cfg)\n',
     '        _n = 0  # 扰动\n'),
    ('V2 不置标记', CF,
     '        _n = _migrate_mcp_default_root(cfg)\n        cfg["_mig_v4334_mcp_root"] = True\n',
     '        _n = _migrate_mcp_default_root(cfg)\n'),
    ('V3 无视标记', CF,
     '    if not cfg.get("_mig_v4334_mcp_root", False):\n',
     '    if True:  # 扰动\n'),
    ('V4 迁移不落盘', CF,
     '        try:\n            save_config(cfg)\n        except Exception as e:\n            log.warning("load_config MCP 根目录迁移落盘失败: %s", e)\n',
     '        pass  # 扰动\n'),
    ('V5 不限参数个数', CF,
     '            if (isinstance(args, list) and len(args) == 3 and args[0] == "-y"\n',
     '            if (isinstance(args, list) and args[0] == "-y"  # 扰动\n'),
    ('V6 不比对目录', CF,
     '                    and args[1] == _MCP_FS_PKG and _is_old_default_docs(args[2])):\n',
     '                    and args[1] == _MCP_FS_PKG):  # 扰动\n'),
    ('V7 不认展开后的路径', CF,
     '        return _norm(arg.strip()) == _norm(os.path.join("~", "Documents"))\n',
     '        return arg.strip() == "~/Documents"  # 扰动\n'),
    ('V8 默认标记 True', CF,
     '    "_mig_v4334_mcp_root": False,',
     '    "_mig_v4334_mcp_root": True,'),
    ('V9 示例缺标记', EX,
     '  "_mig_v4334_mcp_root": false,\n',
     ''),
    ('V10 迁移丢其它字段', CF,
     '                srv["args"] = ["-y", _MCP_FS_PKG, PRODUCTS_DIR]\n',
     '                srv.clear()  # 扰动\n                srv["args"] = ["-y", _MCP_FS_PKG, PRODUCTS_DIR]\n'),
]


def run_judge():
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("PYTHONUTF8", "1")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    p = subprocess.run([PY, JUDGE], capture_output=True, text=True, cwd=ROOT, env=env,
                       encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    files = [CF, EX]
    G.arm(files)
    snaps = {}
    for fp in files:
        with open(fp, "r", encoding="utf-8", newline="") as f:
            snaps[fp] = f.read()
    total = hits = 0
    try:
        rc0, out0 = run_judge()
        if rc0 != 0:
            print("基线判据不绿，先修判据/实现再跑扰动：\n" + out0[:1500])
            print("PERTURB PASS=0 FAIL=%d" % len(CASES))
            sys.exit(1)
        for name, fp, old, new in CASES:
            total += 1
            src = snaps[fp]
            crlf = "\r\n" in src
            o = old.replace("\n", "\r\n") if crlf else old
            n = new.replace("\n", "\r\n") if crlf else new
            if o not in src:
                print("SKIP %s: old 串未命中（可能已改）" % name)
                continue
            assert src.count(o) == 1, "old 串在 %s 非唯一" % os.path.basename(fp)
            with open(fp, "w", encoding="utf-8", newline="") as f:
                f.write(src.replace(o, n, 1))
            rc, out = run_judge()
            if rc != 0 and "FAIL" in out:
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
