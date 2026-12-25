"""Safe, read-oriented client for the Obscura MCP stdio server."""
from __future__ import annotations
import json
import os
import select
import subprocess
import threading
import time
from typing import Any, Callable, Mapping, Sequence

class ObscuraError(RuntimeError):
    """Obscura MCP communication failure."""

class ObscuraBrowser:
    """Local stdio MCP client with a read-oriented default tool allowlist."""
    DEFAULT_TOOLS = frozenset({
        "browser_navigate", "browser_snapshot", "browser_markdown",
        "browser_links", "browser_extract", "browser_search", "browser_count",
        "browser_get_attribute", "browser_network_requests", "browser_console_messages",
    })

    def __init__(self, executable: str = "obscura", *,
                 args: Sequence[str] = ("mcp", "--slim"), timeout: float = 20.0,
                 allowed_tools: Sequence[str] | None = None,
                 env: Mapping[str, str] | None = None,
                 process_factory: Callable[..., Any] = subprocess.Popen) -> None:
        if not isinstance(executable, str) or not executable:
            raise ValueError("executable must be a non-empty path or command")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.executable, self.args, self.timeout = executable, tuple(args), timeout
        self.allowed_tools = frozenset(allowed_tools or self.DEFAULT_TOOLS)
        self._process_factory, self._env = process_factory, dict(env or {})
        self._process, self._next_id = None, 1
        self._lock = threading.RLock()

    def start(self) -> "ObscuraBrowser":
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                return self
            child_env = os.environ.copy()
            child_env.update(self._env)
            self._process = self._process_factory(
                [self.executable, *self.args], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding="utf-8", bufsize=1, env=child_env)
            result = self._request("initialize", {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "omni-brain-obscura", "version": "1.0.0"}})
            if not isinstance(result.get("serverInfo"), dict):
                self.close()
                raise ObscuraError("Invalid Obscura MCP initialization response")
            self._notify("notifications/initialized", {})
            return self

    def _ensure_started(self) -> Any:
        if self._process is None or self._process.poll() is not None:
            raise ObscuraError("Obscura MCP process is not running; call start() first")
        return self._process

    def _read_response(self, request_id: int) -> dict[str, Any]:
        process = self._ensure_started()
        assert process.stdout is not None
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                raise ObscuraError(f"Obscura MCP request timed out after {self.timeout:g}s")
            line = process.stdout.readline()
            if not line:
                raise ObscuraError("Obscura MCP server closed stdout")
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ObscuraError("Obscura MCP server returned invalid JSON") from exc
            if message.get("id") != request_id:
                continue
            if "error" in message:
                raise ObscuraError(f"Obscura MCP error: {message['error']}")
            result = message.get("result")
            if not isinstance(result, dict):
                raise ObscuraError("Obscura MCP response did not contain a result object")
            return result

    def _request(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        process = self._ensure_started()
        assert process.stdin is not None
        request_id = self._next_id
        self._next_id += 1
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": dict(params)}
        try:
            process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\\n")
            process.stdin.flush()
            return self._read_response(request_id)
        except OSError as exc:
            raise ObscuraError("Could not communicate with Obscura MCP server") from exc

    def _notify(self, method: str, params: Mapping[str, Any]) -> None:
        process = self._ensure_started()
        assert process.stdin is not None
        payload = {"jsonrpc": "2.0", "method": method, "params": dict(params)}
        process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\\n")
        process.stdin.flush()

    def list_tools(self) -> list[dict[str, Any]]:
        with self._lock:
            tools = self._request("tools/list", {}).get("tools", [])
            if not isinstance(tools, list):
                raise ObscuraError("Invalid Obscura tools list")
            return [item for item in tools if isinstance(item, dict)]

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if name not in self.allowed_tools:
            raise PermissionError(f"Obscura tool is not enabled for Omni Brain: {name}")
        with self._lock:
            result = self._request("tools/call", {
                "name": name, "arguments": dict(arguments or {})})
            if result.get("isError") is True:
                raise ObscuraError(f"Obscura tool failed: {name}")
            return result

    def navigate(self, url: str) -> dict[str, Any]:
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise ValueError("Only explicit HTTP(S) URLs are accepted")
        return self.call_tool("browser_navigate", {"url": url})

    def snapshot(self, max_chars: int = 12000) -> dict[str, Any]:
        if not isinstance(max_chars, int) or not 0 <= max_chars <= 50000:
            raise ValueError("max_chars must be between 0 and 50000")
        return self.call_tool("browser_snapshot", {"max_chars": max_chars})

    def close(self) -> None:
        with self._lock:
            process, self._process = self._process, None
            if process is None:
                return
            try:
                if process.stdin:
                    process.stdin.close()
            finally:
                try:
                    process.terminate()
                    process.wait(timeout=3)
                except Exception:
                    try:
                        process.kill()
                    except Exception:
                        pass

    def __enter__(self) -> "ObscuraBrowser":
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
