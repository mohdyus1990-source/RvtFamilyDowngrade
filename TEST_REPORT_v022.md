# Test report - v0.2.2 (in progress)

## What was run

| Test | Where | Result |
|---|---|---|
| `python tests/test_verdict.py` - 63 planted defects + 7 overall-result cases | Offline, no Revit | 70 of 70 correct |
| `py_compile` on every module | Offline | OK |

Planted defects and the severity each one got are printed by the test (wrong or missing connector, connector
moved / flipped / wrong system / flow / shape, missing parameter, changed GUID, lost formula, lost link, lost
driving dimension, lost lock, wrong or moved nested type, missing type, type that does not flex, legacy package,
no types tested).

## What was NOT run

- **Nothing in this version has run inside Revit yet.** Revit was not reachable in this session.
- The new measurements (connector direction, shape, system, flow; nested instance transforms; parameter facts)
  are unverified against the real API. `RBS_PIPE_FLOW_DIRECTION_PARAM` / `RBS_DUCT_FLOW_DIRECTION_PARAM` on a
  family connector is an assumption to confirm.
- The four manufacturer families have not been rebuilt with 0.2.2.
- No real fixture families with planted defects (only the logic was tested with made-up measurements).
- Revit 2023 target: never tested by this project. Revit 2024 target: tested up to 0.2.1 only.
- Flex test, connection test and the result window do not exist yet. No screenshots.

## Review fixes (Codex, 22 Dec)

| Gap | Fix | Tests |
|---|---|---|
| Unreadable connector flow or position escaped the verdict | Unread in the original = NOT CHECKED; unread after the rebuild = FAIL; such a connector is not counted as verified. Flow is expected only on pipe and duct connectors. | 5 |
| Missing value for an existing parameter skipped silently | FAIL for a driving parameter, WARNING otherwise (also text values); NOT CHECKED if parameters could not be read | 4 |
| A single wrongly named type accepted by fallback | Fallback removed, except for a source family with no named type | 2 |
| A crashed check hid recorded rebuild failures behind NOT CHECKED | Recorded failures are always applied: FAIL wins | 2 |

## First live run - 23 Dec 2026 (Revit 2026.4 export, Revit 2024.3 rebuild, in memory, nothing saved)

Four manufacturer families (BIMobject). Export: no errors. All new measurements were readable
(connector position / direction / shape / system, nested transforms, parameter facts). Flow direction is still
unconfirmed: these families have no pipe or duct connectors.

Bug found and fixed: `flex_repair` crashed on a sort (`'<' not supported between 'bool' and 'str'`).

| Family | 0.2.1 said | 0.2.2 says | Critical differences found |
|---|---|---|---|
| OS2 30,60,90A PSU | WARN | FAIL | 60A and 90A types: geometry grows to one side (0.33 / 0.98 ft off the origin), logo and both connectors do not follow; conduit connector at the origin in every type, original is offset; 2 driving dimensions (SlotOnDepth) removed; shared parameter "Voltage" not created |
| OS2 Controller | WARN | FAIL | shared parameter "Voltage" not created (name taken by a built-in parameter of the 2024 template) |
| OS2 MCP | FAIL | FAIL | STANDARD type volume 0.0127 -> 0.0117 ft3; 3 driving dimensions removed (NominalWidth, TextOffset, MCPBody); "Voltage" |
| Standard AT12 | WARN | FAIL | shared parameter "Voltage" not created |

So 0.2.1 passed three families that have real defects. None of the four is usable as rebuilt yet.
Not run yet: saved-file check through the button, Revit 2023, fixtures, flex test, connection test, result window.

## Fix round - 23 Dec 2026 (Revit 2024.3, in memory, nothing saved)

Root causes found on the four families and fixed:

| Defect | Cause | Fix |
|---|---|---|
| Body grows to one side | Equal (EQ) dimensions were never rebuilt | EQ dimensions rebuilt; a lost one is FAIL |
| Driving dimension blocks type change (SlotOnDepth) | Dimension to a reference line was made in a view that looks along the line | Such views are a last resort; the original dimension's plane is preferred |
| Voids rebuilt but cutting nothing; joins lost | Join / Cut Geometry was never exported or rebuilt (hidden by the 1 % volume tolerance) | Exported and rebuilt with `CombineElements`; group count compared, mismatch is FAIL |
| Connector at the wrong point | Revit centres a connector on its face; faces were uncut; some originals are hosted elsewhere | Faces found in joined geometry; if Revit's point is wrong, a hidden disk at the exact point, locked to the face |
| Shared `Voltage` not created | Revit 2024 has a built-in parameter with that name | Created as `Voltage (family)` with the same GUID (WARNING); built-ins matched by internal id |
| Nested logo off in height | Lock to a face of cut geometry was not exported | Faces of joined geometry exported as face references |
| Crash in the type-switch repair; later locks failing | Sort bug; a rolled-back sub-transaction broke later references | Fixed |

Result of the last run (join/cut groups typed in by hand for three packages, because Revit 2026 was closed;
a real re-export is still needed):

| Family | Result | Left |
|---|---|---|
| OS2 Controller | WARNING | review items only |
| OS2 30,60,90A PSU | FAIL | 90A type only: conduit connector 0.28 ft from the original point on the same face (Revit 2024 picks a different point on that face) |
| OS2 MCP | FAIL | STANDARD type refused by Revit (profile dimensions inside sketches cannot be rebuilt in 2024); the other two types match |
| Standard AT12 | NOT CHECKED | needs the re-export |

