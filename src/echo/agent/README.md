# `echo.agent` — autonomous desktop agent (Phase 5, in progress)

Plan: [docs/phases/PHASE_5_PLAN.md](../../../docs/phases/PHASE_5_PLAN.md). Try it: `python -m echo.agent screen`.

## Planned modules

| Module | Responsibility |
|---|---|
| `perception.py` ✅ | Read the active window (UI Automation) into a numbered list for the model; hide secrets; screenshot fallback (never for private windows) |
| `planner.py` | Turn a goal ("file my receipts from Downloads into the Expenses folder") into steps |
| `loop.py` | Observe → plan → act → verify, with a hard step budget and a stop/kill word |
| `actions.py` ✅ | The hands: mouse, keys, typing, scrolling, switching windows. Stop (`FocusLost`) if the window Echo looked at is no longer in front |
| `guard.py` ✅ | Safe / ask / blocked for each screen action (risky buttons and keys, password and card fields, private, installer and security windows, autonomy levels) |
| `skills.py` ✅ | `look_at_screen`, `click_element`, `type_text`, `press_keys`, `scroll_screen`, `focus_window`, registered in the normal `SkillRegistry` |

## Rules this package must follow

1. **Never touch the OS directly.** Every action goes through `ToolExecutor`, so `PermissionPolicy` and the audit log apply.
2. **Screen-control skills default to `Risk.CONFIRM`.** They only drop to `SAFE` for an allow-list the user approves.
3. **The user can always interrupt.** Saying "Echo, stop" or pressing the hotkey ends the loop at once.
4. **Secrets and private windows.** Screen text goes through `redact()`; `Screen.private` windows are never screenshotted.
5. **Step budget.** Each task has a maximum number of actions, and going over it ends the task and reports back.
