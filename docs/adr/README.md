# Architecture Decision Records

These are short records of decisions that shape the codebase. Add a new numbered file (`NNNN-title.md`) whenever you make a structural choice someone might later ask "why?" about. Never edit an accepted ADR. Supersede it with a new one instead.

| # | Decision | Status |
|---|---|---|
| [0001](0001-modular-provider-architecture.md) | Modular, provider-agnostic architecture | Accepted |
| [0002](0002-skills-as-tools-with-risk-tiers.md) | Skills as LLM tools, gated by risk tiers | Accepted |
| [0003](0003-git-workflow.md) | GitHub Flow with protected `main` and semver | Accepted |
| [0004](0004-local-knowledge-store.md) | Local knowledge store: SQLite + sqlite-vec + FTS5, local embeddings | Accepted (pending spike) |
| [0005](0005-speech-recognition-stack.md) | Silero VAD + Groq Whisper with local fallback | Accepted |
