# RvtFamilyDowngrade 0.2.2 - release candidate, review request

Date: 24 Dec 2026. Branch `v0.2.2`; the head is the commit that carries this file. Baseline: `main` at `85bd1ea`
(0.2.1). `main` is not changed. Nothing is released.

This replaces the first review request. The history of the four earlier reviews and what was done about each
is in `CODEX_RESPONSE_v022.md`.

## Fifth review: what changed since `17ca6ff`

The fourth review (HOLD) found that a constraint could be attached to the wrong thing while the saved types
still matched. Every finding is fixed; the table, the regression for each, and what the live run showed are in
the last section of `CODEX_RESPONSE_v022.md`. In short:

- A radius label is made only on arcs proven to be the whole circle, once, in one group that is rolled back
  unless every label exists (`circle_cover`, `_radial`).
- A curve end is found by position; owners of a picked line are mapped from the package, not searched
  (`end_index`, `_sketch_targets`, `_twins`).
- The array shortcut needs proven membership of one array and never applies to a label (`same_array`,
  `array_info`, `array_states`).
- Stand-in dimensions need a confirmed line end and are rolled back if any recorded point moves (`positions`,
  `moved`). Live, this guard left out 2, 5 and 8 dimensions on three families; the largest move was 16 mm.
- One formula reader for dependencies and renaming (`formula_tokens`).
- Faces at the same place are told apart by join group and area or not bound at all (`_strict_face`);
  constraints made before the join are read back after it (`attached`).
- Counts made before the join are carried raw (`pre_raw`).

New test file: `tests/test_binding.py`. Totals: 128, 44 and 56, none wrong.

Questions for this review:

1. `_twins`: when a model line has several proven owners, every owner gets the constraint. Is that the right
   reading of the original, or can it over-constrain?
2. A lock on a face removed by the join is now WARNING ("cannot be read back"). Should it be NOT CHECKED?
3. The stand-in guard fired on confirmed line ends. Should stand-in dimensions be dropped altogether, now that
   every type switches without the ones left out?
4. An EQ between proven members of one array is counted with the array, not as a lost EQ. Acceptable?

## What to decide

Is 0.2.2 safe to merge and release as "Verified Downgrade"? The rule from the brief: preserving parametric
behaviour matters more than making the conversion look successful, and nothing untested may show as passed.

## What the add-in does

A Revit family cannot be saved to an older version. The add-in exports a family from the newer Revit to a
version-neutral package, rebuilds it with the Revit API in the older Revit, then compares the rebuilt family with
measurements taken from the original and reports PASS, WARNING, FAIL or NOT CHECKED.

## Changes since the third review (`8596f14`)

Found by running a fifth family, outside the four manufacturer families, through the real Export and Rebuild
buttons. It is a private project family and is not in this repository; three of its nested families are generic
(a stock weld-neck flange with a lookup table, a chain made with a parametric array, and two plain assemblies).

| # | Defect found | Root cause | Fix | Test |
|---|---|---|---|---|
| A | Lookup-driven parameters wrong after rebuild (some at their default, two at zero) | Formulas were set in package order. Revit works a formula out when it is set and does not revisit one set earlier | Formulas are set after the formulas they read (`Builder.formulas_in_order`) | `tests/test_repair.py`, three `formulas:` cases; live on the flange |
| B | Sweep and swept blend did not follow their length parameters | The original locks the ends of the picked path lines to reference planes. The rebuilt sweep has its own path sketch, and those references were not resolved | A curve reference with no owning form is looked up in the rebuilt path sketches and free lines (`_sketch_curves`) | live on the flange: 4 path locks rebuilt, size now matches |
| C | Radius parameters did not drive round profiles | Radius dimensions were not handled. A profile circle is also stored by Revit as two half arcs | `_radial`: a labelled radius dimension on each half arc, all or nothing | live on the flange: 3 radius labels rebuilt |
| D | A revolved body came out 0.4 % larger; a chain of sweeps came out wider | The stand-in dimensions for automatic sketch dimensions (second review, design question 1) were also being made on profile curves, and there they moved geometry | Stand-ins are made only on reference-line ends, which is the case they were introduced for (`_is_auto`) | live: both bodies now match |
| E | A parametric array was reported only as a review item | The array is rebuilt as fixed copies; its count no longer follows the parameter | The exporter records each array's driving parameter. A driven array is FAIL; an unknown one is NOT CHECKED; constraints between array members are counted once with the array | `tests/test_verdict.py`, three array cases; live on the chain |

