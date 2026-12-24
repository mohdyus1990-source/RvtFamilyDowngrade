# RvtFamilyDowngrade 0.2.2 - response to the release review of 24 Dec 2026

Branch `v0.2.2`. `main` is not changed. Nothing is released. The hold is accepted: all five blockers were real.

## What the review found that mattered most

Tightening the volume tolerance (blocker 4) turned OS2 MCP from WARNING to FAIL. The earlier WARNING was a false
result: the STANDARD type was 5 % short on volume (0.012025 against 0.012655 ft3) and the 0.001 ft3 floor hid
it. Root cause, now fixed: three locks of the original sit on faces that Join / Cut Geometry removes (two faces
of the void itself, and the uncut curved front of the body). After the join those faces do not exist, so the
locks were dropped and one solid stopped following the body.

## Blockers

| # | Finding | Fix | Regression test |
|---|---|---|---|
| 1 | Unreadable data counted as verified | Sizes a shape needs (round: radius; rectangular, oval: width and height) must be readable and positive on both sides, else NOT CHECKED. Unreadable parameter values and geometry are recorded and reported, not dropped. Missing overall size with volume present is NOT CHECKED. PASS needs every expected type and every connector-in-type verified. Roll of non-round connectors compared (`xdir`) | 12 cases prefixed `1` in `tests/test_verdict.py` |
| 2 | Template-host skip hid driving and EQ loss | Host ids exported. The constraint is rebuilt on the host block of the older template. If its face is not found: label or EQ is NOT CHECKED, plain lock is a counted loss (WARNING). Nothing is skipped silently | case prefixed `2` |
| 3 | Renamed parameter could bind the wrong property | One source-name map (`Builder.param`) used for labels, element links and formulas. A built-in that only shares the name is never returned. Formula text is rewritten, whole names only, longest first. Driving severity uses the source name | 2 cases prefixed `3` |
| 4 | Split allowance and volume floor | Group sizes replaced by membership: the builder records the rebuilt element ids of each original group, and the rebuilt family must hold exactly those groups. Sizes alone with unknown membership is NOT CHECKED. Volume tolerance now 0.2 % with a floor of 0.00001 ft3 | 5 cases prefixed `4` |
| 5 | Repair could delete a driver | Only plain locks are candidates. Each deletion is tried in a rolled-back group and refused if Revit would delete a protected element with it. The whole repair is one group: if every type does not switch, it is undone and the type is reported as refused. A labelled or EQ dimension is never removed | `tests/test_repair.py`, 7 cases |

## Design questions

| Topic | Done | Not done |
|---|---|---|
| Automatic dimension retry | Delete result is checked; counts only change when the delete succeeded; a shortfall after a retry is NOT CHECKED; unrestored automatic dimensions are a WARNING with a count | Injected-failure test in Revit |
| Automatic detection | Needs a lock state read as unlocked, and one end on a reference line or profile curve | - |
| Late planes | A late plane that is not created is FAIL | Sketch hosted on an unnamed plane: not tested |
| Arc locks | An edge-on view is excluded, not penalised | - |
| Helper disk | Still WARNING | Connection and movement test in a project |
| Save path | Document registered before SaveAs | Save failure, reopen failure, second rebuild: not tested |

## New in this round, beyond the review

- Locks on curved faces are exported and rebuilt (radius, axis, point).
- Constraints whose face is removed by the join are made before the join. Which ones is found by joining inside
  a rolled-back group. Constraints lost at the join are counted (NOT CHECKED if any).

## Evidence

Offline: `tests/test_verdict.py` 101 of 101, `tests/test_repair.py` 12 of 12.

Live, 24 Dec, export Revit 2026.4 with this code, rebuild Revit 2024.3, in memory, nothing saved:

| Family | Result | Types | Connectors | Join/cut membership | Locks removed by repair |
|---|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | match | 0 |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | match | 0 |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | match | 0 |
| Standard AT12 | WARNING | 1 of 1 | none | match, 2 forms split in their own group | 0 |
| new se logo (nested) | WARNING, was PASS | 1 of 1 | none | none | 1 plain lock to the host face |

Constraints not rebuilt, per family (this run): MCP 1 lock (to model text, which is not rebuilt); Controller 1 and
PSU 1 (lock to a face inside a nested family); AT12 2 (face not found). The figure of 6 for MCP in the first
brief was from an older run and is withdrawn.

## Still open before release

1. Save through the Rebuild button, twice, reopen, compare reports. Not run.
2. Per-driver flex test on both versions. Not built. The saved types are all that is compared.
3. Pipe, duct and rectangular connectors, and connection in a project. Not tested. Roll comparison is
   covered offline only.
4. Blocker 2 and 3 fixes have no live fixture: no test family has a labelled dimension to the template host, or
   a link to a renamed parameter.
5. Target versions other than 2024.3 are untested.
6. Result window, synthetic fixture families with planted defects: not built.
