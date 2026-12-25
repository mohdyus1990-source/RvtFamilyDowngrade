# Changelog

## 0.2.2 beta - 25 Dec 2026

Beta. The result compares the saved family types only. Flex of single parameters and connection in a project
are not tested. Tested from Revit 2026.4 to Revit 2024.3 only. Six independent reviews are answered in
`CODEX_RESPONSE_v022.md`; the review did not sign this off as a "verified" downgrade, which is why it is a beta.


- Result is now PASS, WARNING, FAIL or NOT CHECKED. Nothing tested is never PASS.
- Fourth review: a constraint is bound only to a proven owner. Radius labels need the whole circle; curve ends
  are found by position; picked-path owners come from the package; faces at the same place are told apart by
  join group and area or not bound. What cannot be confirmed is NOT CHECKED.
- Stand-in dimensions need a confirmed reference-line end and are undone if anything moves.
- Arrays are exported as fixed, driven or unread, with their members. A labelled dimension between groups is
  always a lost driver.
- One formula reader for order and renaming; a formula that can be read two ways is reported.
- Fifth review: a constraint on a full circle needs the whole circle; a constraint and its copies are made all
  or nothing; a picked sweep path has an identity in the package and a binding that is only by position is
  NOT CHECKED; after a join, references are matched one to one against the original's.
- Stand-ins for automatic sketch dimensions are off by default and used only when a type is refused or a lock
  has to be removed without them.
- Sixth review: an unreadable curve next to a match is NOT CHECKED; identity is never mixed with position and
  an inferred binding is listed; reference-line ends by position; levels by elevation; faces and planes
  checked by place after a join; two builds are measured and compared before one is kept.
- FAIL for: missing type, type Revit refuses, changed or shifted geometry, form not rebuilt, element deleted by
  Revit, any connector difference (count, size, position, direction, shape, system, flow), missing parameter,
  changed shared GUID, lost formula, lost parameter link, lost or removed driving dimension, wrong or moved
  nested family or type.
- NOT CHECKED for: old packages, types that could not be measured at export, more than 25 types, properties an
  older package does not hold.
- Every issue has a severity and a plain-English action. Each result lists what this version never checks.
- Nested types are no longer swapped quietly; connector and instance value errors are no longer swallowed.
- A rebuild never overwrites an earlier one (new folder `(2)`, `(3)`...).
- Rebuilds equal (EQ) dimensions, Join / Cut Geometry, locks to faces of cut geometry; exact connector position;
  built-in parameters matched by internal id; a family parameter whose name is taken by a built-in parameter of
  the older Revit is created as `<name> (family)` with the same GUID.
- Dimensions to reference lines are no longer made in a view that looks along the line.
- Known limitations of 0.2.1 all still apply.
- Locks and dimensions on profile curves are rebuilt on the curve itself, arcs included. Side-face lock is the fallback.
- The original's automatic sketch dimensions are rebuilt as plain dimensions, so Revit does not tie free ends to
  a plane that a parameter moves. Such planes are made after the other locks.
- Arcs are aligned only in a view that looks straight at their plane.
- After the release review of 24 Dec: unreadable sizes, values and geometry are reported as NOT CHECKED instead of
  being skipped; PASS needs every expected type and connector verified; connector roll compared.
- Join / cut compared by members, not by group size. Volume tolerance 0.2 % (floor 0.00001 ft3).
- A renamed parameter is found by its original name for labels, links and formulas.
- Type-switch repair removes plain locks only, and is undone if it does not free every type.
- Locks on curved faces. Locks on a face that a join or cut removes are made before the join.
- Constraints to the template's host block are rebuilt on the older template's host block.
- Result window: verdict banner, counts, top items, and Open rebuilt family / View differences / Save report.
  Progress window with the stages. The family is opened only when asked. Plain message box if the window cannot load.
- Formulas are set in dependency order, so lookup-table families get their values.
- Locks on the ends of a sweep's picked path are rebuilt on the rebuilt path. Radius dimensions on round profiles.
- Stand-in dimensions for automatic sketch dimensions are made on reference-line ends only.
- An array driven by a parameter is reported as FAIL (it is rebuilt as fixed copies).

## 0.2.1 - in testing

Found by rebuilding four manufacturer families (BIMobject, Revit 2026 -> 2024).

- **Face-based families:** the template's stand-in host block (8 x 8 x 1 ft, cannot be deleted) is no longer
  exported. It was rebuilt as real geometry and showed up as a large slab in the host family.
- **Check measures joined and void-cut geometry** (GeomCombination). Before, a family whose body was cut by a
  void measured almost zero, so every check failed. Bounding box now taken from the edges (tight, same in
  every version). Each type is measured in its own transaction.
- **Type switch test.** After the rebuild every type is switched to and committed. Locks that make Revit refuse
  a type ("Constraints are not satisfied") are removed and listed in the report; a type that is still refused
  is a FAIL.
- **Locks to profile sketch lines** of extrusions are rebuilt as locks to the side face made from that line,
  so more profiles follow the parameters (Revit 2024 has no sketch editing in family documents).
- **Mirrored nested families** are mirrored, not rotated.
- **Extrusions:** very thin end values no longer fail; side-by-side profiles that nearly touch are built as
  separate extrusions when the older Revit refuses them as one sketch.
- **Shared parameters** with the same name but different GUIDs no longer fail ("Name is already present").
- **CPython engine:** names missing after `from Autodesk.Revit.DB import *` (XYZ, Line, ...) are filled in.
- Types are matched by name, not by order, when comparing.

## 0.2.0 - in testing

- **Check after rebuild.** Export now measures the family in every type (up to 25): volume, overall size,
  connectors and parameter values. Rebuild opens each saved family, measures it the same way and compares.
- **PASS / WARN / FAIL** per family at the top of the report. FAIL = volume, size or connectors differ.
  WARN = geometry matches, but read the notes (parameter values, skipped sketch dimensions, warnings).
- **Connector size links.** When Revit refuses a connector link such as `Radius -> Nominal Radius` (Revit 2024
  shows pipe connectors by Diameter), the Diameter is linked to the matching parameter
  (e.g. `Nominal Diameter = Nominal Radius * 2`), or one is created.
- Packages exported with 0.1 still rebuild; they show NOT CHECKED. Export again to get the check.
- README: roadmap for the next versions.

## 0.1.1 - 2026-12-18

- One-step install: `install.ps1` (PowerShell one-liner) and `Install-RvtFamilyDowngrade.bat` (double-click).
  Installs or updates the add-in in `%APPDATA%\pyRevit\Extensions`.

## 0.1.0 - 2026-12-18

First release.

- Export Family (Revit 2025-2027): open family, picked `.rfa` files, or a whole folder; nested tree exported;
  one `.zip` per family to share.
- Rebuild Family (Revit 2023-2024): from a `.zip`, a package folder, or a folder of packages; master saved with
  all nested families inside, nested copies and a report saved alongside.
- Rebuilds forms, parameters (shared GUIDs kept), types, formulas, lookup tables, reference planes and lines,
  nested placement and hosting, locks, labelled linear and angular dimensions, MEP connectors, visibility,
  subcategories and materials.
- Forms are drawn before the family's own reference planes, so sketches don't pick up hidden ties to planes
  that move when the family flexes.
- Each lock, label and formula is applied in its own transaction: one bad constraint is skipped and reported
  instead of rolling back the whole family.
