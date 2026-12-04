# tests

Two harnesses covering the parts of the add-in whose failure modes are silent — where the
code appears to work and produces a plausible wrong answer rather than an error.

They are plain console executables, not a unit-test framework. Exit code `0` means every
check passed; non-zero means at least one failed, so they drop into a script without a
runner. Each prints what it expected next to what it got, so a failure says which case
broke rather than just that something did.

## Running them

Build the add-in first — `MCP/bin/` is gitignored, so a fresh clone has none:

```powershell
cd MCP
dotnet build -c Release.R23 RevitMCP.csproj
```

Then:

```powershell
dotnet run -c Release --project tests\RevitMCP.Tests.SocketOrigin
```

To test another Revit year, pass the matching configuration:

```powershell
dotnet build -c Release tests\RevitMCP.Tests.SocketOrigin -p:RevitTestConfiguration=Release.R24
```

The Revit install is found by probing the usual `C:\Program Files\Autodesk\Revit <year>`
directories. Set `REVIT_TEST_DIR` to override.

**These cannot run in CI.** The repo's workflows are `ubuntu-latest`; these need .NET
Framework 4.8 and a local Revit install for `RevitAPI.dll`. Run them on a development
machine.

## RevitMCP.Tests.SocketOrigin

Starts the real `SocketService` from the built add-in and performs two raw RFC 6455
handshakes against it — one without an `Origin` header (what the Node bridge sends) and one
with (what a browser sends).

The expected results are `101` and `403`. Before the Origin check existed both returned
`101`, meaning any page open in the user's browser could connect to the add-in and issue
commands against the model being edited.

It listens on port **18964**, not the production 8964: it starts a real listener, and using
the live port would collide with a running add-in and pull its port-conflict handling —
including the process-kill path — into a test run. `ExclusiveLock` is disabled so the two
handshakes are independent; with the lock on, the second would fail with `409` for a reason
unrelated to what is being tested.

## RevitMCP.Tests.AreaFormulaNumbering

Covers the pure geometry and numbering logic behind `create_floor_area_formula`,
`renumber_parking_spaces` and `create_sequence_numbers`: polygon simplification (duplicate
and collinear vertex removal), shoelace area, rectangle/triangle classification, formula
term formatting and rounding, the skip-4 number sequence, letter labels, parking category
keyword matching, and the shared top-down/left-to-right ordering plus start-element rotation.

These are internal statics taking plain values, reached by reflection. Everything needing a
live `Document` -- boundary extraction from Revit, TextNote creation, parameter writes -- is
**not** covered here and the harness says so rather than implying it is.

53 checks. Six mutation probes were run against it on 2026-09-07 (disable collinear removal,
drop the right-angle triangle preference, switch to banker's rounding, make skip-4 test only
the units digit, accept a missing start element, chain row grouping off the previous point);
all six turned the suite red. A suite that has never been made to fail is not evidence.

## RevitMCP.Tests.PickTools

Covers the pure decision logic behind `pick_points` and `pick_elements`: the `count` and
`mode` argument rules, which view types can host a picked point (3D only with a work plane;
schedules and browsers never), how a pick session is summarised (`complete` / `partial` /
`cancelled`, where ESC is the normal way to end an open-ended point pick), feet-to-mm
rounding, and `OST_`/English category-name parsing.

The interactive part -- `Selection.PickPoint` / `PickObject(s)` waiting on the user inside
Revit, the category filter during a live pick, bringing the Revit window to the front -- is
**not** covered here and can only be checked by hand in Revit.

41 checks. Four mutation probes were run on 2026-12-04 (report a partial session as
complete, accept `count` 0, allow 3D without a work plane, drop the numeric-string guard in
category parsing). The first three turned the suite red; the fourth survived because the
guard was dead code -- the `OST_` prefix already stops numeric strings from parsing -- so the
guard was removed rather than kept untested.

The tool schemas, the 300 s Node-side timeout and the per-profile registration are covered
on the TypeScript side: `npm --prefix MCP-Server run build`, then
`npm --prefix MCP-Server run test:pick-tools-contract`.

## RevitMCP.Tests.WallOutline

Covers the pure geometry behind `create_wall_outline_area` (繞牆面積): the
`boundaryLocation` argument (`center` / `core` / `exterior`, `finish` rejected), loop
orientation, where probe points land beyond a wall edge (outside of the loop, perpendicular,
1 or 3 stations), and the per-edge outward offset that turns a wall-centre loop into an
exterior-face loop -- including a CW input, collinear walls of equal and of different
thickness (the latter must produce a jog), and an L shape's concave corner.

What needs a live model is **not** covered: placing temporary rooms, deciding interior vs
exterior walls from whether a probe room encloses, the rollback, and writing area boundary
lines / Areas / tags. Those are checked by hand in an Area Plan in Revit.

It also covers where each outline edge must move once Revit's room boundary is measured
against the wall's own centre plane (`OutlineEdgeShiftMm`) and where a compound wall's core
centre sits (`CoreCenterFromExteriorFaceMm`). Two whole-loop cases: the live TEST.rvt run on
2026-12-04 (boundary at the wall centre, 9500 x 8100, center 76.95 / exterior 80.51 m2,
checked against the walls' bounding boxes), and a hypothetical loop returned on the walls'
exterior faces. The tool measures each edge against the wall's two side faces rather than
trusting where Revit puts the room boundary. That is defensive: an earlier 2026-12-04 report
that the boundary followed the location-line parameter was a misdiagnosis, never reproduced.

41 checks. Five mutation probes were run on 2026-12-04 (flip the probe normal, drop the jog
point for parallel neighbouring edges, make the orientation test always false, ignore where
the boundary actually sits, put the core centre on the core's far face); all five turned the
suite red.

The tool schema, the dry-run default, the annotations and the 300 s Node-side timeout are
covered on the TypeScript side: `npm --prefix MCP-Server run build`, then
`npm --prefix MCP-Server run test:wall-outline-contract`.

## Adding to these

The add-in is referenced with `Private=false`, so it is never copied next to the harness and
a rebuilt `MCP/` is picked up without rebuilding the test. `tests/Directory.Build.props`
bakes the resolved path in as assembly metadata for the `AssemblyResolve` hook in
`tests/Shared/RevitAssemblies.cs`, which is linked into every harness project.

Anything reachable without a live `Document` belongs here. Anything needing an open model
does not — say so in the output rather than pretending it was covered.
