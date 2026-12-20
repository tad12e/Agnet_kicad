# KiCad Design Inspector · KiCad 10

## Install the plugin

1. Download the [KiCad plugin ZIP](website/downloads/kicad-agent.zip). On GitHub use **Download raw file**. Keep this ZIP intact. The source repository ZIP is a separate download.
2. In the KiCad 10 project manager, open **Plugin and Content Manager → Install from File**. Select the plugin ZIP and apply pending changes. For an existing manual installation, avoid installing a duplicate copy through the package manager.
3. Restart KiCad, open a saved PCB, and launch **KiCad Design Inspector** from **Tools → External Plugins**. Press **F1** to check for the schematic, KiCad CLI and packaged PDF reader.
4. Press **F5** to scan. The Inspector runs locally without an MCP server or AI login. To practice, use the [Orbit 64 example](examples/orbit64). Save the board and matching schematic before scanning.

## Preferences and reports

**Settings** controls the main Inspector theme (dark, light or high contrast), default severity filter, preferred export format, optional scan on launch and quick tips. Settings are local to this computer and separate from provider credentials. Other windows use their existing colors or native system controls.

**Report** saves all findings, item locations when available, scan time and check coverage. HTML opens locally and supports browser printing or Save as PDF. CSV includes coverage rows followed by findings. JSON retains structured issue data. Reports can contain project names, file paths and circuit details. Review before sharing. A partial scan does not certify a clean design.

| Shortcut | Action |
| --- | --- |
| F1 | Guide and installation status |
| F5 | Scan saved design |
| Ctrl+F | Search findings |
| F8 or Shift+F8 | Next or previous finding |
| Ctrl+E | Export report |

## Inspect a design

In PCB Editor, open a saved board. Choose **Tools → External Plugins → KiCad Design Inspector** or hover over the two blue plugin buttons and choose the one labeled **KiCad Design Inspector**. The companion window floats over the right edge of the editor and can be moved or resized. The separate desktop prototype still uses illustrative data.

1. Save changes in both PCB Editor and Schematic Editor. Choose **Scan design**. The Inspector runs KiCad CLI on saved files in the background. It does not apply repairs. KiCad may mark a board modified when an action plugin runs. The asterisk is not evidence that a repair occurred.
2. Filter by check or severity, or search for a reference, pin, net or rule. **DRC** includes unrouted items in the summary. Select **Unrouted** to isolate them. **Sync** reports schematic parity findings. **ERC** includes all sheets returned by KiCad. Missing or failed checks are marked unavailable. Open **Checks** for details.
3. Click a result. KiCad highlights matching PCB objects. For a multi-item finding, use the target dropdown to switch objects. **Locate on PCB** requests focus again. Schematic-only issues without a matching board object show their sheet and coordinates where available. The schematic editor does not receive highlights.
4. **Trace net** lists pads sharing a net on the live PCB. This is logical membership. Use DRC to find missing copper. **Report** saves all findings and check coverage, regardless of the visible filter.
5. Rescan after edits. Saved board, local schematic, project and rules file changes invalidate navigation. Unsaved edits and external hierarchical files may not be detected. No automated repair or datasheet inference runs here.

The same-name root schematic must be beside the board for ERC and parity checks. PCB-only projects still get DRC. This version uses KiCad 10’s legacy Python action plugin API. It has been tested on Windows.

## Installation

On a separate computer with KiCad 10, use Plugin and Content Manager → Install from File with the copilot v1.1.0 ZIP. Restart KiCad. Avoid installing duplicate copies through both the user scripting directory and PCM. The existing local development install has already been updated.

## Development

Run python -B tests/unit/test_design_inspector.py to exercise the report and scan logic without KiCad. Run python -B scripts/build_pcm.py to rebuild the plugin bundle. The production Inspector is in plugin/design_inspector.py and plugin/inspection.py. The Phase 1 preview in inspector/ remains separate.

