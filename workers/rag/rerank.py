"""Post-retrieval reranking: pure functions, unit-tested without a database.

Vector search alone has two measured weaknesses on the study notes (docs/rag.md, Evaluation):
- one long note fills several of the top_k slots with neighbouring chunks;
- a concept shared by two products ranks the wrong product first (CodeDeploy blue/green vs
  Kubernetes blue-green), because the embedding matches the pattern, not the product name.

`diversify` caps chunks per file; `keyword_scores` adds a small lexical bonus for product and
API names that literally appear in the question. Both work on an over-fetched candidate list.
The refusal threshold still uses the raw cosine score, so neither can let an off-topic question
through.
"""

from __future__ import annotations

import re

from .models import Hit

# Latin-script terms of 3+ chars: product, API and CLI names in otherwise Chinese questions.
_TERM = re.compile(r"[A-Za-z][A-Za-z0-9+./-]{2,}")
_STOP = {
    "the", "and", "for", "how", "what", "why", "when", "which", "with", "between", "difference",
    "does", "should", "can", "could", "would", "before", "after", "into", "from", "that", "this",
    "are", "is", "an", "another", "quickly", "check", "use", "using", "about", "there", "their",
    "kubernetes", "k8s", "aws",  # present in thousands of chunks: no signal
}


def query_terms(question: str) -> list[str]:
    terms = []
    for t in _TERM.findall(question):
        t = t.strip("./-").lower()
        if len(t) >= 3 and t not in _STOP and t not in terms:
            terms.append(t)
    return terms


def keyword_scores(question: str, hits: list[Hit], boost: float) -> list[float]:
    """Rank score = cosine + boost x share of query terms present in the chunk's heading or text."""
    terms = query_terms(question)
    if boost <= 0 or not terms:
        return [h.score for h in hits]
    out = []
    for h in hits:
        hay = f"{h.heading}\n{h.text}".lower()
        out.append(h.score + boost * sum(t in hay for t in terms) / len(terms))
    return out


def diversify(ranked: list[Hit], top_k: int, max_per_file: int) -> list[Hit]:
    """Take hits in rank order, at most max_per_file per path (0 = no cap)."""
    if max_per_file <= 0:
        return ranked[:top_k]
    taken: dict[str, int] = {}
    out = []
    for h in ranked:
        if taken.get(h.path, 0) < max_per_file:
            out.append(h)
            taken[h.path] = taken.get(h.path, 0) + 1
            if len(out) == top_k:
                break
    return out


def rerank(question: str, candidates: list[Hit], top_k: int, max_per_file: int = 0,
           keyword_boost: float = 0.0, prefer: list[str] | None = None,
           prefer_boost: float = 0.0) -> list[Hit]:
    """Rank by cosine + keyword bonus + prefer_boost for paths under a preferred prefix (the
    knowledge base the router picked). Ranking only: hits keep their raw cosine score."""
    scores = keyword_scores(question, candidates, keyword_boost)
    if prefer and prefer_boost > 0:
        pre = tuple(p for p in prefer if p)
        scores = [s + prefer_boost if pre and h.path.startswith(pre) else s
                  for s, h in zip(scores, candidates)]
    order = sorted(range(len(candidates)), key=lambda i: scores[i], reverse=True)
    return diversify([candidates[i] for i in order], top_k, max_per_file)
