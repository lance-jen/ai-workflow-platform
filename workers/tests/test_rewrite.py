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


def test_route_parse_takes_one_clear_label():
    from rag.route import parse, SCOPES
    assert parse("handbook") == "handbook"
    assert parse("<think>maybe notes</think>\n Platform") == "platform"
    assert parse("handbook or notes") == "all"      # ambiguous
    assert parse("") == "all" and parse("不知道") == "all"
    assert SCOPES["all"] == [] and set(SCOPES) == {"handbook", "platform", "notes", "all"}


def test_rerank_prefer_boost_changes_order_not_scores():
    from rag.models import Hit
    from rag.rerank import rerank
    hits = [Hit("Learning-Certification/a.md", "A", "x", 0.70), Hit("handbook/b.md", "B", "y", 0.65)]
    out = rerank("q", hits, 2, prefer=["handbook/"], prefer_boost=0.1)
    assert [h.path for h in out] == ["handbook/b.md", "Learning-Certification/a.md"]
    assert out[0].score == 0.65