## Visual debug in version 1.2

Open **Visual debug** from the Inspector. The viewer is a movable companion to PCB Editor. It starts with a snapshot of the open board. Choose **Schematic / Page 1** to see KiCad's SVG export of the saved root sheet. No extra GUI library is required.

- Select a finding or use **Previous** and **Next** to step through filtered results. Select an issue marker in the preview to jump to its row. A single location can have multiple findings.
- Click a pad or choose a net. Mint indicates matching PCB tracks and pads. Switch to the schematic for orange pin and endpoint-connected wire highlights. Select **All nets** to clear the trace.
- Drag to pan, scroll to zoom, use **Fit** for an overview or **Focus** for the selected issue or net. **Refresh** reloads the geometry. Save and rescan after changes to update the findings.
- **Locate on PCB** sends matching items to KiCad. Schematic markers appear in the Inspector preview only. An unmatched item may have no marker.

This is a diagnostic diagram. The PCB map uses pad envelopes for parts, circular pad markers, simplified track arcs and line or rectangle board outlines. Filled zones are omitted. The schematic preview supports the root page numbered 1. Mirrored pins, repeated sheets, buses, internal junctions and label-only connections may have incomplete highlights. A PCB net is a logical assignment. Endpoint highlights do not prove connectivity or that the two designs agree. Check the actual design and ERC, DRC and Sync reports before making edits.


## Schematic repairs

Save the board and close the saved schematic. Open **Repairs**, check the proposed edits, then choose **Verify preview**. Use the selector above the two views to review each change. Overlapping duplicate wires look identical after one is removed. **Apply selected** requires confirmation. The plugin only writes the matching root schematic. It checks the saved copy again and attempts rollback on failure if the files are still unchanged. Close Repairs to refresh the Inspector.

Single-sheet projects only. Candidates include exact duplicate segments and short aligned pairs of isolated pins supported by ERC and a matching two-pad, automatically named PCB net. Other faults need manual review. Confirm design intent against the schematic and board before approving. Temporary copies include the matching schematic, board, project, custom rules and local library tables when present. External dependencies are not copied.

**History** shows local snapshots under KiCadAgent/InspectorHistory in LocalAppData or your home folder. **Undo latest** preserves the current files and restores the previous schematic including its original findings. Changes to any tracked file or the backup block undo.

## Engineering

Choose **Engineering** to look up a component by board reference or part number, inspect a local text PDF, or compare limits you enter. Curated references cover TI LM7805, LM7812 and LM7815. Table extraction supports the matching SNOSBT0L format. Other documents may return headings and figure captions only. Review the original conditions. The compatibility calculator does not infer values from the board or verify thermal performance or signal timing. Building the package requires pypdf 7.4.2 (bundled with its license).


## AI Review

Save both editors. Run **Scan design** to include ERC, DRC and Sync results, then open **AI Review**. You can also open it directly for local checks. The Inspector exports the matching saved schematic netlist and compares it with saved board pad assignments. Search by reference, net or scan message. Select one topic to see its pins, component values and related passive connections. A change of selection resets the evidence and answer.

The checks flag one PCB net spanning multiple schematic nets, multiple output drivers, supply and ground pin labels sharing a net, I²C pull-ups missing or connected to multiple rails, and IC supply nets without an apparent bypass capacitor to ground. These checks depend on recognizable names, pin types and conventional reference prefixes. External components, intentional ties and unusual naming can cause false positives. A capacitor somewhere on a rail does not prove adequate local decoupling. Sheet changes outside the project folder may require reopening the panel.

For optional AI advice, choose OpenAI, Gemini or Anthropic and enter a model ID available on your account. Enter a provider API key in the masked field. New keys are held in memory for the dialog. Environment keys OPENAI_API_KEY, GEMINI_API_KEY and ANTHROPIC_API_KEY take precedence over current Copilot session settings unless you type an override. Model IDs can be set with OPENAI_MODEL, GEMINI_MODEL or ANTHROPIC_MODEL.

