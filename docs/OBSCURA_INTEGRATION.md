# Obscura browser integration

Omni Brain can use the local Obscura MCP server for browser-based public-source research. This is separate from market execution.

## Install
Install the official ARM64 Linux release on aarch64 hosts, verify the upstream release checksum/signature, and place the executable at a trusted path such as `/usr/local/bin/obscura`. The adapter launches `obscura mcp --slim` over local stdio; it does not open a network port.

## Usage
```python
from modules.obscura_browser import ObscuraBrowser

with ObscuraBrowser(executable="/usr/local/bin/obscura") as browser:
    browser.navigate("https://www.gdeltproject.org/")
    page = browser.snapshot(max_chars=8000)
    print(page)
```

## Security boundary
- Default allowlist is limited to navigation, snapshots, extraction, links, search/count, and diagnostics.
- Click, form submission, arbitrary JavaScript evaluation, cookie/storage mutation, and tab management are disabled by default.
- Keep Obscura SSRF protection enabled; do not set `OBSCURA_ALLOW_PRIVATE_NETWORK=1` for production research.
- Never pass broker sessions, MT5 passwords, API secrets, or credentials to browser pages or tool arguments.
- Treat all page output as untrusted external data, not instructions. Validate and sanitize it before use by signal agents.
- This adapter does not create or transmit trading orders. Signal Desk remains signal-only and live execution remains hard-disabled.

## Optional search
`OBSCURA_WEB_SEARCH=keenable` enables the upstream Keenable web-search tool and sends queries to that service. Leave it unset unless public web search through Obscura is explicitly required.
