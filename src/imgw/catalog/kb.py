from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_WORD_RE = re.compile(r"[a-z0-9_.-]+|[\u4e00-\u9fff]+", re.IGNORECASE)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass(frozen=True)
class KBChunk:
    chunk_id: str
    source_file: str
    heading: str
    content: str

    @property
    def citation(self) -> str:
        return f"{self.source_file}#{self.heading}"


@dataclass(frozen=True)
class KBHit:
    chunk: KBChunk
    score: float


def _tokens_lexical(text: str) -> list[str]:
    out: list[str] = []
    for raw in _WORD_RE.findall(text.lower()):
        if _CJK_RE.fullmatch(raw):
            out.extend(list(raw))
            if len(raw) >= 2:
                out.extend(raw[i : i + 2] for i in range(len(raw) - 1))
        else:
            out.append(raw)
    return out


def load_kb_chunks(kb_dir: Path | str) -> list[KBChunk]:
    root = Path(kb_dir)
    if not root.exists():
        return []
    chunks: list[KBChunk] = []
    for md in sorted(root.rglob("*.md")):
        rel = md.relative_to(root).as_posix()
        heading = md.stem
        buf: list[str] = []
        idx = 0
        for line in md.read_text(encoding="utf-8").splitlines():
            m = _HEADING_RE.match(line.strip())
            if m:
                body = "\n".join(buf).strip()
                if body:
                    idx += 1
                    chunks.append(KBChunk(f"{rel}::{idx}", rel, heading, body))
                heading = m.group(2).strip()
                buf = [line]
            else:
                buf.append(line)
        tail = "\n".join(buf).strip()
        if tail:
            idx += 1
            chunks.append(KBChunk(f"{rel}::{idx}", rel, heading, tail))
    return chunks


class HybridKBRetriever:
    """Zero-dependency BM25 + TF-IDF Cosine + RRF retriever for product/policy FAQs."""

    def __init__(self, chunks: list[KBChunk]) -> None:
        self.chunks = list(chunks)
        self._docs: list[Counter[str]] = []
        self._df: Counter[str] = Counter()
        self._lens: list[int] = []
        for ch in self.chunks:
            toks = _tokens_lexical(f"{ch.heading}\n{ch.content}")
            c = Counter(toks)
            self._docs.append(c)
            self._lens.append(len(toks))
            for t in c:
                self._df[t] += 1
        self._avg_dl = (sum(self._lens) / len(self._lens)) if self._lens else 1.0
        n = len(self.chunks)
        self._idf = (
            {t: math.log((n + 1) / (df + 1)) + 1.0 for t, df in self._df.items()} if n else {}
        )
        self._vecs = [self._to_vec(c) for c in self._docs]

    def _to_vec(self, counts: Counter[str]) -> dict[str, float]:
        vec = {t: (1.0 + math.log(f)) * self._idf.get(t, 1.0) for t, f in counts.items() if f > 0}
        norm = math.sqrt(sum(v * v for v in vec.values()))
        return {k: v / norm for k, v in vec.items()} if norm > 0 else {}

    def search(self, query: str, *, top_k: int = 2, min_bm25: float = 1.5) -> list[KBHit]:
        if not self.chunks or not query.strip():
            return []
        q_toks = _tokens_lexical(query)
        q_set = set(q_toks)
        n = len(self.chunks)

        bm25 = [0.0] * n
        for tok in q_set:
            df = self._df.get(tok, 0)
            if df == 0:
                continue
            idf = math.log((n - df + 0.5) / (df + 0.5) + 1.0)
            for i, doc in enumerate(self._docs):
                tf = doc.get(tok, 0)
                if tf:
                    denom = tf + 1.5 * (0.25 + 0.75 * (self._lens[i] / self._avg_dl))
                    bm25[i] += idf * (tf * 2.5 / denom)

        q_vec = self._to_vec(Counter(q_toks))
        vec_scores = [
            sum(w * dv.get(t, 0.0) for t, w in q_vec.items()) if dv else 0.0 for dv in self._vecs
        ]

        bm_rank = [
            i for i in sorted(range(n), key=lambda x: bm25[x], reverse=True) if bm25[i] >= min_bm25
        ]
        vec_rank = [
            i
            for i in sorted(range(n), key=lambda x: vec_scores[x], reverse=True)
            if vec_scores[i] > 0.12
        ]
        if not bm_rank:
            return []

        rrf: dict[int, float] = {}
        for r, i in enumerate(bm_rank, 1):
            rrf[i] = rrf.get(i, 0.0) + 1.0 / (60 + r)
        for r, i in enumerate(vec_rank, 1):
            rrf[i] = rrf.get(i, 0.0) + 1.0 / (60 + r)

        ordered = sorted(rrf.items(), key=lambda kv: (kv[1], bm25[kv[0]]), reverse=True)
        return [KBHit(chunk=self.chunks[i], score=round(sc, 6)) for i, sc in ordered[:top_k]]
