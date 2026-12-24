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

---

# Response to the release-candidate review of 24 Dec 2026 (fourth)

The hold is accepted. All seven findings were reproduced from the description and are fixed. Offline:
`tests/test_verdict.py` 128 of 128, `tests/test_repair.py` 44 of 44, and a new `tests/test_binding.py` 56 of 56
that holds the reviewer's probes against the production functions. Then all five packages were exported again
from Revit 2026.4 (the export now records face area and array members) and rebuilt in Revit 2024.3, in memory.

| Finding | Fix | Regression | Seen live |
|---|---|---|---|
| C A partial circle could pass with one radius label | `circle_cover`: the rebuilt arcs must lie on the exported circle (centre, radius, plane), join end to end, not overlap and add up to one full turn; or be one unbound circle. `_radial` makes the labels only then, inside one `TransactionGroup` that is rolled back unless every dimension exists at the end. A curve that cannot be read is counted (`_pool`), not skipped: the result is "not confirmed" (NOT CHECKED) and, because the label is then not made, also a lost driver (FAIL) | ten `circle:` cases and six `radius label:` cases: second half unreadable, same half twice, one half, midpoint unreadable, second dimension refused. In each nothing is left behind | yes: the radius labels on the stock flange are still rebuilt (no lost driver); the failure cases only offline |
| B A reversed path selected the opposite end | `end_index`: the end is found by position on the rebuilt curve, never by reusing the index; a closed or unmatched end gives no reference. Owners are mapped, not searched: a curve with a form is looked up only in that sketch of that form; a model line is looked up in the sweeps whose exported picked path is that line, in package order, and by its own id among the free lines. Every proven owner gets the constraint (`_twins`), because the original line moved all of them. Only with no owner recorded is there a search by position, and then two candidates mean no binding and NOT CHECKED | `end:` and `path:` cases: both directions, two coincident sweeps in both map orders, a coincident free line, no owner recorded | partly: path locks on the flange give the same result as before. No test family has a line with two owners, so `_twins` on a path has not run live |
| E The array shortcut hid unrelated lost constraints | `same_array`: a constraint is counted with the array only when every reference is a recorded member of one and the same array, and never when it is labelled. The exporter writes `array_info` per array: `fixed`, `driven` or `unread`, and the member ids. `array_states` keeps the three apart; unread or missing is NOT CHECKED, and an older package's unreadable label is no longer turned into an invented driver | `array:` and `array state:` cases, including the reviewer's Width and EQ cases through production `rebuild` | yes: the chain's 3 member constraints are all proven members; its array is `driven` |
| Nested FAIL propagation | Kept. The window and report name the child and the reason | existing cases | yes |
| D Whole reference lines still qualified for stand-ins | `_is_auto` needs a confirmed end 0 or 1. Each stand-in is made behind a guard: every reference-line end, free-line end, reference plane, sketch curve of every form and connector origin is read before and after (`positions`, `moved`); if anything moved, the transaction is rolled back and the dimension is left out and reported | `not automatic: the whole reference line`, three `stand-in:` cases | yes, and it mattered: see below |
| A Ambiguous formula tokens | One reader, `formula_tokens`, is used for dependencies and for renaming. A number is a literal and the word after it its unit; a name that contains an operator or is only a number matches only in brackets (as Revit writes it); an inch mark after a digit does not open quoted text. Text that spells an operator-bearing name without brackets, and an order that cannot be worked out, are reported (WARNING) instead of silently taking the first item | nine `formula:` cases, including the name `2` and `Gross-Net` | flange: no value differs after the rebuild. The ambiguous cases only offline |
| Coincident faces | `_strict_face`: a face of a joined solid is searched only in the members of its own join group (`_combo_forms`), and all faces at that place are collected. With more than one, the exported area decides; if it cannot, nothing is bound and the result is NOT CHECKED, in either iteration order. After the join, `attached` reads back each constraint made before it: a face at a different place is NOT CHECKED | five `face:` cases, both orders | yes: see below |
| Count after a loss before the join | The pass before the join hands over what it made before any audit (`pre_raw`); the final audit takes each loss off once | the reviewer's case: two labels, one lost, one counted | no |

## What the live run showed that the offline tests could not

