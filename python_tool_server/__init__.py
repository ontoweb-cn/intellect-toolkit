"""
Python Tool MCP Server — exposes all intellect-agent tools via MCP stdio protocol.

Usage:
    python -m python_tool_server             # all tools
    python -m python_tool_server --toolset file,terminal   # subset
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

logger = logging.getLogger(__name__)


def create_mcp_server(toolset_filter: list[str] | None = None, expose_all: bool = False,
                      deny_dangerous_tools: bool = False):
    """Compatibility wrapper returning the unified hardened stdio server.

    The legacy FastMCP implementation lacked Stage A metadata/context/meta
    tools and could bypass host governance; all entries now share one server.
    """
    from python_tool_server.server import MCPToolServer

    server = MCPToolServer(
        toolset_filter=toolset_filter,
        expose_all=expose_all,
        deny_dangerous=deny_dangerous_tools,
    )

    class _UnifiedServer:
        def __init__(self, inner):
            self._server = inner
            self._tools = inner._tools

        async def run_stdio_async(self):
            import asyncio
            await asyncio.to_thread(self._server.serve_forever)

    return _UnifiedServer(server)

def main():
    # Stage A / team gateway integration: `python -m python_tool_server`
    # uses the hardened newline-delimited stdio server (metadata `_meta`,
    # ToolCallContext, host meta tools, --deny-dangerous-tools) instead of the
    # legacy FastMCP wrapper. `create_mcp_server` remains importable for
    # backwards compatibility.
    from python_tool_server.server import main as _stdio_main

    _stdio_main()


if __name__ == "__main__":
    main()
