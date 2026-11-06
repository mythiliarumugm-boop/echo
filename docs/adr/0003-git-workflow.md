# ADR 0003 — GitHub Flow with protected `main` and semantic versioning

- **Status:** Accepted
- **Date:** 2026-11-06

## Context
The project needs a git workflow that keeps the assistant runnable at all times, scales from one developer to a small team, and supports versioned releases that line up with the roadmap phases.

## Options considered
- **GitFlow** (`develop`, `release/*`, `hotfix/*`): too much ceremony for a single desktop app with no parallel release lines.
- **Trunk-based with direct commits:** fast, but there's no review gate, which is risky once the agent can act on the machine.
- **GitHub Flow plus tags** ✅: short-lived branches off `main`, a PR with CI for each change, squash merge, and a semver tag at each milestone.

## Decision
See [CONTRIBUTING.md](../../CONTRIBUTING.md) for the exact rules: branch naming, Conventional Commits, PR checklist, protection settings, and release tagging.

## Consequences
- `main` is always green and runnable. History is linear, with one commit per PR.
- Roadmap phases map to minor versions (`v0.3.0` = cloud brain, and so on). `v1.0.0` = the agent.
- If a long-lived parallel line is ever needed (for example LTS support), revisit this ADR.
