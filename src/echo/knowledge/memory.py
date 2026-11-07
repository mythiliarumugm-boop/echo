"""Personal facts: things the user explicitly asked Echo to remember.

Facts live in the same KnowledgeStore as files (kind = 'fact'), so the normal
retrieval finds them when relevant. They are stored as short self-contained
sentences, e.g. "The user's sister Priya's birthday is on 3 June."
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass

from echo.knowledge.embedder import Embedder
from echo.knowledge.store import KnowledgeStore

# Saved facts can later be sent to the cloud LLM as context, so never keep secrets.
_SECRET = re.compile(
    r"\b(password|passcode|pass code|pin|otp|cvv|card number|credit card|debit card|"
    r"account number|ifsc|aadhaar|aadhar|pan number|social security|ssn|secret key|api key)\b",
    re.IGNORECASE,
)
# "The password is in the blue notebook" is a location, not the secret itself.
_LOCATION_ONLY = re.compile(r"\b(is|are|kept|stored|written)\s+(in|on|under|inside|at)\b", re.I)

DUPLICATE_SIMILARITY = 0.95
FORGET_MIN_SIMILARITY = 0.60


@dataclass(frozen=True)
class Fact:
    uri: str
    text: str
    created: float


def looks_secret(text: str) -> bool:
    return bool(_SECRET.search(text)) and not _LOCATION_ONLY.search(text)


_IRREGULAR = {"is": "are", "has": "have", "was": "were", "does": "do", "goes": "go"}


def second_person(fact: str) -> str:
    """'The user parks on B2.' -> 'you park on B2.'  (facts are stored in the third person)"""
    if fact.startswith("The user's "):
        return "your " + fact[len("The user's "):]
    if not fact.startswith("The user "):
        return fact
    verb, _, rest = fact[len("The user "):].partition(" ")
    if verb in _IRREGULAR:
        verb = _IRREGULAR[verb]
    elif verb.endswith("ies") and len(verb) > 4:
        verb = verb[:-3] + "y"
    elif verb.endswith(("ches", "shes", "sses", "xes")):
        verb = verb[:-2]
    elif verb.endswith("s") and not verb.endswith("ss"):
        verb = verb[:-1]
    return f"you {verb} {rest}".strip()


class FactMemory:
    def __init__(self, store: KnowledgeStore, embedder: Embedder) -> None:
        self.store = store
        self.embedder = embedder

    def remember(self, fact: str) -> str:
        fact = " ".join(fact.split()).strip()
        if len(fact) < 3:
            return "There was nothing to remember."
        if looks_secret(fact):
            return ("Refused: that looks like a password, PIN or card/account number. Tell the "
                    "user you don't store secrets, but you can remember where they keep it.")
        vector = self.embedder.embed_documents([fact])[0]
        for hit in self.store.vector_search(vector, 3):
            if hit.kind == "fact" and hit.score >= DUPLICATE_SIMILARITY:
                return f"Already remembered: {hit.text}"
        uri = f"fact:{uuid.uuid4().hex[:12]}"
        self.store.upsert_source(uri, "fact", "saved fact", [(fact, "")], vector[None, :],
                                 mtime=time.time())
        return f"Saved: {fact}"

    def all(self) -> list[Fact]:
        facts = []
        for src in self.store.sources("fact"):
            row = self.store.db.execute(
                "SELECT text FROM chunks WHERE source_id = ? ORDER BY ord LIMIT 1", (src.id,)
            ).fetchone()
            if row:
                facts.append(Fact(src.uri, row[0], src.mtime))
        return sorted(facts, key=lambda f: f.created, reverse=True)

    def best_match(self, query: str) -> Fact | None:
        query = query.strip()
        if not query:
            return None
        # Meaning first; then exact words, because people say short things like
        # "forget the gym thing" that score low on similarity against a full sentence.
        hits = [h for h in self.store.vector_search(self.embedder.embed_query(query), 10)
                if h.kind == "fact" and h.score >= FORGET_MIN_SIMILARITY]
        if not hits:
            hits = [h for h in self.store.keyword_search(query, 10) if h.kind == "fact"]
        if not hits:
            return None
        return Fact(hits[0].uri, hits[0].text, 0.0)

    def forget(self, query: str) -> str:
        match = self.best_match(query)
        if match is None:
            return f"No saved fact matches {query!r}."
        self.store.delete_source(match.uri)
        return f"Forgotten: {match.text}"
