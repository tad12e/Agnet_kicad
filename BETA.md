# Design Inspector 1.7.1 · Windows beta

**Install** — Download kicad-ai-copilot-v1.7.1.zip from the release assets. Keep it zipped. In KiCad 10 open Plugin and Content Manager → Install from File, apply the changes and restart. Use PCB Editor → Tools → External Plugins → KiCad Design Inspector. Press F1 for setup help or F5 to scan.

**Try it** — Extract Orbit64-Repair-Lab.zip separately. Open its board and scan the saved design. Expect two ERC errors and two synchronization warnings. Compare with the sample HTML report. Preview both wire repairs. Save and close Schematic Editor before applying. Work on copies.

**Scope** — Windows and KiCad 10. macOS and Linux are unverified. Automatic wire edits are limited to eligible single-sheet cases. Sync exports a copy for supported value conflicts. Hardware performance and manufacturing readiness require human review. A clean second-machine install and live paid AI calls are unverified.

**Privacy** — Local inspection requires no account. Check design data before sharing it with an AI service or on GitHub. Copilot settings now keep new keys in process memory only. On upgrade, save Copilot settings again to clear old plaintext keys and rotate exposed credentials.

**Optional MCP** — The local stdio server requires a separate source installation. It can modify files directly. No public MCP endpoint is included. The local HTTP template demo has no authentication and must remain private.

[Usage and troubleshooting](https://github.com/tad12e/Agnet_kicad/blob/main/INSPECTOR.md) · [Report problems](https://github.com/tad12e/Agnet_kicad/issues/new/choose)