1. **The stand-in guard fired.** Adding some of the stand-in dimensions did move geometry, on confirmed
   reference-line ends, not only on whole lines:

   | Family | Stand-ins kept | Left out because something moved | What moved | Largest move |
   |---|---|---|---|---|
   | OS2 30,60,90A PSU | 6 | 2 | reference lines | 1.0 mm |
   | OS2 Controller | 14 | 5 | reference lines, sketch curves, a connector | 16.0 mm |
   | OS2 MCP | 17 | 8 | reference lines, sketch curves | 7.6 mm |

   Before this round those dimensions were made. The earlier results still compared clean, so the comparison
   of saved types did not show it; I do not know whether those moves were later undone by the type switch or
   stayed inside the tolerances. With the guard nothing moves, every type still switches, and all counts are
   unchanged. Each family carries a WARNING line for the dimensions left out.
2. **A lock on a face that the join removes cannot be read back.** One lock on OS2 MCP is made before the join
   on a face that the join takes away (second review). After the join the reference has no geometry, so
   `attached` cannot confirm what it holds. That is now stated: WARNING for a plain lock, NOT CHECKED for a
   label or EQ. The only evidence that it works is that the three types still match.
3. **A lock on a full circle has two owners.** Two parts of the private family lock a profile circle to something. The rebuilt
   circle is two half arcs. The first version of the uniqueness rule refused these (NOT CHECKED on two
   families); the rule now accepts them only when `circle_cover` proves the halves are the whole circle, and
   both halves get the lock.

Results, export Revit 2026.4, rebuild Revit 2024.3, in memory, nothing saved:

| Family | Result | Types | Connectors | Locks not rebuilt or lost |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | 1 |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | 1 |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | 1 |
| Standard AT12 | WARNING | 1 of 1 | none | 2 |
| private family, 5 parts | FAIL | 1 of 1 each | 2 of 2 on two parts | one part FAIL: driven array; four parts WARNING |

## Where I did less than the review asked

- **Unreadable circle: FAIL as well as NOT CHECKED.** The review asks for NOT CHECKED. Because the label is not
  made in that case, the driver is in fact missing from the rebuilt family, so the report also says FAIL.
- **Flex of radius and locating driver, before and after reopening:** not built. Only the saved types are
  switched and compared. This stays the main open item.
- **Stand-in guard:** compares points (lines, planes, sketch curves, connectors), not volume and bounds, and
  runs at creation, not again after each later step.
- **Faces:** the second discriminator is area only. A constraint made before the join is matched against the
  area of the joined face from the export, which can differ; then it is not bound and is reported.
- **Formula reader:** written from how Revit prints formulas, not checked against Revit's own parser.
- **No public fixture yet** for lookup dependencies, reversed paths, split circles, revolved bodies and arrays.
  The probes are unit tests with fake geometry.
- **Buttons, second save, reopen, project connection test, Revit 2023:** not run in this round.

---

# Response to the fifth independent review of 24 Dec 2026

The hold is accepted. The four blockers and the three decisions are implemented as the review states them. The
reviewer's four checks are in `tests/test_binding.py` and pass, with 29 more around them, including checks of the
final severity through production `rebuild` and `verdict`. Offline: 128, 45 and 89, none wrong. All five
packages were exported again from Revit 2026.4 (the export now records the identity of a picked path) and
rebuilt in Revit 2024.3, in memory.