Offline logic tests: 76 of 76.

## Second fix round - 23 Dec 2026 (Revit 2024.3, in memory, nothing saved)

Both remaining FAILs had one root cause: the rebuild did not reproduce how the original holds its profile
curves and reference lines.

| Defect | Cause | Fix |
|---|---|---|
| OS2 MCP: STANDARD type refused | Revit tied free ends of reference lines to the plane that `TextOffset` moves (automatic sketch dimensions). Moving the plane then pulled locked geometry. The original has its own automatic dimensions there, to other references | The original's automatic sketch dimensions are rebuilt as ordinary unlocked dimensions, so those ends are already taken. Unnamed planes moved by a parameter are made after the other locks |
| OS2 MCP: body did not follow `MCPBody` | The lock between the curved body profile and its reference arc was skipped (only straight profile lines were handled, through the side face) | Locks and dimensions on profile curves are made on the curve itself, as in the original. Works outside sketch mode in 2024. Side-face lock is the fallback |
| Arc lock made but not holding | Made in a view that sees the arc edge-on | Arcs are aligned only in a view that looks straight at their plane |
| OS2 PSU 90A: conduit connector moved | Same cause: the cut top face was rebuilt with side-face locks, so its shape differed in the 90A type | Fixed by the direct profile locks |

Result (same hand-typed join/cut groups; real re-export from Revit 2026 still needed):

| Family | Result | Types | Connectors | Locks removed by repair |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | 0 |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | 0 |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | 0 |
| Standard AT12 | NOT CHECKED | 1 of 1 | - | needs the re-export |

Open: 6 locks in OS2 MCP end on an element kind the exporter does not classify yet (WARNING).
Offline logic tests: 76 of 76.

## Run on a real export - 24 Dec 2026 (export Revit 2026.4, rebuild Revit 2024.3, in memory)

All four families exported with the final exporter and rebuilt. No hand-typed data.

| Family | Result | Types | Connectors | Join/cut groups |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | 3 of 3 |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | 1 of 1 |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | 1 of 1 |
| Standard AT12 | WARNING | 1 of 1 | none | 17 of 17 |

Checker fix: a form split into one form per profile loop made a join/cut group larger and gave a false FAIL on
AT12. The split count is now recorded and only that exact difference is accepted (WARNING).
Offline logic tests: 79 of 79.

## After the release review - 24 Dec 2026

See `CODEX_RESPONSE_v022.md`. With the volume tolerance tightened, OS2 MCP first came out FAIL (STANDARD type 5 %
short): three locks sat on faces that the join removes. Fixed by making those locks before the join.
All four families: WARNING, all types and connectors verified, join/cut membership matches, no lock removed by
repair in a root family. Offline: 101 of 101 and 12 of 12.

## After the fourth review - 24 Dec 2026 (export Revit 2026.4, rebuild Revit 2024.3, in memory, nothing saved)

Offline: `tests/test_verdict.py` 128 of 128, `tests/test_repair.py` 44 of 44, `tests/test_binding.py` 56 of 56.

All five packages were exported again (the export now records face area and array members) and rebuilt.

| Family | Result | Types | Connectors | Locks not rebuilt or lost | Stand-ins kept / left out |
|---|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | 1 | 14 / 5 |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | 1 | 6 / 2 |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | 1 | 17 / 8 |
| Standard AT12 | WARNING | 1 of 1 | none | 2 | none |
| private family, 5 parts | FAIL | 1 of 1 each | 2 of 2 on two parts | 10 on one part, 1 on another | none |

The private family fails on one part only: an array driven by a parameter. Not run in this round: the buttons,
a save, a reopen, a second run on the same package, Revit 2023, a project connection test, a flex of single
parameters.

## After the fifth review - 24 Dec 2026 (export Revit 2026.4, rebuild Revit 2024.3, in memory, nothing saved)

Offline: `tests/test_verdict.py` 128 of 128, `tests/test_repair.py` 45 of 45, `tests/test_binding.py` 89 of 89.

| Family | Result | Types | Connectors | Note |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | built without stand-ins |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | built without stand-ins |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | first build needed a lock removed and came out 12 to 13 % too large; rebuilt with stand-ins |
| Standard AT12 | WARNING | 1 of 1 | none | |
| private family, 5 parts | FAIL | 1 of 1 each | 2 of 2 on two parts | driven array FAIL; stock flange NOT CHECKED (locks bound by position) |

Not run: the buttons, a save, a reopen, a second run on the same package, Revit 2023, a project connection
test, a flex of single parameters.

## After the sixth review - 24 Dec 2026 (export Revit 2026.4, rebuild Revit 2024.3, in memory, nothing saved)

Offline: `tests/test_verdict.py` 128 of 128, `tests/test_repair.py` 45 of 45, `tests/test_binding.py` 117 of 117.
Live results are unchanged from the fifth review: four manufacturer families WARNING with every type and
connector checked, the private family FAIL on its driven array with the stock flange NOT CHECKED. OS2 MCP was
built twice; the selector kept the build with stand-ins (FAIL without, WARNING with).
