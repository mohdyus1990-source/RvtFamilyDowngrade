# Test report - v0.2.2 (in progress)

## What was run

| Test | Where | Result |
|---|---|---|
| `python tests/test_verdict.py` - 63 planted defects + 7 overall-result cases | Offline, no Revit | 70 of 70 correct |
| `py_compile` on every module | Offline | OK |

Planted defects and the severity each one got are printed by the test (wrong or missing connector, connector
moved / flipped / wrong system / flow / shape, missing parameter, changed GUID, lost formula, lost link, lost
driving dimension, lost lock, wrong or moved nested type, missing type, type that does not flex, legacy package,
no types tested).

## What was NOT run

- **Nothing in this version has run inside Revit yet.** Revit was not reachable in this session.
- The new measurements (connector direction, shape, system, flow; nested instance transforms; parameter facts)
  are unverified against the real API. `RBS_PIPE_FLOW_DIRECTION_PARAM` / `RBS_DUCT_FLOW_DIRECTION_PARAM` on a
  family connector is an assumption to confirm.
- The four manufacturer families have not been rebuilt with 0.2.2.
- No real fixture families with planted defects (only the logic was tested with made-up measurements).
- Revit 2023 target: never tested by this project. Revit 2024 target: tested up to 0.2.1 only.
- Flex test, connection test and the result window do not exist yet. No screenshots.

## Review fixes (Codex, 22 Dec)

| Gap | Fix | Tests |
|---|---|---|
| Unreadable connector flow or position escaped the verdict | Unread in the original = NOT CHECKED; unread after the rebuild = FAIL; such a connector is not counted as verified. Flow is expected only on pipe and duct connectors. | 5 |
| Missing value for an existing parameter skipped silently | FAIL for a driving parameter, WARNING otherwise (also text values); NOT CHECKED if parameters could not be read | 4 |
| A single wrongly named type accepted by fallback | Fallback removed, except for a source family with no named type | 2 |
| A crashed check hid recorded rebuild failures behind NOT CHECKED | Recorded failures are always applied: FAIL wins | 2 |

## First live run - 23 Dec 2026 (Revit 2026.4 export, Revit 2024.3 rebuild, in memory, nothing saved)

Four manufacturer families (BIMobject). Export: no errors. All new measurements were readable
(connector position / direction / shape / system, nested transforms, parameter facts). Flow direction is still
unconfirmed: these families have no pipe or duct connectors.

Bug found and fixed: `flex_repair` crashed on a sort (`'<' not supported between 'bool' and 'str'`).

| Family | 0.2.1 said | 0.2.2 says | Critical differences found |
|---|---|---|---|
| OS2 30,60,90A PSU | WARN | FAIL | 60A and 90A types: geometry grows to one side (0.33 / 0.98 ft off the origin), logo and both connectors do not follow; conduit connector at the origin in every type, original is offset; 2 driving dimensions (SlotOnDepth) removed; shared parameter "Voltage" not created |
| OS2 Controller | WARN | FAIL | shared parameter "Voltage" not created (name taken by a built-in parameter of the 2024 template) |
| OS2 MCP | FAIL | FAIL | STANDARD type volume 0.0127 -> 0.0117 ft3; 3 driving dimensions removed (NominalWidth, TextOffset, MCPBody); "Voltage" |
| Standard AT12 | WARN | FAIL | shared parameter "Voltage" not created |

So 0.2.1 passed three families that have real defects. None of the four is usable as rebuilt yet.
Not run yet: saved-file check through the button, Revit 2023, fixtures, flex test, connection test, result window.
