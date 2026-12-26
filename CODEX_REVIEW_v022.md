# RvtFamilyDowngrade 0.2.2 beta - release-readiness report for review

Branch `v0.2.2`. Code under review: commit `398d2c5`; the only commit after it adds this report. Baseline: `main` at
`85bd1ea` (0.2.1, public). Nothing is merged or released.
Date: 26 Dec 2026.

This replaces the earlier review requests. The six earlier reviews and the response to each are in
`CODEX_RESPONSE_v022.md`.

## The decision asked for

**May 0.2.2 be released as a beta, with the narrower claim below, once the final test in section 6 passes?**

This is a different question from the six earlier reviews. Those asked whether the release may be called a
"Verified Downgrade". The answer was HOLD each time, and that claim is withdrawn. Nothing in this report asks
for it.

## 1. The claim the beta makes

As written in `README.md` and `CHANGELOG.md` at this commit:

- Version **0.2.2 beta**.
- Tested from **Revit 2026.4 to Revit 2024.3 only**. Other versions are "meant for", not tested.
- After a rebuild the tool compares the new family with the original and reports PASS, WARNING, FAIL or
  NOT CHECKED.
- That comparison covers the **saved family types only**.
- It does **not** flex single parameters, and it does **not** connect pipe, duct or cable in a project.
- Parametric arrays are rebuilt as fixed copies and reported as FAIL.
- Users are told to expect WARNING, not PASS, on real manufacturer content.

The four result wordings are unchanged from the brief.

## 2. What changed since the sixth review (`0b05c6c`)

Three files, no logic:

| File | Change |
|---|---|
| `README.md` | Rewritten for the beta: tested versions, the four results, what the check proves and does not, limits, roadmap |
| `CHANGELOG.md` | Heading changed to "0.2.2 beta" with the scope statement; the "Verified Downgrade" title is gone |
| `lib/rfd/common.py` | `VERSION = '0.2.2-beta'` (printed in reports and written into packages; not compared anywhere) |

`git diff 0b05c6c 398d2c5 --stat`: 3 files, 72 insertions, 31 deletions.

## 3. Where the six reviews stand

| Review | Main findings | State at `398d2c5` |
|---|---|---|
| 1 | Unreadable data counted as verified; template-host skip hid driver loss; renamed parameter bound to wrong property; loose split allowance and volume floor; repair could delete a driver | Fixed, regressions in `tests/test_verdict.py` and `tests/test_repair.py` |
| 2 | Rebuilt-side read errors unseen; partial tessellation; schema coverage; retry lost ids; no survivor audit; quoted text rewritten in formulas | Fixed (fingerprint schema 3, `audit`, `_record`, `_drop_autos`) |
| 3 | Loss before the join dropped from the report; connector fallback reused another formula; formula comparison ignored quoted text; schema-field validation | Fixed (`loss_log`, `size_formula_matches`, `norm_formula`) |
| 4 | Half a circle could pass; reversed path took the wrong end; array shortcut hid losses; stand-ins on whole lines; ambiguous formula tokens; coincident faces | Fixed (`circle_cover`, `end_index`, `same_array`, `positions` / `moved`, `formula_tokens`, `_strict_face`) |
| 5 | Circle lock on one half; sweep owner by geometry only; read-back accepted missing or swapped references; guard blind to unbound circles | Fixed (`_checked_targets`, `path_src`, `attached` one to one, circle centre / radius / normal in `positions`) |
| 6 | PASS with an unreadable candidate; identity mixed with position; reference-line end by number; read-back blind to moved axis, coplanar patch, missing creation record; selector kept the worse build | Fixed (`_sketch_targets` in three unmixed steps, `inferred` record, `_level`, `ref_fits`, `build_summary` / `wants_retry` / `_stand_in_fallback`) |

The sixth review's five proposed checks are in `tests/test_binding.py` and pass. **No review of the sixth-round
fixes has been done.** That is the main thing this report asks to be reviewed in code.

## 4. Evidence

### Offline

| Command | Checks | Wrong | Exit |
|---|---|---|---|
| `python3 tests/test_verdict.py` | 128 | 0 | 0 |
| `python3 tests/test_repair.py` | 45 | 0 | 0 |
| `python3 tests/test_binding.py` | 117 | 0 | 0 |

Run again at `398d2c5` on 26 Dec 2026.

### Live, export Revit 2026.4, rebuild Revit 2024.3

Run on 24 Dec 2026 at `0b05c6c` (same code as `398d2c5` apart from the version string). **In memory, through
the pyRevit agent, nothing saved.**

| Family | Result | Types | Connectors | Why not PASS |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | 1 lock not rebuilt; nested logo: repair removed 1 lock |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | 1 lock not rebuilt; nested logo: repair removed 1 lock |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | 1 lock not rebuilt; built twice, the build with 17 guarded stand-ins kept |
| Standard AT12 | WARNING | 1 of 1 | none | 2 locks not rebuilt |
| private family, 5 parts | FAIL | 1 of 1 each | 2 of 2 on two parts | one part FAIL (driven array); a stock flange NOT CHECKED (4 inferred bindings listed); three parts WARNING |

