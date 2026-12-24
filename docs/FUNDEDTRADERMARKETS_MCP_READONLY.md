# FundedTraderMarkets MCP (read-only)

## Security boundary

This integration is a data connector only. It exposes an explicit allowlist of read-only
FundedTraderMarkets MCP tools through `modules.ftm_readonly_mcp.ReadOnlyMCPClient`.
Unknown tools and all write/position/order tools are rejected locally before a network call.

Live execution is not implemented in this connector. Do not add order placement, position
closing/modification, payout requests, journal writes, contract mutations, or KYC mutations
to the allowlist. The existing trading orchestrator is not wired to this connector.

## Runtime configuration

Set the bearer token in the process environment (or your secret manager), never in source:

```sh
export FTM_MCP_TOKEN='[your FundedTraderMarkets MCP access token]'
```

Endpoint is pinned in code to:

`https://dashboard.fundedtradermarkets.com/api/mcp`

The token is not checked into Git, logged, or returned in exceptions. Do not paste it into
GitHub issues, commits, chat messages, or application logs.

## Example

```python
from modules.ftm_readonly_mcp import ReadOnlyMCPClient

client = ReadOnlyMCPClient()
accounts = client.call_tool("list_accounts", {"limit": 25})
summary = client.call_tool("get_dashboard_summary", {})
```

The MCP endpoint must authorize the supplied token for the requested read-only tools.
Authentication/authorization failures fail closed. This connector has not been validated
against a live MCP session in CI; configure a token in a secure runtime and perform a
read-only smoke test before deployment.

## Tests

```sh
python -m unittest discover -s tests -p 'test_ftm_readonly_mcp.py' -v
```

No live orders or trading execution are performed by these tests.
