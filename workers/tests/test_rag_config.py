"""Model and dimension settings: a wrong embedding size fails loudly instead of corrupting the index."""
from types import SimpleNamespace

import pytest
from temporalio.exceptions import ApplicationError

from rag import activities as acts


class FakeEmbeddings:
    def __init__(self, dim):
        self.dim, self.calls = dim, []

    async def create(self, model, input):
        self.calls.append(model)
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.0] * self.dim) for _ in input])


async def test_embedding_dimension_must_match_the_index():
    ok = acts.RagActivities(SimpleNamespace(embeddings=FakeEmbeddings(acts.EMBED_DIM)), pool=None)
    assert len((await ok._embed(["a"]))[0]) == acts.EMBED_DIM
    bad = acts.RagActivities(SimpleNamespace(embeddings=FakeEmbeddings(768)), pool=None)
    with pytest.raises(ApplicationError) as e:
        await bad._embed(["a"])
    assert e.value.non_retryable and e.value.type == "EmbeddingDimensionMismatch"


def test_defaults_match_the_litellm_aliases():
    assert (acts.CHAT_MODEL, acts.EMBED_MODEL, acts.EMBED_DIM) == ("qwen3-8b", "bge-m3", 1024)
