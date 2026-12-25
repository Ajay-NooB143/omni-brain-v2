import unittest
from modules.obscura_browser import ObscuraBrowser

class ObscuraBrowserPolicyTests(unittest.TestCase):
    def test_default_allowlist_is_read_oriented(self):
        browser = ObscuraBrowser()
        self.assertIn("browser_snapshot", browser.allowed_tools)
        self.assertNotIn("browser_click", browser.allowed_tools)
        self.assertNotIn("browser_fill", browser.allowed_tools)
        self.assertNotIn("browser_evaluate", browser.allowed_tools)

    def test_disallowed_tool_is_rejected_before_process_access(self):
        with self.assertRaises(PermissionError):
            ObscuraBrowser().call_tool("browser_click", {"ref": "x"})

    def test_navigation_requires_http_scheme(self):
        with self.assertRaises(ValueError):
            ObscuraBrowser().navigate("file:///etc/passwd")

    def test_navigation_requires_started_process(self):
        with self.assertRaises(Exception):
            ObscuraBrowser().navigate("https://example.com")

    def test_snapshot_bounds(self):
        with self.assertRaises(ValueError):
            ObscuraBrowser().snapshot(50001)
        with self.assertRaises(ValueError):
            ObscuraBrowser().snapshot(-1)

    def test_invalid_timeout(self):
        with self.assertRaises(ValueError):
            ObscuraBrowser(timeout=0)

if __name__ == "__main__":
    unittest.main()
