# -*- coding: utf-8 -*-
"""MCP stdio 客户端模块 — 管理 MCP 服务器进程并提供工具调用"""

import subprocess
import os
import shutil
# v4.125 M-14：MCP server 子进程不闪黑窗
# ⚠️ v4.126.0 热修：import os 必须在 os.name 使用之前（此前 import os 在下方第 10 行，
#    打包后一进 init_mcp_clients 就 NameError: name 'os' is not defined）
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
import json
import threading
import logging

# v4.306.0 F-06/F-07：纯判据接线（stderr 策略 / 写串行化 / pending 结果取回 /
# 单服务器预算拆分）。新模块须同步进 frozen_smoke 的 want 列表。
import mcp_guard_306 as _guard

log = logging.getLogger("dsdesktop")

# stderr drain 环形缓冲上限：保留尾部 64KB 供排障，超出截断（防无限占内存）。
STDERR_TAIL_LIMIT = 64 * 1024


# ============================================================
# v4.329.0：MCP 结局契约（tools/call 的成败按协议结构判定，不看文案）
# ============================================================
# 原 call_tool 只返回一段文字，成败交给 tool_contract._infer_ok 猜：
#   · result.isError == true（工具自己报错，如 ENOENT / Access denied）文案里没有
#     「失败 / 错误」→ 判成功；
#   · content 为空（create_directory / write_file 这类写工具正常就不回内容）返回
#     「MCP 工具 [x] 返回空结果」→ 命中失败前缀「MCP 工具」→ 判失败，模型以为没写成、
#     再写一次；
#   · 正常读到的正文里含「失败」→ 判失败。
# call_tool 保持原样（tests/test_mcp_guard_306 C3 直接调它），新增 call_tool_result。
def mcp_result_outcome(tool_name, result):
    """tools/call 的 JSON-RPC 响应 → (给模型的文本, ok, error_code)。纯函数。"""
    name = str(tool_name or "?")
    if result is None:
        return ("MCP 工具 [%s] 没有响应（超时或连接已断）；请求可能已在服务器端执行，"
                "重试前先核实结果" % name, False, "MCP_NO_RESPONSE")
    if not isinstance(result, dict):
        return ("MCP 工具 [%s] 返回的响应格式不对" % name, False, "MCP_BAD_RESPONSE")
    if "error" in result:
        return ("MCP 工具 [%s] 调用失败：%s" % (name, result.get("error")), False, "MCP_RPC_ERROR")
    body = result.get("result")
    body = body if isinstance(body, dict) else {}
    content = body.get("content")
    content = content if isinstance(content, list) else []
    texts, others = [], {}
    for item in content:
        if not isinstance(item, dict):
            continue
        typ = str(item.get("type") or "?")
        if typ == "text":
            texts.append(str(item.get("text") or ""))
            continue
        if typ == "resource":
            res = item.get("resource")
            if isinstance(res, dict) and res.get("text") is not None:
                texts.append(str(res.get("text")))
                continue
        others[typ] = others.get(typ, 0) + 1
    if not any(t.strip() for t in texts) and body.get("structuredContent") is not None:
        try:
            texts.append(json.dumps(body.get("structuredContent"), ensure_ascii=False))
        except Exception:
            texts.append(str(body.get("structuredContent")))
    text = "\n".join(texts).strip()
    note = ""
    if others:
        note = "（另有非文本内容：%s，本程序不展示）" % "、".join(
            "%s ×%d" % (k, v) for k, v in sorted(others.items()))
    if body.get("isError") is True:
        return ("MCP 工具 [%s] 报告执行出错：%s%s" % (name, text or "（没有给出原因）",
                                               ("\n" + note) if note else ""),
                False, "MCP_TOOL_ERROR")
    if not text:
        if others:
            return ("MCP 工具 [%s] 已执行完成，只返回了非文本内容（%s），本程序不展示" % (
                name, "、".join("%s ×%d" % (k, v) for k, v in sorted(others.items()))), True, None)
        return ("MCP 工具 [%s] 已执行完成，没有返回内容" % name, True, None)
    return (text + (("\n\n" + note) if note else ""), True, None)


