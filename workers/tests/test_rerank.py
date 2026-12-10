from rag.models import Hit
from rag.rerank import diversify, query_terms, rerank


def h(path, score, text="", heading=""):
    return Hit(path=path, heading=heading, text=text, score=score)


def test_query_terms_keep_product_names_drop_noise():
    assert query_terms("CodeDeploy 的 blue/green 部署和 deployment configuration 怎麼選？") == [
        "codedeploy", "blue/green", "deployment", "configuration"]
    assert query_terms("What is the difference between an SCP and AWS?") == ["scp"]


def test_diversify_caps_per_file_and_keeps_order():
    hits = [h("a", .9), h("a", .89), h("a", .88), h("b", .8), h("c", .7)]
    assert [x.path for x in diversify(hits, 4, 2)] == ["a", "a", "b", "c"]
    assert [x.path for x in diversify(hits, 3, 0)] == ["a", "a", "a"]


def test_keyword_boost_promotes_the_named_product_without_changing_scores():
    k8s = h("k8s.md", .70, "blue-green with two Deployments")
    cd = h("cd.md", .66, "CodeDeploy blue/green traffic shifting")
    out = rerank("CodeDeploy blue/green?", [k8s, cd], 2, keyword_boost=0.1)
    assert [x.path for x in out] == ["cd.md", "k8s.md"]
    assert out[0].score == .66  # raw cosine kept: the refusal gate is not affected
    assert [x.path for x in rerank("CodeDeploy blue/green?", [k8s, cd], 2)] == ["k8s.md", "cd.md"]
