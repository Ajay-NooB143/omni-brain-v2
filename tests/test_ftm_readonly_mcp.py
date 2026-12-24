import unittest

from modules.ftm_readonly_mcp import (
    FTM_MCP_ENDPOINT,
    LIVE_EXECUTION_ENABLED,
    READ_ONLY_TOOLS,
    ReadOnlyMCPClient,
)


class FundedTraderMarketsReadOnlyTests(unittest.TestCase):
    def test_endpoint_is_the_official_mcp_endpoint(self):
        self.assertEqual(
            FTM_MCP_ENDPOINT,
            "https://dashboard.fundedtradermarkets.com/api/mcp",
        )

    def test_live_execution_is_hard_disabled(self):
        self.assertIs(LIVE_EXECUTION_ENABLED, False)

    def test_only_read_only_tools_are_allowlisted(self):
        self.assertIn("list_accounts", READ_ONLY_TOOLS)
        self.assertIn("get_dashboard_summary", READ_ONLY_TOOLS)
        self.assertIn("get_rule_status", READ_ONLY_TOOLS)
        self.assertNotIn("place_order", READ_ONLY_TOOLS)
        self.assertNotIn("close_position", READ_ONLY_TOOLS)
        self.assertNotIn("save_trade_journal", READ_ONLY_TOOLS)

    def test_client_refuses_unknown_or_write_tools_before_network(self):
        client = ReadOnlyMCPClient(token="test-token")
        for name in ("place_order", "close_position", "save_trade_journal", "unknown"):
            with self.subTest(name=name):
                with self.assertRaises(PermissionError):
                    client.call_tool(name, {})

    def test_client_requires_token(self):
        with self.assertRaises(ValueError):
            ReadOnlyMCPClient(token="")

    def test_tool_arguments_must_be_a_mapping(self):
        client = ReadOnlyMCPClient(token="test-token")
        with self.assertRaises(TypeError):
            client.call_tool("list_accounts", ["ACTIVE"])


if __name__ == "__main__":
    unittest.main()
