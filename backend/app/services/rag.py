"""Policy RAG (R5): load -> chunk by numbered section -> embed -> retrieve.

No vector DB needed for 10-20 documents: a numpy matrix + cosine similarity is
fast, simple and easy to explain. Every chunk keeps doc_id, version, section,
category and status, so results can be filtered and cited.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Protocol

import numpy as np

from app.domain import PolicyChunk
from app.services.usage import CallContext, UsageLogger

SECTION_RE = re.compile(r"^##\s+(\d+)\.\s+(.+)$", re.MULTILINE)


class Embedder(Protocol):
    model_name: str

    def embed(self, texts: list[str]) -> np.ndarray: ...      # shape (n, d), L2-normalised

    def count_tokens(self, texts: list[str]) -> int: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str = "all-MiniLM-L6-v2"):
        from sentence_transformers import SentenceTransformer   # imported lazily (slow import)
        self.model_name = model_name
        self.model = SentenceTransformer(model_name)

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype=np.float32)

    def count_tokens(self, texts: list[str]) -> int:
        return sum(len(ids) for ids in self.model.tokenizer(texts)["input_ids"])


def parse_policy(path: Path) -> list[PolicyChunk]:
    raw = path.read_text(encoding="utf-8")
    header, _, body = raw.partition("\n---\n")
    meta = dict(line.split(":", 1) for line in header.strip().splitlines() if ":" in line)
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    matches = list(SECTION_RE.finditer(body))
    chunks = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        chunks.append(PolicyChunk(
            doc_id=meta["doc_id"], title=meta["title"], version=int(meta["version"]),
            category=meta["category"], status=meta.get("status", "active"),
            section=m.group(1), section_title=m.group(2).strip(),
            text=body[m.end():end].strip(),
        ))
    return chunks


def load_policies(policy_dir: Path) -> list[PolicyChunk]:
    chunks: list[PolicyChunk] = []
    for path in sorted(policy_dir.glob("*.md")):
        chunks.extend(parse_policy(path))
    return chunks


class PolicyIndex:
    def __init__(self, chunks: list[PolicyChunk], embedder: Embedder, usage: UsageLogger | None = None):
        self.chunks = chunks
        self.embedder = embedder
        self.usage = usage
        texts = [self._chunk_text(c) for c in chunks]
        self.matrix = embedder.embed(texts) if texts else np.zeros((0, 1), dtype=np.float32)

    @staticmethod
    def _chunk_text(c: PolicyChunk) -> str:
        # Title + section title are included so short sections still embed well.
        return f"{c.title}. {c.section_title}. {c.text}"

    def search(self, query: str, categories: set[str], k: int = 4, min_score: float = 0.2,
               ctx: CallContext | None = None) -> list[tuple[PolicyChunk, float]]:
        """Return up to k ACTIVE chunks in the given categories, best first."""
        start = time.perf_counter()
        q = self.embedder.embed([query])[0]
        if self.usage:
            self.usage.log(ctx=ctx, stage="rag_embedding", model=self.embedder.model_name,
                           prompt_tokens=self.embedder.count_tokens([query]), completion_tokens=0,
                           latency_ms=int((time.perf_counter() - start) * 1000))
        scores = self.matrix @ q
        results = []
        for idx in np.argsort(-scores):
            c = self.chunks[idx]
            if c.status != "active" or c.category not in categories:
                continue          # superseded versions and other categories are never used
            if scores[idx] < min_score:
                break
            results.append((c, float(scores[idx])))
            if len(results) == k:
                break
        return results

    def sections_of(self, doc_id: str) -> list[PolicyChunk]:
        return [c for c in self.chunks if c.doc_id == doc_id and c.status == "active"]
