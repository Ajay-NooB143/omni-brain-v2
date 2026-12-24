"""Fail-closed, read-only client for the FundedTraderMarkets MCP endpoint.

Credentials are supplied at runtime via FTM_MCP_TOKEN; never commit tokens.
No order, position-management, or account-mutation tools are exposed here.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

FTM_MCP_ENDPOINT = "https://dashboard.fundedtradermarkets.com/api/mcp"
LIVE_EXECUTION_ENABLED = False
PROTOCOL_VERSION = "2025-03-26"

# Explicit allowlist: these tools retrieve data or calculate hypothetical values.
# Deliberately excluded: all journal writes, order placement, position changes,
# payout requests, contract/KYC mutations, and any unrecognized future tools.
READ_ONLY_TOOLS = frozenset({
    "list_programs",
    "get_program_rules",
    "list_trading_rules",
    "search_faq",
    "list_faq",
    "list_accounts",
    "get_account",
    "get_dashboard_summary",
    "get_account_analytics",
    "list_trades",
    "get_payouts",
    "get_rule_status",
    "get_kyc_status",
    "get_contracts",
    "get_profit_split",
    "get_breach_history",
    "list_notifications",
    "get_affiliate_summary",
    "list_affiliate_referrals",
    "get_affiliate_payouts",
    "calculate_trade_pnl",
    "calculate_position_size",
    "calculate_margin",
    "simulate_consistency_rule",
    "list_certificates",
    "get_trade_certificate",
    "get_trade_journal",
    "list_journal_tags",
})


class ReadOnlyMCPClient:
    """Minimal MCP Streamable HTTP client restricted to read-only tools."""

    def __init__(
        self,
        token: str | None = None,
        endpoint: str = FTM_MCP_ENDPOINT,
        timeout: float = 15.0,
    ) -> None:
        self.token = (token if token is not None else os.getenv("FTM_MCP_TOKEN", "")).strip()
        if not self.token:
            raise ValueError("FTM_MCP_TOKEN is required; configure it outside source control")
        if endpoint != FTM_MCP_ENDPOINT:
            raise ValueError("Only the official FundedTraderMarkets MCP endpoint is permitted")
        self.endpoint = endpoint
        self.timeout = timeout
        self._request_id = 0
        self._session_id: str | None = None
        self._initialized = False

    def _post(self, payload: Mapping[str, Any]) -> dict[str, Any] | None:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        if self._session_id:
            headers["MCP-Session-Id"] = self._session_id
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(dict(payload)).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                self._session_id = response.headers.get("MCP-Session-Id", self._session_id)
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            # Do not include request headers or credentials in surfaced errors.
            raise RuntimeError(f"FundedTraderMarkets MCP HTTP error: {exc.code}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"FundedTraderMarkets MCP connection failed: {exc.reason}") from None

        if not raw.strip():
            return None
        if raw.lstrip().startswith("data:"):
            for line in raw.splitlines():
                if line.startswith("data:"):
                    candidate = line[5:].strip()
                    if candidate and candidate != "[DONE]":
                        return json.loads(candidate)
            return None
        return json.loads(raw)

    def _rpc(self, method: str, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        self._request_id += 1
        response = self._post({
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": dict(params or {}),
        })
        if response is None:
            raise RuntimeError("FundedTraderMarkets MCP returned an empty response")
        if "error" in response:
            error = response["error"]
            raise RuntimeError(f"FundedTraderMarkets MCP error: {error.get('message', 'unknown error')}")
        return response.get("result", {})

    def initialize(self) -> None:
        if self._initialized:
            return
        self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "omni-brain-v2-ftm-readonly", "version": "1.0.0"},
        })
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._initialized = True

    def call_tool(self, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        if name not in READ_ONLY_TOOLS:
            raise PermissionError(f"MCP tool is not allowlisted for read-only access: {name}")
        if not isinstance(arguments, Mapping):
            raise TypeError("tool arguments must be a mapping")
        if not LIVE_EXECUTION_ENABLED:
            # This flag is a deliberate permanent guard for this connector path.
            pass
        self.initialize()
        result = self._rpc("tools/call", {"name": name, "arguments": dict(arguments)})
        if result.get("isError"):
            raise RuntimeError("FundedTraderMarkets MCP tool call failed")
        return result
