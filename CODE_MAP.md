# CODE_MAP.md

AI-only navigation map (canonical). This file answers **where to look**, never **how to change**.
Rules, conventions, and guard rails live in `CLAUDE.md`. Methods live in `domain/*.md`.

## Runtime Path

```text
AI client → stdio → MCP-Server (Node/TS) → WebSocket :8964 → MCP (C# add-in) → Revit API
```

A feature usually spans **both sides of the bridge**: a tool definition in `MCP-Server/src/tools/*.ts` and a matching command in `MCP/Core/Commands/CommandExecutor.*.cs`. Touch both or neither.

## Module Map

| Path | Responsibility | Local rules |
|---|---|---|
| `MCP-Server/` | Node/TS MCP stdio server. Entry `src/index.ts`; WebSocket client to Revit `src/socket.ts`. | `CLAUDE.md` → Build Commands |
| `MCP-Server/src/tools/` | One file per workflow area (wall, room, sheet, dimension, clash, stair-compliance, smoke-exhaust, curtain-wall, dwg-column, mep, visualization, …). Registry + `MCP_PROFILE` filtering: `index.ts`. `exp-*-tools.ts` are experimental modules, listed and callable only with `REVIT_MCP_EXPERIMENTAL=1`. Tool-name → Revit-command bridge: `revit-tools.ts`. | snake_case tool names |
| `MCP/` | C# Revit add-in (namespace `RevitMCP`). Entry `Application.cs` (ribbon + IExternalApplication). Single `RevitMCP.csproj`, configs `Release.R22`–`R27`. | `CLAUDE.md` → Deployment Rules (forbidden files list) |
| `MCP/Core/` | Infrastructure: `SocketService.cs` (WebSocket server :8964), `ExternalEventManager.cs` (Revit UI-thread marshal), `CommandExecutor.cs` (dispatcher), `RevitCompatibility.cs` (cross-version ElementId). Standalone analyzers/executors: `ClashDetector`, `FloorSlopeAnalyzer`, `ExteriorWallOpeningChecker`, `OpeningCandidateScanner`, `DwgColumnExecutor`, `DwgBeamExecutor`, `CadBlockPlacementExecutor`, `CadLinkExecutor`. Camera manager: `CameraKeyPlanService*.cs`, `CameraManager*.cs`, `Camera*.cs` (UI panel in `MCP/UI/`). | Transactions + ExternalEvent mandatory |
| `MCP/Core/Grading/`, `MCP/Core/Walkthrough/`, `MCP/Core/PlanData/`, `MCP/Core/MaterialViewParam/` | Supporting logic for the experimental site-grading, walkthrough/glTF, PDF-plan-to-model and material/view tools. Their command handlers are in `MCP/Core/Commands/`. | `CLAUDE.md` → Experimental Tools and Fork Harvest |
| `MCP/UI/`, `MCP/Commands/` | Add-in windows and ribbon commands. Ribbon layout: `UI/RibbonBuilder.cs`; experimental panel: `UI/ExperimentalRibbon.cs`; settings: `UI/McpSettingsWindow.cs`; AI assistant pane: `UI/AgentPanelControl.cs`. | `CLAUDE.md` → Ribbon |
| `MCP/Telemetry/` | Optional OpenTelemetry export of agent and Revit activity, Revit 2025+. Revit 2022-2024 compile the no-op `RevitMcpTelemetry.NetFramework.cs`. | — |
| `MCP/Core/Commands/` | `CommandExecutor.{Workflow}.cs` partial classes, one per workflow area — mirrors `MCP-Server/src/tools/` naming. A few areas use a static `*Service.cs` instead (see Pairing Exceptions). | follow existing switch/dispatcher pattern |
| `domain/` | Shared BIM SOPs: regulations, formulas, review methods. **Method source of truth — beats skills and model memory.** Building codes: `domain/references/`. | bilingual; frontmatter per `domain/frontmatter-standard.md` |
| `.claude/skills/` | AI workflow orchestration (tool sequences). If a skill conflicts with a domain file, domain wins. | `domain/skill-authoring-standard.md` |
| `.claude/commands/` | Slash-command behavior. | English |
| `pyRevit_Tools/` | pyRevit extension (`MCP_Tools.extension`, `MCP_Schedules.tab`) — ribbon-side utilities, separate from the MCP bridge. | `pyRevit_Tools/README.md` |
| `scripts/` | Ops: `verify-qaqc.ps1` (QA gate; run under pwsh 7), `gen-tools-index.py` / `gen-skills-index.py` (regenerate `docs/BIM_MCP/reference/*-index.html`, QA checks them), `release-port.ps1` (port 8964), `git-hooks/`. The Roaming installers (`install-addon.ps1`, `setup.ps1` deploy stage) are deprecated in this fork — see `DEPRECATED-installers.md` for the replacement. | one primary installer only |
| `docs/` | Human docs + `DOCUMENT_AUDIENCE_INVENTORY.md` (canonical doc classification). | audience policy in inventory |
| `log/` | Append-only monthly AI change logs (`YYYY-MM.md`). | never rewrite history |
| `slides/`, `index.html` | Teaching / presentation material. Not runtime. | — |