| Finding | Fix | Regression |
|---|---|---|
| 1 A full-circle lock could cover one half | `_checked_targets`: every reference to a full circle needs `circle_cover`, also with one candidate. An unreadable curve in that sketch is reported. The constraint and its copies on the other curves are made in one `TransactionGroup` and undone unless all exist (`_direct_sketch`) | reviewer's check 1; `ordinary circle lock: one readable half`; three `severity: lock on a circle` cases (2 locks PASS, unreadable half NOT CHECKED with no lock, one half WARNING with no lock) |
| 2 Matching sweep geometry did not prove ownership | The exporter writes `path_src`: the id of each sweep's own path element. `_sketch_targets` works in three steps that are never mixed: by identity (proven), by descent (the package holds a sweep picked at that place: not proven), by position (not proven, and only if it is the only curve there). Each expected owner must give exactly one curve; if one gives none or several the whole reference fails and no other curve at that place is used. Any binding that is not by identity is NOT CHECKED. A path's own element is no longer also rebuilt as a free line | reviewer's checks 2 and 3; `path:` cases; six `severity:` cases: identity PASS, two sweeps at one place NOT CHECKED, one path missing FAIL, a stranger at the same place not used, a line twice in one path FAIL, second dimension refused undoes the first |
| 3 Post-join check accepted missing or substituted references | `attached` matches the read-back references one to one against the original's: same number, each on the mapped element or join group, each face at its place, none used twice; and they must be the references the constraint was made with (stable representation recorded at creation). Anything else is NOT CHECKED, for a plain lock too. `_void_face` and `_cyl_face` search only the requested join group and return nothing when two faces qualify | reviewer's check 4; nine `readback:` cases (none, one, both on one plane, other host, third plane, removed face, changed references); two `void face:` cases in both orders |
| 4 The movement guard could not see an unbound circle | `positions` records centre, radius and plane normal of every arc and circle | two `stand-in guard:` cases with a 0.05 ft centre shift |
| Decision: stand-ins | Off by default. `_stand_in_fallback`: only when Revit refuses a type or the repair had to remove a lock, and the package has such dimensions, the family is built once more from scratch with guarded stand-ins; that build is kept only if every type switches and fewer locks are removed. The result then carries a WARNING. That the original's automatic dimensions are not rebuilt is in the "never checked" list of every result | live comparison below |
| Decision: array EQ | Counted with the array only when it runs over every member of that array (`spans_array`). An EQ over some members is NOT CHECKED. A label is always a lost driver. Driven array stays FAIL for the package | `array:` cases, `severity: EQ over part of an array` |
| Formula warning for a parameter named `2` | `formula_doubts` looks only at names that contain an operator, as whole words, outside numbers, quotes and brackets | `formula: a parameter named "2" raises no doubt` |

## A correction to my fourth response

I wrote that one lock on OS2 MCP holds a face that the join removes and cannot be read back. That was wrong.
The reference that returned no geometry was the **level**, which never returns geometry. Read back with the
new one-to-one check, all three constraints made before the join on OS2 MCP hold exactly the original's
references: a planar face of the right solid and a reference line; a planar face and the level; a curved face
and a profile arc. The WARNING I added for it is gone, and so is my question 2.

## Both stand-in modes, from fresh builds (Revit 2024.3)

| Family | Without stand-ins | With guarded stand-ins | Kept |
|---|---|---|---|
| OS2 30,60,90A PSU | all 4 types switch, nothing removed, all match | 6 made, 2 left out (moved up to 1.0 mm), all match | without |
| OS2 Controller | all 3 types switch, nothing removed, all match | 14 made, 5 left out (up to 16 mm), all match | without |
| OS2 MCP | the repair has to remove 1 lock, then all 3 types are 12 to 13 % too large (FAIL) | 17 made, 8 left out (up to 7.6 mm), nothing removed, all match | with |
| Standard AT12, private family | no such dimensions | - | - |

So stand-ins fix a reproducible problem on one family and are not needed on the other two. Not done from the
review's list: measuring again after late planes, each type change and a reopen; the guard runs when the
dimension is made.

## Results

| Family | Result | Types | Connectors | Why not better |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | 1 lock not rebuilt; nested logo: repair removed 1 lock |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | 1 lock not rebuilt; nested logo: repair removed 1 lock |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | 1 lock not rebuilt; rebuilt with stand-ins |
| Standard AT12 | WARNING | 1 of 1 | none | 2 locks not rebuilt |
| private family, 5 parts | FAIL | 1 of 1 each | 2 of 2 on two parts | one part FAIL (driven array); the stock flange NOT CHECKED; three WARNING |

The stock flange is NOT CHECKED by the new rule 2, and correctly. Its locks are on lines of a sketch that
belongs to no form. The sweep paths were picked from those lines. The API gives the path element's own id, not
the line it was picked from, so the tool puts the locks on the rebuilt path at the same place and says that
this is by position.

## Not done

- No shareable fixture. The agent session cannot save a family, so one has to be made by hand.
- No save through the buttons with this commit, no second run, no reopen.
- No flex of single parameters, no project connection test, no Revit 2023.
- The fallback decides by refused types and removed locks, not by the final verdict.
- A sweep that picks its path from a line of a form-less sketch is rebuilt with its own path sketch; the
  original line is not rebuilt. Rebuilding that line and picking the path from it would make the binding
  provable. Not attempted.

---

# Response to the sixth independent review of 24 Dec 2026

