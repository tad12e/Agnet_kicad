"""Smoke test against the local website. Generates one draft in the server temp directory."""
import asyncio
import sys
import json
from datetime import timedelta
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def payload(reply):
    assert not reply.isError, reply.content
    return reply.structuredContent or json.loads(reply.content[0].text)


async def check(port):
    base = f"http://127.0.0.1:{port}"
    async with httpx.AsyncClient(timeout=300) as http:
        async with streamable_http_client(base + "/mcp", http_client=http) as (r, w, _):
            async with ClientSession(r, w, read_timeout_seconds=timedelta(seconds=300)) as client:
                print((await client.initialize()).serverInfo, flush=True)
                tools = {t.name for t in (await client.list_tools()).tools}
                assert tools == {"list_templates", "example_project", "synthesize_circuit"}
                templates = await client.call_tool("list_templates", {})
                assert len(payload(templates)["templates"]) == 4
                example = await client.call_tool("example_project", {"project": "orbit64"})
                assert (await http.get(payload(example)["zip"])).content.startswith(b"PK")
                result = await client.call_tool("synthesize_circuit", {"prompt": "NE555 LED flasher"})
                assert not result.isError, result.content
                print(payload(result), flush=True)
                for ext, url in payload(result)["downloads"].items():
                    response = await http.get(url)
                    assert response.status_code == 200 and f"(kicad_{ext}" in response.text
                print("MCP discovery, example ZIP, synthesis and both downloads passed")


if __name__ == "__main__":
    asyncio.run(check(int(sys.argv[1]) if len(sys.argv) > 1 else 8080))

