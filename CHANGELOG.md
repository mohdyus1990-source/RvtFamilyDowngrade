# Changelog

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