The hold is accepted, and so are the three answers. The reviewer's five checks are in `tests/test_binding.py`
and pass. Offline: 128, 45 and 117, none wrong. All five packages were exported again from Revit 2026.4 (the
export now records the elevation of a level reference) and rebuilt in Revit 2024.3, in memory.

| Finding | Fix | Regression |
|---|---|---|
| 1a An unreadable candidate still gave PASS | `_checked_targets` and `_radial`: when a curve could not be read where a constrained curve was looked for, what was found is still used, and the result is NOT CHECKED ("not proven to be the only one"). A missing label stays FAIL | reviewer's check 1; `severity: complete circle plus an unreadable curve`; `radius label: complete circle plus an unreadable curve` |
| 1b Identity and position were mixed | With an identity match nothing else is added. A sweep with another path element at the same place gets no copy; that it was left out is NOT CHECKED. Without identity, an inferred owner is used only when it is the only one: two sweeps picked at one place are left unresolved (a label is then FAIL). Each inferred binding is recorded with constraint, original reference, owner and reason, and listed in the result. Copies are made only for sweeps that share the path element | reviewer's check 2 and its severity; `the proven owner keeps its driver when the other path is empty`; `two sweeps that share the path element: both are owners, proven`; `one sweep picked there and no identity: ... owner is recorded` |
| 2 Wrong end of a reference line | `resolve`: the end of a reference line is found by position against the exported curve of that line (`end_index`), as for sketch curves. Without that curve in the package it is taken by number and reported | reviewer's check 3 |
| 2 Missing creation record | `attached`: with no record of what a constraint was made on, it is NOT CHECKED | reviewer's check 4; `readback: no record of what it was made on` |
| 2 Face position | `ref_fits`: a curved face must have its axis one radius from the exported point, and the point must project onto the bounded face; a planar face must contain the projected point, not only share the plane | `readback: a curved face whose axis moved 10 ft sideways`; `readback: a patch in the same plane ... away from the original place` |
| 2 Level and plane | `_level`: the level at the exported elevation; several levels and no elevation, or none at that elevation, give no reference and NOT CHECKED. `ref_fits` for a plane: the mapped element, and its normal and offset as exported | four `level:` cases; two `readback: a reference plane` cases |
| 2 Recheck after repair | `attached` runs again after `flex_repair` (`build_family`) | live: no new note on any family |
| 3 The selector kept the worse build | `_stand_in_fallback` measures both builds against the same source before closing either. `build_summary` ranks: relationships lost or not established, then refused types, then measured differences, then locks. The second build is kept only if strictly better. Both summaries and the reason are kept in `build_choice` and shown | reviewer's check 5; five `selector:` cases |
| 3 A comparison FAIL may trigger the retry | `wants_retry`: a refused type, a removed lock, or a measured difference in volume, size, position or type switching. Not a driven array or a GUID difference | `selector: a measured difference in shape triggers the retry`; `selector: a driven array or a GUID difference does not trigger a retry` |

## Live, Revit 2026.4 to 2024.3, in memory

| Family | Result | Types | Connectors | Note |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | one build, without stand-ins |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | one build, without stand-ins |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | two builds compared, see below |
| Standard AT12 | WARNING | 1 of 1 | none | |
| private family, 5 parts | FAIL | 1 of 1 each | 2 of 2 on two parts | driven array FAIL; stock flange NOT CHECKED with four inferred bindings listed |

OS2 MCP, as recorded by the selector:

| Build | Relationships lost or not established | Types refused | Measured differences | Locks removed or not rebuilt | Verdict |
|---|---|---|---|---|---|
| without stand-ins | 1 | 0 | 3 | 2 | FAIL |
| with 17 guarded stand-ins | 0 | 0 | 0 | 1 | WARNING |

Kept: with stand-ins, reason "relationships lost or not established: 1 without, 0 with". The three constraints
made before the join read back complete in the kept build, after the join and again after the repair.

## Not done

- **After reopen.** The read-back runs after the join and after the repair, in memory. It is not repeated on
  the saved file after opening it; the saved file gets the comparison of saved types only.
- **The measured differences are recognised by their wording** (`GEOMETRY_FAIL`), not by a code on each issue.
- **No shareable fixture**, no save through the buttons with this commit, no second run, no reopen, no flex
  of single drivers, no project connection test, no Revit 2023. The agent session cannot save a family.
- A sweep that picks its path from a line of a form-less sketch still cannot be proven; it is NOT CHECKED.
