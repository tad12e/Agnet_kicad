"""End-to-end stdio check for external AI clients. Uses a temporary schematic."""
import asyncio
from datetime import timedelta
import json
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from kicad_agent.agent.tools import tool_call_to_action
from kicad_agent.backends.sexpr import SexprBackend


async def exercise(root):
    server = StdioServerParameters(command=sys.executable, args=[
        "-B", str(Path(__file__).resolve().parents[1] / "run_mcp_server.py"), "--backend", "sexpr"])
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=360)) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            names = {tool.name for tool in tools}
            assert len(names) == len(tools)
            assert {"get_component_details", "trace_schematic_nets", "preview_schematic_repair"} <= names
            print(f"{len(names)} unique MCP tools", flush=True)

            async def call(name, **args):
                response = await client.call_tool(name, args)
                body = json.loads(response.content[0].text)
                assert not response.isError and body["status"] == "success", body
                return body.get("data", body)

            missing = await client.call_tool("trace_schematic_nets", {})
            assert missing.isError
            library = await call("get_component_details", lib_id="Device:LED")
            assert library["pins"]["2"]["name"] == "A"
            await call("open_schematic", path=str(root))
            state = await call("get_schematic_state")
            assert state["component_count"] == 2, state
            led = await call("get_component_details", reference="D1")
            assert led["coordinates"] == "sheet_mm"
            print("Library and placed symbol returned; two components", flush=True)
            nets = await call("trace_schematic_nets", reference="D1", pin="2")
            assert nets["total"] == 1 and len(nets["nets"][0]["members"]) == 1, nets
            print("Confirmed isolated D1 pin 2", flush=True)
            preview = await call("preview_schematic_repair", profile="led")
            assert preview["connections"][0]["status"] == "verified", preview
            assert preview["after"]["error"] == 2 and preview["before"]["error"] == 4
            print("Verified LED repair preview", preview["connections"], flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "example.kicad_sch"
        backend = SexprBackend(sch_filepath=str(path))
        for lib, ref, x, rotation in [("Device:LED", "D1", 50.8, 0), ("Device:R", "R1", 81.28, 270)]:
            result = backend.execute(tool_call_to_action("add_symbol", {
                "reference": ref, "lib_id": lib, "value": ref, "x": x, "y": 101.6, "rotation": rotation}))
            assert result.success, result.error
        original = path.read_bytes()
        asyncio.run(exercise(path))
        assert original == path.read_bytes()
        print("Source unchanged")
