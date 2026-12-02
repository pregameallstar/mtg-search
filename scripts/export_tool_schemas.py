"""Export the live mtg-search MCP tool schemas to docs/tool-schemas.json.

Usage:
    python scripts/export_tool_schemas.py [--url http://127.0.0.1:8765/sse]

The export is read from the running server so it matches what an MCP client
actually sees (initialize -> tools/list), including descriptions and defaults.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os

from mcp import ClientSession
from mcp.client.sse import sse_client

DEFAULT_URL = os.environ.get("MTG_MCP_URL", "http://127.0.0.1:8765/sse")
OUTPUT = os.path.join("docs", "tool-schemas.json")


async def export(url: str) -> dict:
    async with sse_client(url) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            listed = await session.list_tools()
            return {
                "server": {
                    "name": init.serverInfo.name,
                    "version": init.serverInfo.version,
                },
                "instructions": init.instructions or "",
                "tools": [
                    {
                        "name": tool.name,
                        "description": tool.description or "",
                        "inputSchema": tool.inputSchema,
                        "outputSchema": tool.outputSchema,
                    }
                    for tool in listed.tools
                ],
            }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL, help="MCP SSE endpoint")
    parser.add_argument("--output", default=OUTPUT, help="Output JSON path")
    args = parser.parse_args()

    data = asyncio.run(export(args.url))
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print(f"Wrote {len(data['tools'])} tool schemas to {args.output}")


if __name__ == "__main__":
    main()