def _looks_like_path(text):
    """参数像不像一个本机路径（排除 -y 和包名）。"""
    if not text or text.startswith("-"):
        return False
    if text.startswith("~") or text.startswith("/") or text.startswith("\\"):
        return True
    if len(text) >= 3 and text[1] == ":" and text[2] in "/\\":
        return True
    return False


def preflight(command, args=None):
    """启动前检查。返回 (可以启动, 给用户看的一句说明)。

    命令不在 PATH 上、或文件夹参数已经不存在时，不要再拉起进程。
    说明里不出现内部模块名。
    """
    command = (command or "").strip()
    if not command:
        return False, "有一项外部工具没写启动命令，已跳过。不影响聊天。"
    base = os.path.basename(command)
    if _looks_like_path(command) or os.path.isabs(command):
        if not os.path.isfile(os.path.expanduser(command)):
            return False, "有一项外部工具的程序找不到，已跳过。不影响聊天。"
    elif shutil.which(command) is None and shutil.which(base) is None:
        if base.lower() in ("npx", "npm", "node"):
            return False, "文件工具需要 Node.js，这台电脑没找到，已跳过。装好后重启即可。"
        return False, "外部工具「%s」找不到，已跳过。不影响聊天。" % base
    for arg in args or []:
        if not isinstance(arg, str) or not _looks_like_path(arg):
            continue
        if not os.path.exists(os.path.expanduser(arg)):
            return False, "文件工具指向的文件夹已经不在了，已跳过。可在设置里改成现在的目录。"
    return True, ""


