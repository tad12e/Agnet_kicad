# KiCad AI Agent

**Windows public beta · KiCad 10** · [Download the plugin](https://github.com/tad12e/Agnet_kicad/releases/tag/v1.7.1-beta.1) · [Website](https://tad12e.github.io/Agnet_kicad/) · [Report a bug](https://github.com/tad12e/Agnet_kicad/issues/new/choose)

The Inspector runs locally. You can install it without Python setup, an AI key or cloud hosting. Try the [practice project](website/downloads/Orbit64-Repair-Lab.zip) on a copy. Review every proposed fix. These tools cannot certify a board for fabrication.


Connect an AI assistant to KiCad through the Model Context Protocol (MCP). The assistant can inspect a schematic, trace a pin through the exported netlist, preview a repair, and generate a routed regulator board. KiCad runs the electrical and board checks locally.

**[Explore Orbit 64](examples/orbit64)** · [Download the repository ZIP](https://github.com/tad12e/Agnet_kicad/archive/refs/heads/main.zip) · [Connect an AI client](#connect-an-ai-client) · [Try a wire repair](#try-a-wire-repair)

## Use Design Inspector inside KiCad 10

[Download the plugin ZIP](website/downloads/kicad-agent.zip) · [Installation and shortcuts](INSPECTOR.md) · [Sample inspection report](examples/inspector/Orbit64-inspection.html)

Keep the plugin ZIP intact. In KiCad's project manager, choose **Plugin and Content Manager → Install from File**. Apply changes and restart KiCad. Open a saved board and select **Tools → External Plugins → KiCad Design Inspector**. Press **F1** for setup checks or **F5** to scan. Local checks work without an AI account or a separate MCP server.

The sample report uses a deliberately damaged copy of Orbit 64. Download the HTML file and open it locally to see all four findings.

## Orbit 64 · Six-layer LED panel

[![KiCad 3D rendering of the Orbit 64 display with 64 red LEDs between two banks of shift registers](examples/orbit64/orbit.png)](examples/orbit64)

**149 components · 143 nets · 420 pads · 658 trace segments · 6 vias**

Eight cascaded shift registers drive the 8 × 8 display. Each LED has its own output and series resistor. Two internal planes distribute ground and 5 V. An external controller supplies the pattern through J1.

[View the pin map and example pattern](examples/orbit64#controller-interface) · [Schematic](examples/orbit64/Orbit64.kicad_sch) · [PCB](examples/orbit64/Orbit64.kicad_pcb) · [ERC](examples/orbit64/erc.json) · [DRC and schematic comparison](examples/orbit64/drc.json)

KiCad reported zero electrical or board rule violations, zero unconnected items and zero schematic mismatches. Orbit 64 is a custom, unbuilt example for exploring a larger design with the agent. The automatic board generator currently targets the regulator examples below.

## Open a demo in KiCad

No Python install or AI account is needed to view the projects. Extract the repository ZIP and choose **KiCad 10 → File → Open Project**. Select `examples/orbit64/Orbit64.kicad_pro`, open the PCB and press **Alt+3** for the 3D viewer.

Try asking a connected assistant to inspect the schematic with this prompt.

> Trace U1 pin 15 to its LED, identify the resistor in that path, and show which connector brings in the serial data. Leave the design unchanged.

## Regulator examples

For a smaller project, open `examples/regulators/5V/regulator.kicad_pro`.

![KiCad render of the LM7805 regulator board](examples/regulators/5V/regulator-front.png)

| Example | Nominal input | Board | Design files | KiCad checks |
| --- | ---: | --- | --- | --- |
| LM7805 · 5 V | 9 V | 40 × 26 mm | [Schematic](examples/regulators/5V/regulator.kicad_sch) · [PCB](examples/regulators/5V/regulator.kicad_pcb) | [Report](examples/regulators/5V/review.json) |
| LM7812 · 12 V | 16 V | 36 × 26 mm | [Schematic](examples/regulators/12V/regulator.kicad_sch) · [PCB](examples/regulators/12V/regulator.kicad_pcb) | [Report](examples/regulators/12V/review.json) |
| LM7815 · 15 V | 18 V | 48 × 26 mm | [Schematic](examples/regulators/15V/regulator.kicad_sch) · [PCB](examples/regulators/15V/regulator.kicad_pcb) | [Report](examples/regulators/15V/review.json) |

All three examples passed KiCad ERC, DRC and schematic-to-PCB comparison with zero unconnected items. Each report includes the component list, pin groups, placement coordinates and check results.

> **Hardware status** — These are unbuilt review projects for a nominal 50 mA load. They have no input protection. Before fabrication, verify the exact parts, polarity, capacitor ratings, supply tolerance and thermal performance. The [TI datasheet](https://www.ti.com/lit/ds/symlink/lm340.pdf#page=14) shows the regulator circuit in Figure 18.

## Choose your connection

| Goal | What runs where |
| --- | --- |
| Inspect saved files in KiCad | Install the plugin ZIP. No server required. |
| Use an AI client that launches local MCP tools | Install the source and run the stdio server below on the same PC. File edits can be immediate. Work on a copy. |
| Ask ChatGPT without an API key | Use Repairs → AI Plan → Copy prompt. Inspect the evidence before sharing it, then paste the JSON reply back into KiCad. |
| Try HTTP MCP locally | [Local demo](LOCAL-WEB.md) provides templates and examples only. It cannot edit your desktop project. |
| Connect ChatGPT directly to MCP | Requires a compatible workspace and an authenticated, reachable server or supported tunnel. [OpenAI setup](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt). No public endpoint is provided. |

## Connect an AI client

The external assistant chooses tools and interprets results. The local server reads and writes KiCad files and calls `kicad-cli`. The direct MCP tools work without a second model API key. The optional built-in LLM workflow has its own provider settings.

### 1. Install the server

The examples were tested on Windows with Python 3.13 and KiCad 10. Install KiCad with its standard symbol and footprint libraries. Run these commands in PowerShell.

```powershell
git clone https://github.com/tad12e/Agnet_kicad.git
Set-Location Agnet_kicad
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -B scripts/check_mcp_engineering.py
```

The smoke test starts a local MCP client, creates a temporary LED circuit, inspects its pins and previews a repair. Look for `Source unchanged` at the end. If KiCad is installed outside the default Windows folder, put `kicad-cli` on PATH and set `KICAD10_SYMBOL_DIR` and `KICAD10_FOOTPRINT_DIR` to the library directories.

### 2. Register the local stdio server

For clients that use an `mcpServers` configuration, merge this entry into your existing settings. Replace `C:/projects/Agnet_kicad` with your checkout path. Create the output folder first or set it to an existing directory.

```json
{
  "mcpServers": {
    "kicad-agent": {
      "command": "C:/projects/Agnet_kicad/.venv/Scripts/python.exe",
      "args": ["-B", "C:/projects/Agnet_kicad/run_mcp_server.py", "--backend", "sexpr"],
      "env": {"KICAD_AGENT_OUTPUT_DIR": "C:/projects/KiCad-reviews"}
    }
  }
}
```

Restart the client and refresh its tool list. Look for `get_component_details`, `trace_schematic_nets` and `build_regulator_board`. File mode reads saved documents. Save any edits in KiCad first and use a project copy for experiments, because editing tools can write immediately.

### 3. Give the assistant a task

> Find the TI LM7805 reference circuit and plan a 9 V input, 5 V output regulator for a 50 mA load. Show the pin connections and estimated load dissipation. Build a new 40 mm wide review board, then report the output folder, ERC, DRC, unrouted connections and schematic parity.

The server creates a fresh project folder under `KICAD_AGENT_OUTPUT_DIR`, or under the system temporary directory if unset. The [design smoke test](scripts/check_mcp_design.py) exercises the same workflow with a local copy of TI's SNOSBT0L PDF.

## Try a wire repair

Compare the [broken schematic](examples/wire-repair/Before/grid_pair.kicad_sch) with the [intact reference](examples/wire-repair/After/grid_pair.kicad_sch). One wire between R1 pin 2 and R2 pin 1 is missing. The broken example has two open-pin errors. The restored example has none.

Run this from the repository root. Use an unused output directory.

```powershell
.\.venv\Scripts\python.exe scripts/verify_schematic.py examples/wire-repair/Before/grid_pair.kicad_sch --reference examples/wire-repair/After/grid_pair.kicad_sch --out repaired-pair
```

Open `repaired-pair/grid_pair.kicad_sch` to inspect the result. Omit `--out` for a preview. Reference recovery accepts missing wires and junctions from a trusted revision of the same project. It rejects unrelated changes. Without a reference, use `--connect R1.2=R2.1` for an intended isolated pair, or a supported two-part profile such as `--profile led`.

## Capabilities and limits

| Tool | What it checks or creates |
| --- | --- |
| `get_component_details` | Pin names, electrical types, power pins, coordinates and available datasheet metadata |
| `trace_schematic_nets` | Actual net membership across the saved hierarchy. Open the root schematic first. |
| `preview_schematic_repair` | ERC and footprint audit, with optional trial connections on a disposable copy |
| `read_datasheet` | Page evidence and circuit captions from text PDFs. Structured extraction covers the supported TI tables. |
| `find_reference_circuit` | Curated TI LM7805, LM7812 and LM7815 references with source pages |
| `check_component_compatibility` | Supplied voltage ranges, current budgets, interface families and optional one-way logic thresholds |
| `design_regulator_module` | Part selection and pin connections for the three TO-220 regulator examples |
| `build_regulator_board` | Placement and two-layer routing for that regulator topology, with a 36–70 mm board width |

Automatic layout currently covers the regulator family above. Complex boards still require engineering decisions and independent review. Digital compatibility checks leave timing, loading and bidirectional behavior for review.

## Development

- [MCP entry point](src/kicad_agent/mcp/server.py) and [tool catalog](src/kicad_agent/mcp/catalog.py)
- [Schematic repair](src/kicad_agent/schematic/wire_repair.py) and [KiCad checks](src/kicad_agent/verification/kicad_checks.py)
- [Regulator generator](src/kicad_agent/pcb/regulator.py) and [component data](src/kicad_agent/schematic/component_data.py)

Run the focused tests with `.venv\Scripts\python.exe -m pytest tests/unit/mcp/test_engineering.py tests/unit/mcp/test_design_tools.py tests/unit/test_wire_repair.py -q`. Run the full unit suite with python -m pytest tests/unit.
