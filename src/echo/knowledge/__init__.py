"""Personal knowledge (RAG): a local index of your files, facts and past conversations.

Everything lives in one SQLite file (data/echo.db) and embeddings are computed on
this PC, so documents are never uploaded to be indexed. See ADR 0004.

    python -m echo.knowledge ingest     # index the knowledge folder (incremental)
    python -m echo.knowledge stats
    python -m echo.knowledge search "notice period"
"""
