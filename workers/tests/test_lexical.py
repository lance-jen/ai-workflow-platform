from rag.lexical import bm25, lexemes, rrf, select_query_terms, tokens


def test_tokens_mix_latin_words_and_cjk_bigrams():
    assert tokens("維護節點時用 PodDisruptionBudget") == ["poddisruptionbudget", "維護", "護節", "節點", "點時", "時用"]
    assert tokens("kubectl drain node-1 的 a") == ["kubectl", "drain", "node-1", "的"]
    assert lexemes("節點 節點") == ["節點"]


def test_query_terms_drop_unknown_and_common_terms():
    df = {"pdb": 5, "節點": 900, "怎麼": 3000, "zzz": 0}
    assert select_query_terms(df, n=10000) == ["pdb", "節點"]
    assert select_query_terms(df, n=10000, max_df_ratio=0.05) == ["pdb"]


def test_bm25_prefers_rare_terms_and_repeated_matches():
    df, n = {"pdb": 5, "節點": 900}, 10000
    rare = bm25(["pdb", "節點"], "pdb pdb 設定", df, n, avgdl=10)
    common = bm25(["pdb", "節點"], "節點 節點 節點", df, n, avgdl=10)
    assert rare > common > 0
    assert bm25(["pdb"], "nothing here", df, n, avgdl=10) == 0


def test_rrf_rewards_agreement_between_rankings():
    assert rrf([["a", "b", "c"], ["b", "d"]])[0] == "b"
    assert set(rrf([["a"], ["d"]])) == {"a", "d"}
