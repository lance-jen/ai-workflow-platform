"""Lexical (BM25) side of hybrid retrieval: pure functions, unit-tested without a database.

Why not Postgres full-text search: its parsers do not segment Chinese, and ts_rank has no IDF.
Instead every chunk stores its distinct tokens in a `text[]` column with a GIN index:
- Latin-script words (product, API and CLI names), lowercased;
- overlapping CJK bigrams, the usual dictionary-free way to index Chinese ("節點維護" ->
  "節點", "點維", "維護").
The database finds candidate chunks with `lex && query_terms` and an IDF-weighted overlap;
BM25 (term frequency, length normalisation) is then computed here on those candidates, and
`rrf` fuses the BM25 ranking with the vector ranking.
"""

from __future__ import annotations

import math
import re
from collections import Counter

_LATIN = re.compile(r"[a-z0-9]+(?:[._+-][a-z0-9]+)*")
_CJK_RUN = re.compile(r"[㐀-䶿一-鿿豈-﫿]+")
_STOP = {
    "the", "and", "for", "how", "what", "why", "when", "which", "with", "between", "does", "should",
    "can", "could", "would", "before", "after", "into", "from", "that", "this", "are", "is", "an",
    "to", "of", "in", "on", "or", "a", "be", "do", "it", "its", "my", "we", "you", "if", "as", "at",
}


def tokens(text: str) -> list[str]:
    """All tokens with repetition (for term frequency and document length)."""
    text = text.lower()
    out = [t for t in _LATIN.findall(text) if len(t) >= 2 and t not in _STOP]
    for run in _CJK_RUN.findall(text):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i:i + 2] for i in range(len(run) - 1))
    return out


def lexemes(text: str) -> list[str]:
    """Distinct tokens, sorted: what the `lex` column stores."""
    return sorted(set(tokens(text)))


def idf(df: int, n: int) -> float:
    return math.log(1 + (n - df + 0.5) / (df + 0.5))


def select_query_terms(df: dict[str, int], n: int, max_df_ratio: float = 0.1,
                       max_terms: int = 16) -> list[str]:
    """Drop terms absent from the corpus or too common to discriminate; keep the rarest."""
    usable = [t for t, d in df.items() if 0 < d <= max_df_ratio * n]
    return sorted(usable, key=lambda t: (df[t], t))[:max_terms]


def bm25(query_terms: list[str], doc_text: str, df: dict[str, int], n: int, avgdl: float,
         k1: float = 1.2, b: float = 0.75) -> float:
    tf = Counter(tokens(doc_text))
    dl = sum(tf.values()) or 1
    score = 0.0
    for t in query_terms:
        f = tf.get(t, 0)
        if f:
            score += idf(df[t], n) * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / max(avgdl, 1.0)))
    return score


def rrf(rankings: list[list[str]], k: int = 60) -> list[str]:
    """Reciprocal rank fusion: sum of 1/(k + rank) over the rankings each key appears in."""
    score: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            score[key] = score.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(score, key=lambda key: (-score[key], key))