These verdicts have been the same for three rounds of fixes (fourth, fifth and sixth review).

OS2 MCP, the one family where two builds are compared:

| Build | Relationships lost or not established | Types refused | Measured differences | Locks removed or not rebuilt | Verdict |
|---|---|---|---|---|---|
| without stand-ins | 1 | 0 | 3 (all types 12 to 13 % too large) | 2 | FAIL |
| with 17 guarded stand-ins | 0 | 0 | 0 | 1 | WARNING, kept |

### The install that will be tested

The add-in folder on the test machine was compared file by file (MD5) with `398d2c5`: all 12 library files
and both button scripts match.

## 5. What is not proven

Stated so the review does not have to find it.

1. **No save through the buttons with this code.** The last real button run was on an earlier commit. Every
   live result above is in memory. Not exercised at this commit: the progress window, the save, the reopen
   and re-check of the saved file, the result window, its three buttons, the no-overwrite folder `(2)`.
2. **The read-back of constraints (`attached`) does not run on the saved file after reopening.** It runs after
   the join and again after the repair, in memory. The saved file gets the saved-type comparison only.
3. **No flex of single drivers**, in source or target.
4. **No project test**: no pipe, duct or cable connected, no movement checked.
5. **One version pair.** Revit 2023 as target and 2025 / 2027 as source are untested.
6. **No shareable fixture.** The binding probes are unit tests with fake geometry. The agent session cannot
   save a family, so a fixture has to be made by hand.
7. **Arrays** are not supported. Fixed arrays are a WARNING, driven arrays a FAIL.
8. **A sweep whose path was picked from a line of a sketch that belongs to no form** cannot be proven. Its
   constraints are put on the rebuilt path by position, listed, and the result is NOT CHECKED.
9. **`wants_retry` recognises a measured difference by the wording of the issue** (`GEOMETRY_FAIL`), not by a
   code on the issue.
10. **Test set is five packages**, all MEP equipment. No annotation, hosted, or profile-based families.

## 6. The final test planned before the merge

To be run on the test machine at `398d2c5`, through the real buttons, on a public manufacturer family
(OS2 Controller). The result will be added to this file.

| # | Step | Pass condition |
|---|---|---|
| 1 | Rebuild Family, pick the package zip | Progress window shows the stages; no error dialog |
| 2 | Result window | Shows family name, versions, verdict WARNING, counts 3 of 3 types and 3 of 3 connectors |
| 3 | View differences | Lists the same items as `RFD_report.txt`, with severity and action |
| 4 | Save report | Writes the chosen file; content equals the report |
| 5 | Open rebuilt family | Opens the saved master in Revit; a failure to open does not replace the verdict |
| 6 | Output folder | Master `.rfa`, `Nested\`, `RFD_report.txt`, `RFD_report.json` present |
| 7 | Rebuild Family again on the same package | New folder `... (2)`; first folder untouched (file times and sizes unchanged) |
| 8 | Compare the two reports | Same verdict, same counts |
| 9 | Compare with the in-memory result | Same verdict and counts as the table in section 4 |

If any step fails, the release waits and the failure is reported here.

## 7. Release steps after a pass

1. Add the final-test result to this file and to `TEST_REPORT_v022.md`.
2. Merge `v0.2.2` into `main` (the installer pulls `main`).
3. Tag `v0.2.2-beta`, GitHub pre-release with the zip and screenshots of the result window.
4. Public posts use the wording of section 1. None says "verified".

## 8. Questions for this review

1. **Is the claim in section 1 supported by the evidence in section 4, given section 5?** If not, which
   sentence has to change?
2. **Sixth-round code, unreviewed:** `_sketch_targets` (identity, descent and position never mixed),
   `_checked_targets` (unread candidates), `ref_fits` and `attached` (face place, plane, level, creation
   record), `build_summary` / `wants_retry` / `_stand_in_fallback` (selection). Does any of it still allow a
   PASS that the saved-type claim would not cover?
3. **Is the final test in section 6 enough for a beta**, or is one more step required before the merge?
4. **Should a result that contains an inferred binding be FAIL rather than NOT CHECKED for a beta**, so that
   a user cannot mistake it for usable?
5. Is there anything in `README.md` that claims more than is tested?

## 9. How to check

- `git diff 85bd1ea 398d2c5` for everything since the public release; `git diff 0b05c6c 398d2c5` for the beta
  wording only.
- `python3 tests/test_verdict.py`, `python3 tests/test_repair.py`, `python3 tests/test_binding.py`.
- The files: `lib/rfd/verify.py` (comparison and verdict), `lib/rfd/constraints.py` (rebuild, binding,
  read-back, guard), `lib/rfd/package.py` (build order, selection, save), `lib/rfd/builder.py` (formulas,
  faces), `lib/rfd/exporter.py`, `lib/rfd/window.py` (result window).

## 10. My own rating

Rebuild and check: 8 of 10. Release as a "verified" downgrade: not ready, and not asked for. Release as a beta
with the claim in section 1: ready after the final test, because the public 0.2.1 gives no verdict at all and
this version refuses to call anything a pass that it could not confirm. The risk I see is the other way: a
user reads WARNING as "fine" and skips the flex and connection checks the README asks for.
