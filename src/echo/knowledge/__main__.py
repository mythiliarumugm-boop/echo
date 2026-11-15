"""python -m echo.knowledge ingest | stats | search "query" """

from __future__ import annotations

import argparse
import dataclasses
import sys
import time

from echo.config import KnowledgeConfig, load_settings, resolve_path


def open_store(cfg: KnowledgeConfig):
    from echo.knowledge.embedder import FastEmbedEmbedder
    from echo.knowledge.store import KnowledgeStore

    embedder = FastEmbedEmbedder(cfg.embed_model, resolve_path(cfg.model_cache))
    store = KnowledgeStore(resolve_path(cfg.db_path), embedder.name, embedder.dim)
    return store, embedder


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m echo.knowledge")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ing = sub.add_parser("ingest", help="index the knowledge folder (only changed files)")
    ing.add_argument("--folder", help="override [knowledge].folder")
    sub.add_parser("stats", help="what's in the index")
    se = sub.add_parser("search", help="preview what the index finds for a question")
    se.add_argument("query", nargs="+")
    se.add_argument("-k", type=int, default=5)
    args = parser.parse_args(argv)

    cfg = load_settings().knowledge
    store, embedder = open_store(cfg)
    try:
        if args.cmd == "ingest":
            from echo.app import build_files, index_folders
            from echo.skills.base import SkillRegistry

            settings = load_settings()
            if args.folder:
                settings = dataclasses.replace(
                    settings, knowledge=dataclasses.replace(cfg, folder=args.folder))
            access = build_files(settings, SkillRegistry())
            where = [str(resolve_path(settings.knowledge.folder))]
            if access is not None and settings.files.index_in_place:
                where += [access.label(r) for r in access.roots]
            print("Indexing (in place, private files skipped): " + ", ".join(where))
            t = time.perf_counter()
            report = index_folders(settings, store, embedder, access, progress=print)
            for name, reason in report.skipped:
                print(f"  skipped {name}: {reason}")
            print(f"Done in {time.perf_counter() - t:.1f}s: {report.summary()}")
        elif args.cmd == "stats":
            s = store.stats()
            print(f"{store.path}\n  files {s['files']}, facts {s['facts']}, "
                  f"past conversations {s['episodes']}, chunks {s['chunks']}")
            for src in store.sources("file"):
                print(f"  - {src.title}")
        else:
            query = " ".join(args.query)
            t = time.perf_counter()
            vec = store.vector_search(embedder.embed_query(query), args.k)
            kw = store.keyword_search(query, args.k)
            ms = (time.perf_counter() - t) * 1000
            print(f"Meaning matches ({ms:.0f} ms total):")
            for h in vec:
                print(f"  {h.score:.2f}  {h.title} [{h.location}]  {h.text[:90]!r}")
            print("Keyword matches:")
            for h in kw:
                print(f"  {h.score:5.2f}  {h.title} [{h.location}]  {h.text[:90]!r}")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
