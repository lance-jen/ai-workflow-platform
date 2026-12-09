from rag.chunking import MAX_CHARS, chunk_markdown, embedding_text


def test_headings_become_paths():
    md = "# CKA\n\nintro text that is long enough to keep around.\n\n## etcd\n\n" + "backup with etcdctl snapshot save. " * 3
    chunks = chunk_markdown(md)
    assert [c.heading for c in chunks] == ["CKA", "CKA > etcd"]


def test_code_fence_is_not_split_and_hash_inside_is_not_heading():
    code = "```bash\n# not a heading\n" + "kubectl get pods\n" * 20 + "```"
    chunks = chunk_markdown("# Lab\n\n" + code)
    assert len(chunks) == 1
    assert chunks[0].heading == "Lab"
    assert "# not a heading" in chunks[0].text


def test_long_sections_are_packed_under_limit():
    para = "word " * 100  # ~500 chars
    chunks = chunk_markdown("# T\n\n" + "\n\n".join([para] * 10))
    assert len(chunks) > 1
    assert all(len(c.text) <= MAX_CHARS for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_tiny_sections_dropped():
    assert chunk_markdown("# Only heading\n\n## Another\n\nok") == []


def test_embedding_text_has_location():
    [c] = chunk_markdown("# A\n\n" + "content " * 10)
    assert embedding_text("notes/a.md", c).startswith("notes/a.md | A\n")
