"""Run the five local design tools through MCP. Supply the TI SNOSBT0L PDF and a review folder."""
import argparse
import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main(pdf, parent):
    server = StdioServerParameters(command=sys.executable, args=[
        "-B", str(Path(__file__).resolve().parents[1] / "run_mcp_server.py"), "--backend", "sexpr"],
        env={"KICAD_AGENT_OUTPUT_DIR": str(parent.resolve())})
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=720)) as client:
            await client.initialize()
            print(len((await client.list_tools()).tools), "tools", flush=True)

            async def call(name, **args):
                response = await client.call_tool(name, args)
                body = json.loads(response.content[0].text)
                if response.isError or body["status"] != "success":
                    raise RuntimeError(body)
                print(name, "OK", flush=True)
                return body["data"]

            evidence = await call("read_datasheet", path=str(pdf.resolve()), pages=[6,7,8,14])
            assert len(evidence["requirements"]) == 3
            for row in evidence["requirements"]:
                spec = await call("find_reference_circuit", part=row["part"])
                assert all(spec[key] == row[key] for key in ("input_v","output_v","load_ma"))
            params = dict(part="LM7805", input_v=9, load_ma=50)
            plan = await call("design_regulator_module", **params)
            verdict = await call("check_component_compatibility", source_v=plan["reference"]["output_v"],
                                 receiver_v=[4.5,5.5], available_ma=50, required_ma=40,
                                 source_interface="dc", receiver_interface="dc")
            assert verdict["result"] == "within_supplied_limits"
            result = await call("build_regulator_board", **params)
            assert result["drc"]["status"] == "clean" and not result["erc"]["violations"]
            print(result["directory"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output_parent", type=Path)
    args = parser.parse_args()
    asyncio.run(main(args.pdf, args.output_parent))
