# v0.2.2 "Verified Downgrade" - audit and plan

Branch `v0.2.2`, based on `85bd1ea` (v0.2.1). `main` is untouched.

## Audit of v0.2.1: ways it could show a better result than the truth

| # | Where | Problem | Status |
|---|---|---|---|
| 1 | `verify.verdict` | A package with a fingerprint but zero measured types gave PASS (no fails, no warns). | Fixed |
| 2 | `verify.compare` | A type missing after the rebuild was only a warning. | Fixed: FAIL |
| 3 | `verify.compare` | A type that could not be measured was a warning; with nothing else wrong the family could still read PASS-like. | Fixed: FAIL (rebuilt side) or NOT CHECKED (source side) |
| 4 | `verify.compare` | Connectors: only count and size compared. Position, direction, shape, system and flow were never looked at. | Fixed in logic; flow read needs a Revit test |
| 5 | `verify.compare` | A parameter missing in the rebuilt family was skipped silently (`continue`). | Fixed: FAIL |
| 6 | `verify.compare` | Wrong value in a geometry-driving parameter was only a warning. | Fixed: FAIL |
| 7 | `verify.compare` | Geometry could shift from the origin with the same size and still match. | Fixed: FAIL |
| 8 | `verify.compare` | More than 25 types: the rest were unchecked, yet the result could be PASS/WARN. | Fixed: NOT CHECKED |
| 9 | `builder._sym` | Nested type not found: the first type of the family was used with no message. | Fixed: recorded, FAIL |
| 10 | `builder.associate` | Lost parameter links went to general warnings. | Fixed: FAIL |
| 11 | `builder.build_params` | A parameter that could not be created went to general warnings. | Fixed: FAIL |
| 12 | `builder.build_connectors` | Size, parameter and move errors were swallowed (`except: pass`). | Fixed: reported |
| 13 | `builder.place_instance` | Instance value errors swallowed. | Fixed: reported |
| 14 | `constraints.rebuild` | A labelled (driving) dimension that was skipped was counted with harmless sketch dimensions. | Fixed: named, FAIL |
| 15 | `constraints.flex_repair` | Removing a labelled dimension to make types switch was only a "limit" note. | Fixed: FAIL |
| 16 | `constraints.flex_repair` | After 40 repairs it stopped with no message; a failed delete and a failed type restore were ignored. | Fixed |
| 17 | `txn.DeleteOnError` | Elements deleted by Revit during the main build were logged but did not affect the result. | Fixed: FAIL |
| 18 | `package._load_children` | A nested family that was never rebuilt was a warning. | Fixed: FAIL |
| 19 | `package.rebuild_package` | `OverwriteExistingFile = True`: a second rebuild replaced the first. | Fixed: new folder `(2)`, `(3)` |
| 20 | `package` overall | NOT CHECKED ranked below WARN, so an unverified nested family could hide behind WARN. | Fixed |

Still open from the audit (needs Revit): `apply_common` visibility/material/subcategory failures are warnings only and
are in the "never checked" list shown to the user.

## Phases

1. **Prevent false PASS** - done in code, 57 offline logic tests pass. Not yet run in Revit.
2. **Functional validation**
   - done in logic: every type, parameter GUID / formula / reporting / instance-type, values, text values,
     nested instance family / type / position / rotation / mirror, connector position / direction / shape / size /
     system / flow.
   - to do in Revit: flex test (change each driving parameter in source at export and in the rebuilt family, both
     inside rolled-back transactions, compare the response); physical connection test in a throw-away project
     (place the family, draw a pipe / duct / conduit from each connector, check it connects, close without saving).
3. **Result window** - to do. WPF window from XAML (works under pyRevit CPython): header, five stages, result
   band, counts, difference list with severity and action, three buttons. Today the result is a plain dialog
   built from `verify.summary_lines()`.
4. **Testing and delivery** - to do in Revit: the four manufacturer families, synthetic fixture families with
   planted defects, Revit 2023 and 2024 targets, screenshots, README.