Edit the evidence to remove sensitive information and add known operating conditions. Try asking "Which pins suggest a split connection, and how do I check which file is right?" Choose **Ask AI** and review the confirmation. Each request shares the displayed question and evidence with the selected provider along with fixed review instructions. Your provider may charge you. Raw project files and prior answers are not uploaded. AI replies are advisory and cannot invoke tools or change a design. Check recommendations against the source schematic, component documentation and KiCad reports.



## Sync

Save both editors and click **Sync** next to **Scan design**. Search by reference, pin, net or value. The table compares exported component and pad data, including missing items, unequal values, footprint library IDs and pin net names. On single-sheet designs it also compares symbol links. **Locate on PCB** targets the live footprint or pad. Save again and reopen Sync if the files change.

Select a value mismatch and choose **Use schematic** to change the PCB copy, or **Use PCB** to change the schematic copy. **Skip** removes a choice. The preview includes choices hidden by search. Only unique, linked single-sheet components with matching footprint IDs and simple literal values are eligible. Review missing parts, net changes, ambiguous identities, and footprint changes in KiCad manually. Hierarchical designs are comparison only. Intentional board-only parts or net naming differences can appear in the table.

**Verify preview** runs KiCad ERC, DRC and schematic parity checks on temporary copies. It rejects new findings, changed net names or connectivity, and unexpected remaining differences. Existing findings can remain. Review the counts before **Save verified copy**. Choose a parent folder and open the new project in its own subfolder. It contains the same-name schematic, board, and available project, design rules and library tables. External libraries, local models and other assets are not copied. Check relative paths before using the copy. The original files remain unchanged.

## AI repair plan

Save both files. Open **Repairs** directly or choose **AI Review → Plan repairs** to carry your current provider settings into Repairs. This starts a new local scan. Earlier chat text is never treated as a repair. **AI Plan** becomes available when the scan finds eligible wire edits. Check specific candidates first, or leave everything unchecked to review all candidates. Each request supports up to 12.

Inspect the prompt for sensitive information. To work without a provider key in KiCad, click **Copy prompt**, paste it into your chosen AI chat, then paste its JSON reply into the planner and click **Check reply**. The clipboard contains the displayed circuit evidence. Alternatively, enter your provider model and key and confirm **Ask provider**. API charges may apply. No request is sent automatically.

Review each recommendation and explanation. The planner rejects unknown operations, stale requests, duplicated or missing candidates and malformed decisions. **Select recommendations** checks proposed items and clears held items in the reviewed selection. You can override the checklist. If all candidates are held, close the planner and review your original selections manually.

**Verify preview** runs KiCad checks on temporary copies. Review the actual wire changes before approving **Apply selected**. The original backup, verification and Undo workflow applies. AI suggestions never directly edit files. Complex edits outside the supported repair list still require manual engineering review.

## Windows beta troubleshooting

- **Missing action** — Restart KiCad 10 after applying the ZIP in Plugin and Content Manager. Check External Plugins in PCB Editor. Avoid duplicate manual and managed installations.
- **Partial scan** — Press F1 to check the CLI and matching schematic. Save both editors with the same base filename. Read Checks for the failed step.
- **Repair blocked** — Close Schematic Editor and reopen Repairs. Review file changes before retrying. Keep an independent backup. Do not bypass a file lock.
- **Upgrading from an older Copilot** — Legacy plaintext API keys are ignored. Open Copilot Settings and save preferences to rewrite its config without old keys. Rotate any exposed keys. New keys entered there last for this KiCad process only. Environment variables are optional.
- **Reporting a problem** — [Open an issue](https://github.com/tad12e/Agnet_kicad/issues/new/choose). Remove secrets, local paths and confidential designs. Include only a minimal shareable reproduction.
- **Uninstall** — Remove the plugin through the same manager used to install it. This leaves user preferences and repair backups in place.
