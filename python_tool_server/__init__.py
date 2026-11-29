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


def create_mcp_server(toolset_filter: list[str] | None = None, expose_all: bool = False):
    """Create a FastMCP server with all intellect-agent tools registered."""
    from tools.registry import discover_builtin_tools

    # Ensure all built-in tools are discovered and registered
    discover_builtin_tools()

    from tools.registry import registry
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP(name="intellect-tools")

    # Grab a snapshot of all registered tool entries
    for entry in registry._snapshot_entries():
        # Apply optional toolset filter
        if toolset_filter and entry.toolset not in toolset_filter:
            continue

        # Skip tools whose availability check fails (unless expose_all)
        if not expose_all:
            try:
                if entry.check_fn and not entry.check_fn():
                    continue
            except Exception:
                continue

        tool_name = entry.name
        handler_fn = entry.handler
        is_async = entry.is_async
        description = entry.schema.get("description", "")

        # Create the per-tool handler with tool_name captured in closure.
        # FastMCP inspects the function signature to determine parameters,
        # so we build a generic function and override its schema.
        async def _make_handler(name=tool_name, fn=handler_fn, async_flag=is_async):
            async def _handler(args: str = "") -> str:
                params = {}
                if args:
                    try:
                        params = json.loads(args)
                    except json.JSONDecodeError:
                        params = {"args": args}

                try:
                    if async_flag:
                        result = await fn(params)
                    else:
                        result = fn(params)
                    if isinstance(result, str):
                        return result
                    return json.dumps(result)
                except Exception as exc:
                    logger.error("Tool %s error: %s", name, exc)
                    return json.dumps({"error": str(exc)})

            _handler.__name__ = name
            _handler.__qualname__ = name
            return _handler

        # Actually create the closure function
        async def _handler(args: str = "") -> str:
            params = {}
            if args:
                try:
                    params = json.loads(args)
                except json.JSONDecodeError:
                    params = {"args": args}
            try:
                if is_async:
                    result = await handler_fn(params)
                else:
                    result = handler_fn(params)
                if isinstance(result, str):
                    return result
                return json.dumps(result)
            except Exception as exc:
                logger.error("Tool %s error: %s", tool_name, exc)
                return json.dumps({"error": str(exc)})

        _handler.__name__ = tool_name
        _handler.__qualname__ = tool_name

        # Register with FastMCP using add_tool() so we can set the name
        mcp.add_tool(fn=_handler, name=tool_name, description=description)

    return mcp


def main():
    parser = argparse.ArgumentParser(description="Intellect Tool MCP Server (FastMCP)")
    parser.add_argument(
        "--toolset", "-t",
        help="Comma-separated list of toolsets to expose (default: all)",
    )
    parser.add_argument(
        "--expose-all",
        action="store_true",
        help="Expose all tools regardless of check_fn (for Rust agent)",
    )
    args = parser.parse_args()

    toolset_filter = args.toolset.split(",") if args.toolset else None

    mcp = create_mcp_server(toolset_filter, expose_all=args.expose_all)

    import asyncio

    async def _run():
        await mcp.run_stdio_async()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
