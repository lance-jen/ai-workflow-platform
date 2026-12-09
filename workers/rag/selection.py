"""Which files may be ingested, and the secret scan every file must pass.

Rules, in order:
1. Only files tracked by git (`git ls-files`): no build output, caches, or files kept out of git
   on purpose. A directory that is not a git repository is refused.
2. Only Markdown (*.md), at most MAX_BYTES.
3. Not matched by `.ragignore` at the root (one glob per line, `#` comments, `dir/` = whole dir).
4. No secret-like values (see SECRET_RULES). A hit rejects the whole file; the value is never
   printed, only the rule name and line number.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

MAX_BYTES = 400_000

# Real credential formats only. Generic words such as "password" are not matched: study notes
# are full of exam examples like `--from-literal=password=p@ssw0rd`.
SECRET_RULES: dict[str, re.Pattern[str]] = {
    "aws-access-key-id": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "private-key-block": re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    "github-token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "slack-token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "openai-style-key": re.compile(r"(?<![A-Za-z0-9-])sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}"),
    "google-api-key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
}

# Documented example values that are safe to keep (AWS docs use this key id everywhere).
ALLOWED_VALUES = {"AKIAIOSFODNN7EXAMPLE", "AKIAI44QH8DHBEXAMPLE"}


@dataclass(frozen=True)
class SecretHit:
    rule: str
    line: int


def find_secrets(text: str) -> list[SecretHit]:
    hits: list[SecretHit] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for rule, pattern in SECRET_RULES.items():
            if any(m.group(0) not in ALLOWED_VALUES for m in pattern.finditer(line)):
                hits.append(SecretHit(rule, lineno))
    return hits


def load_ignore(root: Path) -> list[str]:
    f = root / ".ragignore"
    if not f.exists():
        return []
    return [s.strip() for s in f.read_text().splitlines() if s.strip() and not s.startswith("#")]


def ignored(rel: str, patterns: list[str]) -> bool:
    for p in patterns:
        if p.endswith("/"):
            if rel.startswith(p) or f"/{p}" in f"/{rel}":
                return True
        elif fnmatch(rel, p) or fnmatch(Path(rel).name, p):
            return True
    return False


@dataclass
class Selection:
    included: list[str] = field(default_factory=list)  # paths relative to root
    excluded: dict[str, str] = field(default_factory=dict)  # path -> reason


def tracked_markdown(root: Path) -> list[str]:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--", "*.md"],
            check=True, capture_output=True,
        ).stdout
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"{root} is not a git repository; refusing to ingest untracked files") from e
    return sorted(p for p in out.decode().split("\0") if p)


def select(root: Path) -> Selection:
    sel = Selection()
    patterns = load_ignore(root)
    for rel in tracked_markdown(root):
        path = root / rel
        if not path.is_file():
            sel.excluded[rel] = "deleted in working tree"
        elif ignored(rel, patterns):
            sel.excluded[rel] = ".ragignore"
        elif path.stat().st_size > MAX_BYTES:
            sel.excluded[rel] = f"larger than {MAX_BYTES // 1000} KB"
        else:
            hits = find_secrets(path.read_text(encoding="utf-8", errors="replace"))
            if hits:
                sel.excluded[rel] = "secret-like value: " + ", ".join(
                    f"{h.rule} (line {h.line})" for h in hits[:5]
                )
            else:
                sel.included.append(rel)
    return sel
