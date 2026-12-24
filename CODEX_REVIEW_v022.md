# RvtFamilyDowngrade 0.2.2 - review request

Date: 24 Dec 2026. Branch `v0.2.2`, head is the commit that carries this file. Baseline: `main` at `85bd1ea` (0.2.1).
`main` is not changed. Nothing is released.

## What to decide

Is 0.2.2 safe to merge and release as "Verified Downgrade"? The brief's rule was: preserving parametric
behaviour matters more than making the conversion look successful, and nothing untested may show as passed.

## What the add-in does

A Revit family cannot be saved to an older version. The add-in exports a family from the newer Revit to a
version-neutral package (JSON), then rebuilds it with the Revit API in the older Revit. 0.2.2 adds a check that
compares the rebuilt family with measurements taken from the original, and reports PASS, WARNING, FAIL or
NOT CHECKED.

## Scope of the change

`git diff 85bd1ea..v0.2.2`: 11 files, +1396 / -149.

| File | Lines | What changed |
|---|---|---|
| `lib/rfd/verify.py` | 599 | Rewritten. Measurement, comparison, verdict, wording |
| `lib/rfd/constraints.py` | 705 | Constraint rebuild order, profile-curve locks, automatic dimensions, repair |
| `lib/rfd/builder.py` | 1146 | Parameters, join/cut, connectors, late planes, reference order |
| `lib/rfd/exporter.py` | 629 | Join/cut groups, built-in parameter ids, faces of joined geometry |
| `lib/rfd/package.py` | 241 | Build order, no overwrite, reopen saved file to check it |
| `tests/test_verdict.py` | 168 | Offline verdict tests with stubbed Revit modules |

## Verdict rules (verify.py)

- Order: FAIL > NOT CHECKED > WARNING > PASS. A family where nothing could be tested is never PASS.
- FAIL: missing or refused type, volume or size change, form not rebuilt, any connector difference, missing
  parameter, changed shared GUID, lost formula, lost driving dimension, lost EQ dimension, wrong nested family.
- WARNING: lost plain lock, things rebuilt a different way, built-in parameter the older template lacks.
- NOT CHECKED: a value that could not be read on either side, a package from an older exporter, a crashed check.
- Tolerances: volume 1 % or 0.001 ft3, size 0.5 % or 0.005 ft, parameters 0.1 %.

## Fixes in this branch, with root cause

| # | Symptom | Root cause | Fix | Where |
|---|---|---|---|---|
| 1 | Body grows to one side | EQ dimensions were not rebuilt | Rebuilt; a lost one is FAIL | `constraints.rebuild` |
| 2 | Voids cut nothing | Join/Cut Geometry not exported or rebuilt | `CombineElements` per exported group; group count compared | `exporter.combinations`, `builder.build_combinations` |
| 3 | Connector at the wrong point | Revit puts a face-hosted connector at its own point on the face | If the point is off by more than 0.002 ft: hidden disk at the exact point, locked to the face | `builder.build_connectors` |
| 4 | Shared `Voltage` not created | Revit 2024 has a built-in with that name | Created as `Voltage (family)`, same GUID, reported | `builder.build_params` |
| 5 | A type is refused after rebuild | Revit tied free ends of reference lines to a plane that a parameter moves (automatic sketch dimensions) | Original's automatic dimensions rebuilt as plain unlocked dimensions; parameter-driven unnamed planes made after other locks | `constraints._is_auto`, `_plain_dim`, `builder.late_planes` |
| 6 | Curved profile does not follow its parameter | Only straight profile lines were locked, through the side face | Locks and dimensions made on the profile curve itself; side face is the fallback | `constraints._direct_sketch`, `_sketch_curve` |
| 7 | Arc lock made but not holding | Made in a view that sees the arc edge-on | Arcs only in a view that looks straight at their plane | `constraints._views_for` |
| 8 | Dimension blocks type change | Dimension to a reference line made in a view that looks along the line | Such views are last resort | `constraints._views_for` |
| 9 | Later locks fail after a connector probe | Rolled-back sub-transaction left invalid references | Create for real, then delete | `builder.build_connectors` |

## Test evidence

Offline: `python3 tests/test_verdict.py` gives 79 of 79.

