# RvtFamilyDowngrade

**Rebuild Revit families in an older Revit version.** Revit can't save a family back to an older release.
RvtFamilyDowngrade works around that: it reads the family in the newer Revit, writes everything it needs to
a version-neutral package, and rebuilds the family from scratch in the older Revit, nested families included.

| | |
|---|---|
| Export from | Revit 2025, 2026, 2027 |
| Rebuild in | Revit 2023, 2024 |
| Runs on | [pyRevit](https://github.com/pyrevitlabs/pyRevit) 5 or later (CPython 3 engine) |
| Version | 0.1.1 (early release) |

## How it works

1. **Export Family** (Revit 2025-2027): pick the open family, one or more `.rfa` files, or a folder of them.
   Each family and its whole nested tree goes into a `<Family>_RFD` folder plus one `<Family>_RFD.zip`.
   Source files are opened read-only in memory and never saved or changed.
2. Send the `.zip` to whoever needs the older version.
3. **Rebuild Family** (Revit 2023-2024): pick the `.zip` (or a folder of packages for a batch).
   The master family is rebuilt with every nested family loaded inside it and saved to `<Family>_R2024\`,
   with a copy of each nested family in `Nested\` and a report in `RFD_report.txt`.

Send the rebuilt master `.rfa` to anyone on that version. The nested families are already inside it.

## What is rebuilt

- Solid and void forms: extrusions, blends, revolutions, sweeps, swept blends
- Family parameters: types and values, formulas, instance/type, groups, **shared parameters with their original GUIDs**
- Lookup (size) tables, exported from the source family and embedded again
- Reference planes (names, *Is Reference*, defines origin, pinned) and reference lines
- Nested families: position, rotation, tilt, hosting on reference planes / reference lines / faces, parameter links
- Locks and alignments, labelled linear dimensions, labelled angular dimensions (e.g. a rotation rig on a reference line)
- MEP connectors: pipe, duct, electrical, conduit, with sizes, system classification and parameter links
- Visibility settings, subcategories, materials, model and symbolic lines
- Family category, work-plane-based / always-vertical / shared flags, length units

## Known limits (v0.1)

These are written to `RFD_report.txt` for every family:

- **Sketch-internal dimensions are not rebuilt.** Profile sketches come across exactly as drawn but do not flex.
  Rigs built from locked reference planes and labels do flex.
- **Arrays are rebuilt as fixed geometry.** Nested families that use arrays are exported once per distinct
  instance setting, so each placement still looks right.
- **Connectors hosted on a work plane** are placed on a tiny hidden disk, because the 2023/2024 API can only
  host a connector on a face.
- **Mirrored nested instances** are rebuilt rotated. That looks the same when the family is symmetric.
- Free-form, DirectShape and imported geometry, sweeps that use profile families, radial dimension labels and
  EQ constraints are not rebuilt yet.
- Annotation families (tags, symbols) and hosted families (wall/ceiling/face based) are not tested yet.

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

The rebuilt family is a new family drawn to match the original. Open it, flex the key parameters and compare it
with the original before you use it on a project. The report lists everything that was simplified or skipped.

## Roadmap

This is an early release. Geometry and nested families come across, but the rebuild report can still list
gaps, such as a parameter-to-connector link that could not be restored, skipped sketch dimensions, or an array
rebuilt as fixed geometry. A family can look right in 3D and still behave differently when you change a type
or connect it to a system. The next versions aim to catch that for you:

- [x] **Flex test (0.2):** export records each type's size, volume and parameter values; rebuild cycles every
      type and compares.
- [x] **Connector check (0.2):** connector count and size compared with the original.
- [x] **Clear verdict (0.2):** a PASS / WARN / FAIL line per family at the top of the report.
- [ ] **Connector flow direction and system type** in the check.
- [ ] **Fewer skipped sketch dimensions** and parametric arrays rebuilt as arrays.

Tell us what you check first on a rebuilt family: open an issue. That decides what gets built first.

## Licence

MIT. See [LICENSE](LICENSE). Built by Mohd Yusuf.
