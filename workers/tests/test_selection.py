import subprocess

from rag.selection import find_secrets, ignored, select

FAKE_AWS = "AKIA" + "Z" * 16  # built at runtime so this file does not trip scanners itself


def test_real_formats_are_caught_without_leaking_value():
    hits = find_secrets(f"ok line\nkey = {FAKE_AWS}\n")
    assert [(h.rule, h.line) for h in hits] == [("aws-access-key-id", 2)]
    assert FAKE_AWS not in repr(hits)


def test_exam_examples_and_doc_urls_are_not_secrets():
    text = (
        "kubectl create secret generic db --from-literal=password='p@ssw0rd'\n"
        "https://docs.aws.amazon.com/msk/latest/developerguide/msk-configuration-properties.html\n"
        "aws_access_key_id = AKIAIOSFODNN7EXAMPLE\n"
    )
    assert find_secrets(text) == []


def test_private_key_and_sk_keys():
    assert find_secrets("-----BEGIN OPENSSH PRIVATE KEY-----")[0].rule == "private-key-block"
    assert find_secrets("Bearer sk-" + "a" * 24)[0].rule == "openai-style-key"


def test_ragignore_patterns():
    pats = ["private/", "*.draft.md", "05-golden/interview.md"]
    assert ignored("private/a.md", pats)
    assert ignored("x/private/a.md", pats)
    assert ignored("notes/b.draft.md", pats)
    assert ignored("05-golden/interview.md", pats)
    assert not ignored("01-cka/a.md", pats)


def test_select_uses_git_tracked_files_only(tmp_path):
    git = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    git("init", "-q")
    (tmp_path / "a.md").write_text("# A\n\nnotes")
    (tmp_path / "secret.md").write_text(f"# S\n\n{FAKE_AWS}")
    (tmp_path / "ignored.md").write_text("# I")
    (tmp_path / ".ragignore").write_text("# comment\nignored.md\n")
    git("add", "a.md", "secret.md", "ignored.md")
    (tmp_path / "untracked.md").write_text("# U")
    sel = select(tmp_path)
    assert sel.included == ["a.md"]
    assert sel.excluded["ignored.md"] == ".ragignore"
    assert sel.excluded["secret.md"].startswith("secret-like value: aws-access-key-id")
    assert "untracked.md" not in sel.excluded