Live, 24 Dec: fresh export from Revit 2026.4 with the final exporter (real join/cut groups, nothing typed in by
hand), rebuilt in Revit 2024.3, in memory, nothing saved.

| Family | 0.2.1 | 0.2.2 | Types | Connectors | Join/cut groups | Locks removed by repair |
|---|---|---|---|---|---|---|
| OS2 Controller | WARN (wrongly) | WARNING | 3 of 3 | 3 of 3 | 3 of 3 | 0 |
| OS2 30,60,90A PSU | WARN (wrongly) | WARNING | 4 of 4 | 8 of 8 | 1 of 1 | 0 |
| OS2 MCP | FAIL | WARNING | 3 of 3 | 3 of 3 | 1 of 1 | 0 |
| Standard AT12 | WARN (wrongly) | WARNING | 1 of 1 | none | 17 of 17 | 0 |

One checker fault found and fixed in this run: AT12 showed FAIL for join/cut although volume matched
(0.024990 against 0.024991 ft3). A profile with separate loops is rebuilt as one form per loop, so a group had 13
members against 11. The builder now records how many forms were split (`combo_split`) and the comparison accepts
exactly that difference as WARNING. Any other difference in group sizes is still FAIL. Three offline cases added.
The three OS2 families were run before this change; it only acts where a form is split.

## Limits of this evidence - please weigh these

1. AT12 has one type and no connectors, so its check is thin: volume, size, parameters, nested, join/cut.
2. Every rebuild test ran in memory. The save path through the Rebuild button (new folder, no overwrite, reopen
   and re-check) has not been run with 0.2.2.
3. Four families, one manufacturer, all Electrical Equipment. No pipe or duct connectors were tested, so the
   flow-direction read (`RBS_PIPE_FLOW_DIRECTION_PARAM`, `RBS_DUCT_FLOW_DIRECTION_PARAM`) is unconfirmed.
4. Revit 2023 and 2025 are untested as targets.
5. No family reaches PASS. Each has warnings the user must check by eye.
6. OS2 MCP: 6 locks end on an element kind the exporter labels `other` and are not rebuilt (WARNING).
7. Not built yet from the brief: per-parameter flex test with rollback, connection test in a disposable project,
   the result window (stages, counts, three buttons), synthetic fixture families with planted defects.

## Points where I am least sure

1. **Plain dimensions standing in for automatic ones (fix 5).** They are real dimension elements the original
   did not have as such. When made before a label, they stopped the label from being set on AT12. The code now
   removes them all, makes the failed constraint, and makes them again (`rebuild`, `autos_made` / `retried`).
   Is this retry sound, or does it hide a real conflict?
2. **`late_planes` rule.** A plane is "late" if it is unnamed, not a nested host, and a labelled dimension ends
   on it, plus unnamed planes locked onto those. Derived from one family. Could it delay a plane that a sketch
   or lock needs earlier?
3. **Automatic dimension detection.** `_is_auto` treats a dimension with no view, no lock, no label and two
   references as Revit's automatic sketch dimension. Is "no owner view" a safe test?
4. **Volume tolerance of 1 %.** It hid a missing cut in 0.2.1. Join/cut group count is now compared, but a thin
   form could still slip under 1 %.
5. **Connector helper disk (fix 3).** It adds hidden geometry the original does not have. Reported as WARNING.
   Should it be FAIL until checked in a project?
6. **`flex_repair`.** It deletes locks until every type switches. Deletions are reported, and a removed driving
   dimension is FAIL, but a removed plain lock is only WARNING. Right severity?
7. **`combo_split` allowance.** Is accepting a larger join/cut group when forms were split too lenient?
8. **Offline tests** cover the verdict logic only. No test covers `constraints.py` or `builder.py`; those were
   only exercised live.

## How to check

- Read `docs_v022_PLAN.md` (the 20 false-PASS paths found in 0.2.1) and `TEST_REPORT_v022.md` (run history).
- Run `python3 tests/test_verdict.py`.
- Review order suggested: `verify.py` `compare` and `verdict`, then `constraints.rebuild`, then
  `builder.build_connectors` and `late_planes`.

## My own rating

Core rebuild and check: about 8 of 10. As a release: 7 of 10, because of limits 2, 3 and 7.
I would not merge until one real save through the Rebuild button is done.
