from rag.activities import merge_hits
from rag.models import Hit
from rag.rewrite import MAX_LEN, clean


def test_clean_takes_first_line_and_strips_labels_and_quotes():
    assert clean("查詢：「PodDisruptionBudget drain」\n解釋……", "q") == "PodDisruptionBudget drain"
    assert clean("<think>hmm</think>\n\nNetworkPolicy default deny", "q") == "NetworkPolicy default deny"


def test_clean_rejects_empty_or_echo_and_caps_length():
    assert clean("", "q") == ""
    assert clean("  same question ", "same question") == ""
    assert len(clean("x" * 500, "q")) == MAX_LEN


def test_merge_hits_keeps_best_score_per_chunk():
    a1, a2, b = Hit("a.md", "A", "t", 0.6), Hit("a.md", "A", "t", 0.8), Hit("b.md", "B", "u", 0.7)
    assert [(h.path, h.score) for h in merge_hits([a1, b, a2])] == [("a.md", 0.8), ("b.md", 0.7)]


def test_like_patterns_escape_and_default_to_everything():
    from rag.activities import like_patterns
    assert like_patterns([]) == ["%"] and like_patterns([""]) == ["%"]
    assert like_patterns(["handbook/", "platform-docs/"]) == ["handbook/%", "platform-docs/%"]
    assert like_patterns(["a_b%/"]) == ["a\\_b\\%/%"]
