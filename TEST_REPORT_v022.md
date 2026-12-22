# Test report - v0.2.2 (in progress)

## What was run

| Test | Where | Result |
|---|---|---|
| `python tests/test_verdict.py` - 50 planted defects + 7 overall-result cases | Offline, no Revit | 57 of 57 correct |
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
