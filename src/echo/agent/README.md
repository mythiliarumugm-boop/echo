# `echo.agent` — autonomous desktop agent (Phase 5: 5.1–5.4 built, 5.5 evaluation pending)

Plan: [docs/phases/PHASE_5_PLAN.md](../../../docs/phases/PHASE_5_PLAN.md). Try it: `python -m echo.agent screen`.

## Planned modules

| Module | Responsibility |
|---|---|
| `perception.py` ✅ | Read the active window (UI Automation) into a numbered list for the model; hide secrets; screenshot fallback (never for private windows) |
| `loop.py` ✅ | One task: the model plans, looks, acts and checks, step by step. Stop, budgets, waiting while you use the PC, rate-limit waits, old screen readings dropped |
| `control.py` ✅ | Stopping a task from any thread: the hotkey, and "Echo, stop" heard offline while the task runs |
| `task.py` ✅ | `do_task_on_screen`, the only screen skill the main conversation sees |
| `actions.py` ✅ | The hands: mouse, keys, typing, scrolling, switching windows. Stop (`FocusLost`) if the window Echo looked at is no longer in front |
| `guard.py` ✅ | Safe / ask / blocked for each screen action (risky buttons and keys, password and card fields, private, installer and security windows, autonomy levels) |
| `skills.py` ✅ | `look_at_screen`, `click_element`, `type_text`, `press_keys`, `scroll_screen`, `focus_window`, offered only inside a task. Windows open before the task are off limits unless you say yes (rule 7) |

## Rules this package must follow

1. **Never touch the OS directly.** Every action goes through `ToolExecutor`, so `PermissionPolicy` and the audit log apply.
2. **Every action goes through `guard.py`.** Risky steps ask, blocked contexts refuse, and the autonomy level (`[agent].autonomy`) decides whether ordinary steps ask too.
3. **The user can always interrupt.** Saying "Echo, stop" or pressing the hotkey ends the loop at once.
4. **Secrets and private windows.** Screen text goes through `redact()`; `Screen.private` windows are never screenshotted.
5. **Step budget.** Each task has a maximum number of actions, and going over it ends the task and reports back.
