# RvtFamilyDowngrade

**Rebuild Revit families in an older Revit version.** Revit can't save a family back to an older release.
RvtFamilyDowngrade works around that: it reads the family in the newer Revit, writes everything it needs to
a version-neutral package, and rebuilds the family from scratch in the older Revit, nested families included.

| | |
|---|---|
| Version | **0.2.2 beta** |
| Tested | Export from Revit 2026.4, rebuild in Revit 2024.3. Nothing else is tested yet |
| Meant for | Export from Revit 2025, 2026, 2027. Rebuild in Revit 2023, 2024 |
| Runs on | [pyRevit](https://github.com/pyrevitlabs/pyRevit) 5 or later (CPython 3 engine) |

> **Beta. What the check does and does not prove.** After a rebuild the tool compares the new family with the
> original and gives a result: PASS, WARNING, FAIL or NOT CHECKED. That comparison covers the **saved family
> types only**. It does not change single parameters to see whether the shape follows (flex), and it does not
> connect pipe, duct or cable in a project. Check those yourself before you use a rebuilt family on a job.

## How it works

1. **Export Family** (Revit 2025-2027): pick the open family, one or more `.rfa` files, or a folder of them.
   Each family and its whole nested tree goes into a `<Family>_RFD` folder plus one `<Family>_RFD.zip`.
   Source files are opened read-only in memory and never saved or changed.
2. Send the `.zip` to whoever needs the older version.
3. **Rebuild Family** (Revit 2023-2024): pick the `.zip` (or a folder of packages for a batch).
   The master family is rebuilt with every nested family loaded inside it and saved to `<Family>_R2024\`,
   with a copy of each nested family in `Nested\` and a report in `RFD_report.txt`. An earlier rebuild is
   never overwritten: a second run goes to `<Family>_R2024 (2)\`.
4. A **result window** opens with the verdict, the counts and what to check. Its buttons: *Open rebuilt
   family*, *View differences*, *Save report*.

Send the rebuilt master `.rfa` to anyone on that version. The nested families are already inside it.

## The result

| Result | Meaning |
|---|---|
| **PASS** | All supported checks passed. |
| **WARNING** | Family rebuilt, but manual review is required. The window lists what to look at. |
| **FAIL** | Critical differences found. Do not use in a project. |
| **NOT CHECKED** | Verification incomplete or unavailable. The tool will not call this a pass. |

What is compared, for every saved type: that Revit can switch to it, volume, overall size and position, every
connector (count, kind, shape, size, position, direction, system, flow), nested families (which, where, which
type), parameter values. Once per family: parameters present, instance or type, reporting, formulas, shared
parameter GUIDs, Join / Cut groups, and whether every driving dimension, EQ and lock was rebuilt and is
attached to the right thing. Anything the tool could not read or could not prove is NOT CHECKED, not PASS.

Expect WARNING, not PASS, on real manufacturer content. On the test set (four manufacturer MEP families and
one multi-part equipment family) four came back WARNING with every type and connector matching and one to two
locks to review each, and one came back FAIL because it uses a parametric array.

## What is rebuilt

- Solid and void forms: extrusions, blends, revolutions, sweeps, swept blends
- Family parameters: types and values, formulas, instance/type, groups, **shared parameters with their original GUIDs**
- Lookup (size) tables, exported from the source family and embedded again
- Reference planes (names, *Is Reference*, defines origin, pinned) and reference lines
- Nested families: position, rotation, tilt, hosting on reference planes / reference lines / faces, parameter links
- Locks and alignments, labelled linear dimensions, labelled angular dimensions (e.g. a rotation rig on a reference line),
  equal (EQ) dimensions, radius labels on round profiles
- Join / Cut Geometry
- MEP connectors: pipe, duct, electrical, conduit, with sizes, system classification and parameter links
- Visibility settings, subcategories, materials, model and symbolic lines
- Family category, work-plane-based / always-vertical / shared flags, length units

## Known limits (0.2.2 beta)

Never checked by this version (listed in every result):

- How a shape changes when you edit one parameter by hand. Only the saved types are compared.
- Behaviour when connected to pipes, ducts or cables in a project.
- Materials and appearance, visibility by view and detail level, subcategories, symbolic lines and 2D detail.
- The original's automatic sketch dimensions. They are not rebuilt, so a free end of a reference line may
  follow a different reference.

Not rebuilt, and reported:

- **Parametric arrays** are rebuilt as fixed copies. An array whose count follows a parameter is a FAIL.
- **Locks the API cannot remake** (for example a lock to model text, or to a line of a sketch that belongs to
  no form) are counted and listed as review items.
- **A sweep whose path was picked from such a sketch line** is rebuilt with its own path. Its constraints are
  put on that path by position and the result is NOT CHECKED.
- **Connectors hosted on a work plane** are placed on a tiny hidden disk, because the 2023/2024 API can only
  host a connector on a face.
- **Mirrored nested instances** are rebuilt rotated. That looks the same when the family is symmetric.
- Free-form, DirectShape and imported geometry, and sweeps that use profile families.
- Annotation families (tags, symbols) and hosted families (wall, ceiling, face based) are not tested.
- Packages made with 0.2.1 or older give NOT CHECKED. Export again with this version.

## Install (one step)

You need [pyRevit](https://github.com/pyrevitlabs/pyRevit/releases) installed. Then either:

- **Double-click** `Install-RvtFamilyDowngrade.bat` (download it from the [latest release](https://github.com/mohdyus1990-source/RvtFamilyDowngrade/releases/latest)), or
- **Paste into PowerShell:**

  ```powershell
  irm https://raw.githubusercontent.com/mohdyus1990-source/RvtFamilyDowngrade/main/install.ps1 | iex
  ```

Then in Revit click **pyRevit › Reload**. A **RvtFamilyDowngrade** tab appears: *Export Family* in Revit 2025-2027,
*Rebuild Family* in Revit 2023-2024. Run the same step again any time to update.

The installer puts the add-in in `%APPDATA%\pyRevit\Extensions\RvtFamilyDowngrade.extension`. To uninstall, delete that folder.

<details><summary>Other ways to install</summary>

- pyRevit CLI: `pyrevit extend ui RvtFamilyDowngrade https://github.com/mohdyus1990-source/RvtFamilyDowngrade.git`
- Manual: download the repository as a zip, rename the unzipped folder to `RvtFamilyDowngrade.extension`, add its parent
  folder under *pyRevit › Settings › Custom Extension Directories*, then *Reload*.

</details>

## Check before you use it

The rebuilt family is a new family drawn to match the original. Read the result window, open the family, flex
the key parameters, and connect it once in a test project before you use it on a job.

## Roadmap

- [x] **Verdict (0.2.2):** PASS / WARNING / FAIL / NOT CHECKED with reasons and actions, result window.
- [x] **Every type and connector compared (0.2.2)**, including position, direction, system and flow.
- [x] **More rebuilt (0.2.2):** EQ dimensions, Join / Cut Geometry, radius labels on round profiles, locks on
      sketch curves and on faces of cut geometry, lookup-table formulas in the right order.
- [ ] **Flex test:** change each driving parameter in the original and the rebuild and compare.
- [ ] **Connection test** in a throwaway project: pipe and duct.
- [ ] **Parametric arrays** rebuilt as arrays.
- [ ] **Other versions** tested: Revit 2023 as target, 2025 and 2027 as source.
- [ ] A public test family with planted defects.

If a result looks wrong on your family, in either direction, open an issue. That is the most useful feedback.

## Licence

MIT. See [LICENSE](LICENSE). Built by Mohd Yusuf.
