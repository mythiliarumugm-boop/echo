# ADR 0002 — Skills as LLM tools, gated by risk tiers

- **Status:** Accepted
- **Date:** 2026-11-06

## Context
Echo must act on the computer: first by voice command, later autonomously. LLMs choose actions through tool or function calling. An agent that clicks and types needs strong guardrails.

## Decision
- Every action is a `Skill`: a function, a description, a JSON-schema for its parameters, and a `Risk` (`SAFE`, `CONFIRM` or `BLOCKED`).
- The registry is exported directly as the LLM's tool list. Adding a skill makes it available to the LLM with no other wiring.
- **All** skill execution goes through `ToolExecutor`, which consults `PermissionPolicy` and writes to the `echo.audit` logger.
- `CONFIRM` skills ask the user by voice. Without a confirmer they are refused, which is the safe default.
- Skills that open things use allow-lists (`WEBSITES`, `APPS`), never free-form paths, because the LLM chooses the arguments.

## Consequences
- The future agent reuses the same gate, so its safety does not depend on the agent code being correct.
- Code review rule: **no module outside `skills/` may perform side effects directly**, and nothing may call `skill.run()` except `ToolExecutor`.
