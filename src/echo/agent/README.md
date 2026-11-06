# `echo.agent` — autonomous desktop agent (planned, Phase 5)

Nothing here runs yet. This folder exists so the boundaries are fixed before anyone writes code.

## Planned modules

| Module | Responsibility |
|---|---|
| `perception.py` | Capture the screen (screenshot + accessibility tree) and describe it for the model |
| `planner.py` | Turn a goal ("file my receipts from Downloads into the Expenses folder") into steps |
| `loop.py` | Observe → plan → act → verify, with a hard step budget and a stop/kill word |
| `skills/` | Screen-control skills (`click`, `type_text`, `press_keys`, `focus_window`) registered in the normal `SkillRegistry` |

## Rules this package must follow

1. **Never touch the OS directly.** Every action goes through `ToolExecutor`, so `PermissionPolicy` and the audit log apply.
2. **Screen-control skills default to `Risk.CONFIRM`.** They only drop to `SAFE` for an allow-list the user approves.
3. **The user can always interrupt.** Saying "Echo, stop" or pressing the hotkey ends the loop at once.
4. **Step budget.** Each task has a maximum number of actions, and going over it ends the task and reports back.
