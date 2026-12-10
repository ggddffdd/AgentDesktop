# -*- coding: utf-8 -*-
"""v4.332.0 判据：文件芯片「恢复上一版」（一键撤销，用 v4.330 的写前备份）。

R1 tools：备份名带原路径标记，同名不同目录的文件各认各的；restore_backup 恢复原内容、
   恢复前备份当前内容（再点一次可撤回）；当前内容备份失败就不恢复；受保护文件 / 工作区外 /
   备份目录 / 没有备份 一律拒绝；write_file 不能写进备份目录；清理旧备份不动别的文件。
R2 tools.restore_preview：有备份给差异与撤回说明；没有备份返回空串。
R3 ui_focus：回执里的备份路径不当产物；chip_html 只在 restorable 为真时加「恢复上一版」。
R4 ui_focus_host：任务进行中不恢复；确认框取消不恢复；允许才恢复并提示；实时芯片带恢复入口。
R5 静态：ui.py 处理 restore: 链接；历史渲染传 restorable；ui.py < 10000 行。
全部在临时目录里跑（替换 tools.WORKSPACE_DIR），不碰真实工作区。
"""
import os
import shutil
import sys
import tempfile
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


def _r(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _read(fn):
    with open(os.path.join(ROOT, fn), encoding="utf-8-sig") as f:
        return f.read()


def part_tools(T, ws):
    print("-- R1 备份查找与恢复 --")
    T.tool_write_file(ws, "a.md", "第一版")
    check("R1 新建没有备份", T.latest_backup("a.md") == "")
    T.tool_write_file(ws, "a.md", "第二版")
    T.tool_write_file(ws, os.path.join("sub", "a.md"), "子目录1")
    T.tool_write_file(ws, os.path.join("sub", "a.md"), "子目录2")
    b1, b2 = T.latest_backup("a.md"), T.latest_backup(os.path.join("sub", "a.md"))
    check("R1 同名不同目录各认各的", b1 and b2 and b1 != b2
          and _r(b1) == "第一版" and _r(b2) == "子目录1", (b1, b2))
    check("R1 绝对路径也能找到", T.latest_backup(os.path.join(ws, "a.md")) == b1)
    ok, msg = T.restore_backup("a.md")
    check("R1 恢复成原内容", ok and _r(os.path.join(ws, "a.md")) == "第一版", msg)
    check("R1 回执说明可撤回", "撤回" in msg, msg)
    ok2, _m = T.restore_backup("a.md")
    check("R1 再点一次撤回恢复", ok2 and _r(os.path.join(ws, "a.md")) == "第二版", _m)
    check("R1 另一个同名文件没被动", _r(os.path.join(ws, "sub", "a.md")) == "子目录2")
    with mock.patch.object(T, "_backup_before_overwrite", return_value=("", "原文件备份失败：模拟")):
        ok3, m3 = T.restore_backup("a.md")
    check("R1 当前内容备份失败就不恢复", not ok3 and _r(os.path.join(ws, "a.md")) == "第二版"
          and not [x for x in os.listdir(ws) if ".restore." in x], m3)
    # 下面三条都先给目标造一份真实备份，确认拦下来的是边界判断，不是「没有备份」
    cfg = os.path.join(ws, "config.json")
    with open(cfg, "w", encoding="utf-8") as f:
        f.write('{"api_key": "old"}')
    T._backup_before_overwrite(cfg)
    with open(cfg, "w", encoding="utf-8") as f:
        f.write('{"api_key": "new"}')
    okc, mc = T.restore_backup("config.json")
    check("R1 受保护文件拒绝", okc is False and "new" in _r(cfg), mc)
    out = os.path.join(tempfile.gettempdir(), "rs332_out_%d.md" % os.getpid())
    try:
        with open(out, "w", encoding="utf-8") as f:
            f.write("外面1")
        T._backup_before_overwrite(out)
        with open(out, "w", encoding="utf-8") as f:
            f.write("外面2")
        oko, mo = T.restore_backup(out)
        check("R1 工作区外拒绝", oko is False and _r(out) == "外面2", mo)
    finally:
        if os.path.exists(out):
            os.remove(out)
    T._backup_before_overwrite(b1)
    okb, mb = T.restore_backup(b1)
    check("R1 备份目录里的文件拒绝", okb is False and _r(b1) == "第一版", mb)
    check("R1 没有备份拒绝", T.restore_backup("nope.md")[0] is False)
    r = T.tool_write_file(ws, os.path.join(T.WRITE_BACKUP_DIRNAME, "evil.md"), "x")
    check("R1 write_file 不能写进备份目录", r.startswith("拒绝"), r)
    bdir = os.path.join(ws, T.WRITE_BACKUP_DIRNAME)
    with open(os.path.join(bdir, "readme.txt"), "w", encoding="utf-8") as f:
        f.write("keep")
    # V9 哑弹修补：清理用 olds[:-KEEP] 排序删最旧，readme.txt 首字母 r(114) 排在数字后，
    # 扰动去掉 isdigit 过滤后仍落保留区删不到。补一个首字母 ASCII < 数字的杂项文件，
    # 一旦过滤被摘掉，它会排到删除区被误删——这样 V9 才真正翻红。
    with open(os.path.join(bdir, "!aaa.txt"), "w", encoding="utf-8") as f:
        f.write("keep")
    for i in range(T.WRITE_BACKUP_KEEP + 5):
        T.tool_write_file(ws, "a.md", "v%d" % i)
    n = len([x for x in os.listdir(bdir) if x[:1].isdigit()])
    check("R1 仍只保留 %d 份" % T.WRITE_BACKUP_KEEP, n <= T.WRITE_BACKUP_KEEP, n)
    check("R1 清理不动非备份文件", os.path.exists(os.path.join(bdir, "readme.txt")))
    check("R1 清理不动排序靠前的非备份文件", os.path.exists(os.path.join(bdir, "!aaa.txt")))

    print("-- R2 恢复预览 --")
    pv = T.restore_preview("a.md")
    check("R2 有差异与撤回说明", "改动" in pv and "撤回" in pv, pv[:200])
    check("R2 没有备份返回空串", T.restore_preview("nope.md") == "")


def part_focus():
    print("-- R3 芯片 --")
    import ui_focus as F
    r = ("已写入 120 字符到 C:\\Users\\xc\\Documents\\小臭玩AI\\notes\\a.md（覆盖了已有文件，"
         "原文件已备份到 C:\\Users\\xc\\Documents\\小臭玩AI\\.write_backups\\"
         "20261210_210525_013369_ab12cd34ef_a.md，需要时可以让我恢复）")
    paths = F.extract_artifact_paths("write_file", {"path": "notes/a.md"}, r)
    check("R3 备份路径不当产物", paths and not any(".write_backups" in p for p in paths), paths)
    check("R3 默认没有恢复入口", "app://restore/" not in F.chip_html(["a.md"]))
    check("R3 能恢复才有入口", "app://restore/a.md" in F.chip_html(["a.md"], restorable=lambda p: True))
    check("R3 不能恢复没有入口", "app://restore/" not in F.chip_html(["a.md"], restorable=lambda p: False))
    check("R3 判断出错不崩、没有入口",
          "app://restore/" not in F.chip_html(["a.md"], restorable=lambda p: 1 / 0))


class _Dlg(object):
    answer = False

    def __init__(self, parent=None):
        self.items = None

    def set_batch(self, title, items):
        self.items = items

    def exec(self):
        return 0

    def result(self):
        return _Dlg.answer


def part_host(T, ws):
    print("-- R4 点「恢复上一版」--")
    import ui_focus_host as H
    T.tool_write_file(ws, "h.md", "原样")
    T.tool_write_file(ws, "h.md", "改坏了")
    target = os.path.join(ws, "h.md")

    class _Lbl(object):
        def setText(self, t):
            self.text = t

    class _View(object):
        def __init__(self):
            self.html = []

        def append(self, h):
            self.html.append(h)

    class _Host(H.FocusChromeMixin):
        def __init__(self):
            self._busy = False
            self.status_label = _Lbl()
            self.chat_view = _View()

        def _artifact_roots(self):
            return [ws]

    h = _Host()
    check("R4 有备份判为可恢复", h._artifact_restorable(target) is True)
    check("R4 没备份判为不可恢复", h._artifact_restorable(os.path.join(ws, "nope.md")) is False)
    h._append_live_artifact_chip(target)
    check("R4 实时芯片带恢复入口", h.chat_view.html and "app://restore/" in h.chat_view.html[-1],
          h.chat_view.html[-1:])
    with mock.patch("ui_widgets.ConfirmDialog", _Dlg), mock.patch.object(H, "toast") as t:
        h._busy = True
        _Dlg.answer = True
        h._restore_artifact(target)
        check("R4 任务进行中不恢复", _r(target) == "改坏了" and t.called)
        h._busy = False
        _Dlg.answer = False
        h._restore_artifact(target)
        check("R4 取消不恢复", _r(target) == "改坏了")
        _Dlg.answer = True
        t.reset_mock()
        ok = h._restore_artifact(target)
        check("R4 允许才恢复", ok and _r(target) == "原样")
        msg = t.call_args[0][0] if t.call_args else ""
        check("R4 恢复后有提示", "恢复" in msg, msg)


def part_static():
    print("-- R5 静态 --")
    ui = _read("ui.py")
    i = ui.find('if s.startswith("restore:"):')
    seg = ui[i:i + 200] if i >= 0 else ""
    check("R5 ui.py 处理 restore: 链接", "_restore_artifact(" in seg, seg[:80])
    tc = _read("ui_task_container_mixin.py")
    j = tc.find("chips = ui_focus.chip_html(")
    check("R5 历史渲染传 restorable", j >= 0 and "restorable=" in tc[j:j + 260])
    check("R5 ui.py < 10000 行", len(ui.splitlines()) < 10000, len(ui.splitlines()))


def main():
    import tools as T
    ws = tempfile.mkdtemp(prefix="rs332_")
    old = T.WORKSPACE_DIR
    T.WORKSPACE_DIR = ws
    try:
        for part in (lambda: part_tools(T, ws), part_focus, lambda: part_host(T, ws)):
            try:
                part()
            except Exception as e:
                check("运行", False, repr(e))
    finally:
        T.WORKSPACE_DIR = old
        shutil.rmtree(ws, ignore_errors=True)
    try:
        part_static()
    except Exception as e:
        check("part_static 运行", False, repr(e))
    print("\n汇总：PASS=%d FAIL=%d" % (_p, _f))
    return 0 if _f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
