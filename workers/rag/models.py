"""Workflow and activity payloads. Plain dataclasses: Temporal's default converter handles them."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class IngestInput:
    path: str  # e.g. "Learning-Certification/01-cka/cheatsheet.md"
    content: str
    content_hash: str  # sha256 of content; unchanged documents are skipped


@dataclass
class IngestResult:
    path: str
    chunks: int
    skipped: bool


@dataclass
class AskInput:
    question: str
    top_k: int = 6
    # Below this cosine similarity the notes do not cover the question: answer "not found"
    # without calling the LLM instead of letting it guess. Measured: on-topic 0.66-0.79,
    # off-topic about 0.50 (docs/rag.md).
    min_score: float = 0.55
    # Reranking (rag/rerank.py), measured with eval/run_eval.py: at most this many chunks per
    # file (0 = no cap), and a lexical bonus for product/API names in the question (0 = off).
    max_per_file: int = 0
    keyword_boost: float = 0.0
    # Hybrid retrieval: vector + BM25 over CJK bigrams / Latin words, fused by RRF (rag/lexical.py).
    hybrid: bool = False
    # Query rewriting (rag/rewrite.py): the model restates the question in the notes' terms and
    # retrieval searches with both; helps paraphrased questions. Vector retrieval only.
    # On by default since the 2026-12-15 eval (docs/rag.md): correct 0.98 -> 1.00, no regressions.
    rewrite: bool = True
    # Knowledge-base scope: path prefixes to search (e.g. ["handbook/"]); empty = the whole index.
    # rag-api maps its model names to scopes (rag/api.py MODELS). Added 2026-12-17 after the golden
    # set showed generic study notes outranking the company handbook (docs/rag.md).
    scope: list[str] = field(default_factory=list)
    # Knowledge-base routing (rag/route.py) when no scope is given: an LLM picks handbook,
    # platform, notes or all. "filter" searches only the chosen knowledge base (whole index if it
    # finds nothing above min_score); "boost" searches both and adds route_boost to the chosen
    # knowledge base's ranking score. "" = off. The refusal gate always uses the raw cosine score.
    route: str = ""
    route_boost: float = 0.1


@dataclass
class Hit:
    path: str
    heading: str
    text: str
    score: float


@dataclass
class Retrieval:
    hits: list[Hit] = field(default_factory=list)
    best_score: float = 0.0  # best vector (cosine) score: the refusal gate


@dataclass
class Generation:
    answer: str
    model: str
    input_tokens: int
    output_tokens: int


@dataclass
class Source:
    ref: int
    path: str
    heading: str
    score: float


@dataclass
class AskResult:
    answer: str
    grounded: bool  # False when retrieval found nothing relevant and the LLM was not called
    sources: list[Source] = field(default_factory=list)
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    search_query: str = ""  # the rewritten query, when rewriting was on and succeeded
    route: str = ""  # the knowledge base the router picked, when routing was on


@dataclass
class PruneInput:
    prefix: str  # e.g. "Learning-Certification"; only paths under it are touched
    keep: list[str] = field(default_factory=list)  # full paths that stay


@dataclass
class PruneResult:
    removed: list[str] = field(default_factory=list)