D matters beyond this family: it withdraws part of an earlier fix because that part was wrong.

## Evidence

Offline: `tests/test_verdict.py` 122 of 122, `tests/test_repair.py` 33 of 33.

Live, 24 Dec, export Revit 2026.4 (schema 3), rebuild Revit 2024.3, in memory, nothing saved, this code:

| Family | Result | Types | Connectors | Note |
|---|---|---|---|---|
| OS2 Controller | WARNING | 3 of 3 | 3 of 3 | |
| OS2 30,60,90A PSU | WARNING | 4 of 4 | 8 of 8 | |
| OS2 MCP | WARNING | 3 of 3 | 3 of 3 | |
| Standard AT12 | WARNING | 1 of 1 | none | |
| Private family, master | WARNING | 1 of 1 | 2 of 2 | was FAIL before A to D |
| its flange (lookup table, sweep, swept blend, pipe connectors) | WARNING | 1 of 1 | 2 of 2 | was FAIL; first pipe-connector family tested |
| its chain (parametric array) | FAIL | 1 of 1 | none | geometry now matches; FAIL is the array, by design (E) |
| its two plain assemblies | WARNING | 1 of 1 each | none | |

The save path has run once through the Rebuild button, by the owner, on an earlier commit of this branch
(documents saved, reopened and checked, reports written). The result window appeared. Its three buttons have
not been clicked.

## Limits of this evidence

1. In-memory runs only for the table above. One real save, on an earlier commit.
2. Five root families. The private one cannot be shared, so D and E are not reproducible from this repository
   alone. A public fixture with a lookup table, a sweep with a picked path, and an array is needed.
3. No per-parameter flex test: only the saved types are compared. A family whose types all match can still fail
   to follow a value typed by hand.
4. No connection test in a project. Flow direction was read on one pipe family only.
5. Target Revit 2024.3 only. Source 2026.4 only.
6. Arrays, model text, locks to a face inside a nested family, and most dimensions inside sketches are not
   rebuilt. Each is reported; none is silent.

## Points where review would help most

1. **D.** Stand-in dimensions are now limited to reference-line ends. Is there still a case where they can move
   geometry? Should they be verified after creation by re-measuring the family?
2. **C.** Two labelled radius dimensions on the two halves of one circle. Is "all or nothing" enough, or can the
   halves drift apart under a flex?
3. **A.** `formula_refs` finds parameter names by longest match outside quotes. A parameter whose name is a
   number or contains an operator character would be missed.
4. **E.** A driven array is FAIL even when the family is otherwise exact. Right severity for a nested, decorative
   part, or should the parent's verdict treat a nested FAIL differently?
5. **Order of build.** Constraints whose face is removed by a join are made before the join; everything else
   after. Is there a case where a constraint made before the join binds to the wrong face of two coincident ones?

## How to check

- `python3 tests/test_verdict.py`, `python3 tests/test_repair.py` and `python3 tests/test_binding.py`.
- Read order: `verify.compare` and `verify.verdict`; `constraints.rebuild`, `_direct_sketch`, `_radial`, `audit`,
  `flex_repair`; `builder.formulas_in_order`, `build_connectors`, `late_planes`; `package.build_family`.

## My own rating

Rebuild and check: about 8 of 10. As a release: 7 of 10. Three rounds in a row found a way for a wrong binding
to pass, each in code written the round before, so I do not claim this round is the last. I would release only
as "compares saved types; flex and project behaviour not tested", for Revit 2026 to Revit 2024, after: a clean
review, one real save with the buttons clicked, and a public fixture.