## Pairing Exceptions

Where the `tools/*.ts` ↔ `CommandExecutor.*.cs` name pairing does not hold:

| Tools | TS side | C# side |
|---|---|---|
| `set_layout_boundary`, `auto_layout_sheets` | `base-tools.ts` (loaded in every profile) | `CommandExecutor.Layout.cs` |
| `rfa_*` (Family Editor) | `rfa-family-tools.ts` | `CommandExecutor.RfaFamily.cs`, `CommandExecutor.RfaFamily2.cs`, `CommandExecutor.RfaFamily3.cs` — act on the active `.rfa` document only, refuse a project document |
| experimental `rfa_*` | `exp-rfa-family-tools.ts` | `CommandExecutor.RfaFamily4.cs` to `RfaFamily15.cs`, shared helpers in `RfaFamilyShared.cs` |
| `update_area_formulas`, `update_area_cut_lines`, `check_area_calculation` | `area-formula-tools.ts` | handlers in `Commands/CommandExecutor.Area*.cs`; the geometry and planning logic is in `MCP/Core/Area*.cs` |
| `copy_link_display_settings` | `link-display-copy.ts` | `MCP/Core/LinkDisplayCopyService.cs`, `LinkDisplayCopyJobs.cs`; window in `MCP/UI/LinkDisplayCopyWindow.cs` |
| `audit_room_egress`, `generate_egress_sheet_note` | `egress-audit-tools.ts` | `Commands/EgressAuditService.cs`, `EgressSheetNoteService.cs` — static services called straight from `CommandExecutor.cs`, not partial classes |
| DWG / CAD / clash tools | `dwg-*-tools.ts`, `cad-*-tools.ts`, `clash-tools.ts` | standalone classes in `MCP/Core/` (`DwgBeamExecutor.cs`, `CadLinkExecutor.cs`, `ClashDetector.cs`, …), called from `CommandExecutor.cs`; grid-from-DWG is the exception, in `Commands/CommandExecutor.GridFromDwg.cs` |
| camera tools | `camera-manager-tools.ts` | split: handlers in `Commands/CommandExecutor.CameraManager.cs`, which call services in `MCP/Core/CameraKeyPlanService*.cs` / `CameraManager*.cs` — read both |

Not exhaustive: when the name pair is missing, search the tool name in `MCP/Core/CommandExecutor.cs` (the dispatcher switch) to find its handler.

## Navigation Principles

1. Classify the request by workflow area first, then enter via the matching `tools/*.ts` ↔ `CommandExecutor.*.cs` pair.
2. Read the module-local rules referenced above before editing; read the matching `domain/*.md` before computing anything regulatory.
3. Find symbols by definition/reference, not blind text search — `createInvoice`-style grep hits mocks, docs, and dead code.
4. Keep this map current: adding, moving, or retiring a module updates this file in the same change.