class McpClient:
    """MCP stdio 客户端，管理一个 MCP 服务器进程"""

    def __init__(self, name, command, args=None, env=None, cwd=None):
        self.name = name
        self.command = command
        self.args = args or []
        self.env = env or {}
        self.cwd = cwd
        self.process = None
        self.tools = []               # 从服务器获取的工具列表（OpenAI function calling 格式）
        self.tool_annotations = {}    # v4.329.0：{工具名: MCP ToolAnnotations}（readOnlyHint 等）
        self._request_id = 0
        self._pending = {}
        self._lock = threading.Lock()
        self._reader_thread = None
        self._running = False
        # F-06b：stdin 写入专用锁——write+flush 必须在同一把锁内串行化，
        # 否则 5 路并发 tools/call 会把 JSON-RPC 行交错写乱。
        self._write_lock = threading.Lock()
        # F-06a：stderr drain 线程 + 尾部日志环形缓冲。
        self._stderr_thread = None
        self._stderr_tail = b""
        # F-07：单服务器总预算（initialize + tools/list 合计），默认 5s。
        self._budget_sec = _guard.DEFAULT_SERVER_BUDGET_SEC
        self._init_timeout, self._tools_timeout = _guard.split_budget(self._budget_sec)

    def start(self, timeout=None):
        """启动 MCP 服务器进程，发送 initialize 请求，获取 tools/list。
        返回 True/False 表示是否成功启动。

        v4.306.0 F-07：timeout 为单服务器总预算（秒），由调用方注入；非法/缺省
        值由 guard 收口到默认 5s，再用 split_budget 拆成 initialize / tools/list
        两段超时，杜绝旧的 30s+30s=60s 线性叠加。
        """
        self._budget_sec = (timeout if _guard.server_budget_ok(timeout)
                            else _guard.DEFAULT_SERVER_BUDGET_SEC)
        self._init_timeout, self._tools_timeout = _guard.split_budget(self._budget_sec)
        try:
            cmd = [self.command] + self.args
            merged_env = os.environ.copy()
            merged_env.update(self.env)
            self.process = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=merged_env,
                cwd=self.cwd,
                text=False,
                creationflags=_NO_WINDOW,
            )
        except Exception as e:
            # 缺命令时由 preflight 提前跳过；这里只留一条，不再把系统错误原文抛给界面。
            log.info("外部工具 [%s] 没能启动，已跳过: %s", self.name, e)
            return False

        self._running = True
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()
        # F-06a：stderr 必须 drain——Node/npx 类服务器日志多，管道写满（4~64KB）
        # 会卡死子进程，进而无法处理 stdin 请求（MCP 偶发全部超时）。
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()

        # 发送 initialize 请求
        init_result = self._send_request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "deepseek-desktop", "version": "1.0.0"},
        }, timeout=self._init_timeout)
        if init_result is None or "error" in init_result:
            log.error("MCP [%s] initialize 失败: %s", self.name, init_result)
            self.stop()
            return False

        # 发送 initialized 通知
        self._send_notification("notifications/initialized", {})

        # 获取 tools/list
        tools_result = self._send_request("tools/list", {}, timeout=self._tools_timeout)
        if tools_result is None:
            log.error("MCP [%s] tools/list 失败", self.name)
            self.stop()
            return False

        raw_tools = tools_result.get("result", {}).get("tools", [])
        self.tools = self._convert_mcp_tools(raw_tools)
        log.info("MCP [%s] 已连接，发现 %d 个工具", self.name, len(self.tools))
        return True

    # ---- 内部方法 --------------------------------------------------

    def _convert_mcp_tools(self, mcp_tools):
        """将 MCP 工具定义转换为 OpenAI function calling 格式"""
        converted = []
        for t in mcp_tools:
            input_schema = t.get("inputSchema", {})
            parameters = {
                "type": input_schema.get("type", "object"),
                "properties": input_schema.get("properties", {}),
            }
            required = input_schema.get("required")
            if required:
                parameters["required"] = required
            # v4.329.0：保留 annotations（风险分级用；不发给模型）
            ann = t.get("annotations")
            self.tool_annotations[t.get("name", "")] = ann if isinstance(ann, dict) else {}
            converted.append({
                "type": "function",
                "function": {
                    "name": t.get("name", ""),
                    "description": t.get("description", ""),
                    "parameters": parameters,
                },
            })
        return converted

    def tool_read_only(self, tool_name):
        """v4.329.0：服务器把这个工具声明为只读、且不触达外部世界吗？

        只有 readOnlyHint 为 True、openWorldHint 不为 True 才算。没写标注 → False
        （按最保守处理）。标注是服务器自报的提示，所以它只用来决定「要不要确认」，
        敏感路径拦截与不可信边界照样生效。
        """
        ann = self.tool_annotations.get(tool_name) or {}
        return ann.get("readOnlyHint") is True and ann.get("openWorldHint") is not True

    def call_tool_result(self, tool_name, arguments):
        """v4.329.0：调用 MCP 工具，返回 (文本, ok, error_code)，成败按协议结构判定。"""
        result = self._send_request("tools/call", {
            "name": tool_name,
            "arguments": arguments,
        })
        return mcp_result_outcome(tool_name, result)

    def call_tool(self, tool_name, arguments):
        """调用 MCP 工具，返回结果字符串"""
        result = self._send_request("tools/call", {
            "name": tool_name,
            "arguments": arguments,
        })
        if result is None:
            return f"MCP 工具 [{tool_name}] 调用失败：无响应"
        if "error" in result:
            return f"MCP 工具 [{tool_name}] 调用失败：{result['error']}"
        content = result.get("result", {}).get("content", [])
        if not content:
            return f"MCP 工具 [{tool_name}] 返回空结果"
        texts = []
        for item in content:
            if item.get("type") == "text":
                texts.append(item.get("text", ""))
        return "\n".join(texts) if texts else f"MCP 工具 [{tool_name}] 返回非文本内容"

    def stop(self):
        """关闭 MCP 服务器进程"""
        self._running = False
        if self.process:
            try:
                self.process.stdin.close()
            except Exception:
                pass
            try:
                self.process.terminate()
                self.process.wait(timeout=5)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            # F-06a：收尾时 drain 线程读到 EOF 自行退出，这里给一次短 join 防泄漏。
            if self._stderr_thread is not None:
                try:
                    self._stderr_thread.join(timeout=1)
                except Exception:
                    pass
            self.process = None
        log.info("MCP [%s] 已关闭", self.name)

    def _drain_stderr(self):
        """F-06a：后台读空 stderr 管道，防止写满卡死子进程。

        只保留尾部 STDERR_TAIL_LIMIT 字节供排障（环形截断），不无限占内存。
        按行读并即时截断，npx 高频日志下也不会积压。
        """
        proc = self.process
        try:
            while self._running and proc is not None and proc.stderr:
                line = proc.stderr.readline()
                if not line:
                    break
                merged = self._stderr_tail + line
                if _guard.stderr_tail_kept(len(merged), STDERR_TAIL_LIMIT):
                    merged = merged[-STDERR_TAIL_LIMIT:]
                self._stderr_tail = merged
        except Exception as e:
            log.debug("MCP [%s] stderr drain 退出: %s", self.name, e)

    def _reader_loop(self):
        """后台线程读取 stdout 响应（JSON-RPC 换行分隔）"""
        try:
            while self._running and self.process and self.process.stdout:
                line = self.process.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode("utf-8"))
                except Exception:
                    continue
                rid = msg.get("id")
                if rid is not None:
                    with self._lock:
                        entry = self._pending.pop(rid, None)
                    if entry:
                        entry["result"] = msg
                        entry["event"].set()
        except Exception as e:
            log.debug("MCP [%s] reader 退出: %s", self.name, e)

    def _send_request(self, method, params=None, timeout=None):
        """发送 JSON-RPC 请求，同步等待响应。

        v4.306.0：
          · F-06b——write+flush 全部在 _write_lock 内串行化，5 路并发不会写乱行；
          · F-06c——从 pending entry 取 result（旧代码 `event["result"]` 对
            threading.Event 下标访问，server 正常回包即抛 TypeError，MCP 根本没法用）；
          · F-07——超时由调用方注入（拆分后的短超时），缺省回退 30s 兼容直调。
        """
        if not self.process or self.process.poll() is not None:
            return None
        with self._lock:
            self._request_id += 1
            rid = self._request_id
        req = {
            "jsonrpc": "2.0",
            "id": rid,
            "method": method,
            "params": params or {},
        }
        event = threading.Event()
        entry = {"event": event, "result": None}
        with self._lock:
            self._pending[rid] = entry
        try:
            line = json.dumps(req, ensure_ascii=False) + "\n"
            # F-06b：整条 JSON 的 write + flush 必须同锁，否则并发交错成半行。
            with self._write_lock:
                self.process.stdin.write(line.encode("utf-8"))
                self.process.stdin.flush()
        except Exception as e:
            log.error("MCP [%s] 发送请求失败: %s", self.name, e)
            with self._lock:
                self._pending.pop(rid, None)
            return None
        wait_sec = timeout if isinstance(timeout, (int, float)) and timeout > 0 else 30
        if not event.wait(wait_sec):
            with self._lock:
                self._pending.pop(rid, None)
            return None
        # F-06c：reader 把响应写在 entry["result"]，event 只是唤醒信号。
        return _guard.pending_result(entry)

    def _send_notification(self, method, params=None):
        """发送 JSON-RPC 通知（无需响应）"""
        if not self.process or self.process.poll() is not None:
            return
        req = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
        }
        try:
            line = json.dumps(req, ensure_ascii=False) + "\n"
            # F-06b：与 _send_request 共用同一把写锁，串行化整条 JSON。
            with self._write_lock:
                self.process.stdin.write(line.encode("utf-8"))
                self.process.stdin.flush()
        except Exception as e:
            log.error("MCP [%s] 发送通知失败: %s", self.name, e)
