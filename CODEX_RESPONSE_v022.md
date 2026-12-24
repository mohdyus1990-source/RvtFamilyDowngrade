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

---

# Response to the independent re-review of 24 Dec 2026 (second)

The hold is accepted. All three blocking findings and the consistency gap were reproduced from the description
and are fixed below. Each probe is now a regression test.

| Finding | Fix | Regression |
|---|---|---|
| 1a Rebuilt read errors only seen while visiting source values | Both `unread_params` lists are reported on their own, for every type, before any value is compared. An unidentified name (`?`) is reported too | `tests/test_verdict.py`, cases prefixed `5` (empty source text, unidentified error, unset numeric) |
| 1b Partial tessellation kept as a full box | An edge that cannot be read counts in `geom_unread`, so the type is NOT CHECKED | case `5 an edge of the geometry unreadable` |
| 1c Earlier exports had no read-error fields | Fingerprint schema is now 3. A schema 2 package is NOT CHECKED with "export again"; an established defect in it is still FAIL | cases `5 package measured without read-error records`, `5 schema 2 with a real defect` |
| 2a Retry discarded the ids it deleted | `_drop_autos` checks every id Revit returns; anything other than the automatic dimensions rolls the deletion back | `tests/test_repair.py`, two `retry:` cases, real helper |
| 2b A label whose references threw was never registered | `_record` registers the id and driver status first; references are optional. If even the id cannot be read, the count is reported (NOT CHECKED) and the repair removes nothing | two `register:` cases |
| 2c Cascade counted one removal | Every plain lock in the returned deletion set is counted | case `a plain lock that takes another plain lock with it` |
| 2d No check of survivors | `audit` runs after the constraint rebuild and after the repair: a driver or EQ that no longer exists is FAIL, a plain lock is a counted loss | two `audit:` cases |
| Tests substituted the deletion helper | `tests/test_repair.py` now runs the production `_delete_checked`, `_drop_autos`, `audit` and `_record` against a fake document | whole file |
| 3a Quoted text rewritten in formulas | Text inside double quotes is copied unchanged | `formula:` cases, including `size_lookup` |
| 3b Connector size fallback used the original name | The generated formula uses the rebuilt parameter's own name | not covered offline; needs a pipe family |
| 4 Package groups not checked against the measured original | The builder records the source ids of each group; they must equal the measured `combo_sets` of the original, else FAIL. Without that record: NOT CHECKED | cases prefixed `6` |

Also: `ensure_db_names` can no longer shadow a Python built-in.

## Evidence

Offline: `tests/test_verdict.py` 111 of 111, `tests/test_repair.py` 24 of 24.

Live, schema 3 export from Revit 2026.4, rebuilt in Revit 2024.3, in memory, nothing saved:

| Family | Result | Types | Connectors | Locks not rebuilt or lost |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | 1 |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | 1 |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | 1 |
| Standard AT12 | WARNING | 1 of 1 | none | 3 |

AT12 went from 2 to 3: the new audit found one plain lock that was made and then deleted by Revit in a later
step. It was unreported before.

## Not closed by this round

- 3b has no live fixture. No renamed parameter is linked to a connector in the test families.
- Save through the button, twice, with reopen: not run. The result window's buttons: not clicked.
- Per-driver flex test, project connection test, labelled-host fixture, other target versions: not done.

---

# Response to the independent review of 24 Dec 2026 (third)

The hold is accepted. The three blockers and both coverage gaps are fixed. Offline: `tests/test_verdict.py` 119 of
119, `tests/test_repair.py` 30 of 30. The four test families were then re-run in Revit 2024.3 with this code (in memory, schema 3 export): all four
WARNING, same counts as before. That run exercises the code paths but none of these defects occurs in those
families, so the last column says whether the specific case has been seen live.

| Finding | Fix | Regression | Case seen live |
|---|---|---|---|
| 1 A loss found before the join was dropped from the final report | Losses are kept on the builder, one per rebuilt id (`loss_log`), and written into every report passed to `audit`, once per report. Success counts are reduced by each loss | The reviewer's test, plus an EQ case and a plain-lock case, in `tests/test_repair.py` | no |
| 2 Connector fallback reused another parameter's formula | `size_formula_matches`: the exported formula must be exactly this parameter times or divided by two, name matched as written. Otherwise a dedicated parameter and formula are generated | three `connector link:` cases against the production function | no (no pipe family) |
| 3 Formula comparison ignored spaces in quoted text and names | `norm_formula` drops spacing around operators only; quoted text and spaces inside a name are kept | cases prefixed `8` | no |
| Gap: schema 3 type without read-error fields, or a newer schema | Each measured type must carry `unread_params` and `geom_unread`; a schema newer than this build is NOT CHECKED | cases prefixed `9` | no |
| Gap: unset in the original, value after rebuild | Compared in both directions: FAIL for a driver, WARNING otherwise | two cases prefixed `9` | yes: PSU, built-in "Feed Through Lugs" is -1 from the older template, unset in the original (WARNING) |

## The other report in the local test folder

The reviewer found a report for a family that is not one of the four test families. It is a private project
family and is deliberately kept out of this repository, so it is not discussed here. It does show two things
about the tool: the Export and Rebuild buttons, the save and the report have now run end to end once, and the
result for that family is FAIL. The causes (labelled dimensions inside a revolve profile, EQ dimensions on a
reference kind the exporter does not classify) are the next work item, to be reproduced on a public fixture.
