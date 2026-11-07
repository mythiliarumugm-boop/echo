# ADR 0004 — Local knowledge store: SQLite + sqlite-vec + FTS5, local embeddings

- **Status:** Accepted (subject to spike 2.0 confirming that `sqlite-vec` loads on Windows Python 3.14)
- **Date:** 2026-11-06

## Context
Phase 2 adds retrieval-augmented generation over the user's files, the facts they tell Echo, and past conversations. Data volume is personal-scale: thousands to tens of thousands of chunks. The user accepted that retrieved snippets go to a free cloud LLM, but whole files should not leave the PC.

## Options considered
| Option | Verdict |
|---|---|
| ChromaDB | Capable, but a heavy dependency tree for this scale |
| LanceDB | Good, and it's the fallback if `sqlite-vec` fails |
| Hosted vector DB (Pinecone etc.) | Would upload personal data and needs another account. Rejected |
| **SQLite + sqlite-vec + FTS5** ✅ | One file, no server, vector and keyword search together, plain SQL for facts and conversations |

Embeddings: **fastembed with `BAAI/bge-small-en-v1.5`**, run locally on CPU through ONNX. Cloud embeddings are rejected because they would upload every file.

## Decision
- All knowledge lives in `data/echo.db`, which is git-ignored.
- Hybrid retrieval: vector and BM25 results merged with Reciprocal Rank Fusion.
- `Embedder` and `KnowledgeStore` are protocols, so either can be replaced without touching the brain.

## Consequences
- Back up the whole knowledge base by copying one file.
- Changing the embedding model requires a re-index. The store records the model name and refuses to mix models.
