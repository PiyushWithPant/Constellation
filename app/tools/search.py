"""Keyword search over the wiki with DE/EN terminology expansion (AI.md §11.2 step 1-2 helper).

  python tools/search.py "who supervises Example Person"

Returns candidate pages only. Always read the pages (and evidence) before answering.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wikilib as W  # noqa: E402
from build import tokens  # noqa: E402

STOP = {"the", "a", "an", "is", "are", "was", "of", "to", "in", "on", "for", "and", "or", "who", "what", "when",
        "where", "why", "how", "does", "do", "did", "which", "his", "her", "he", "she", "it", "by", "at", "with",
        "der", "die", "das", "und", "ist", "wer", "was", "wie", "wo", "von", "mit"}


def term_groups() -> list[set[str]]:
    f = W.CONFIG / "terminology.yaml"
    if not f.exists():
        return []
    data = W.load_yaml_file(f) or {}
    groups = []
    for t in data.get("terms") or []:
        words = [t.get("term"), t.get("en")] + (t.get("aliases") or [])
        groups.append({w.lower() for w in words if w})
    for a in data.get("abbreviations") or []:
        words = [a.get("abbr"), a.get("expansion")]
        groups.append({w.lower() for w in words if w})
    return groups


def expand(query: str) -> set[str]:
    q = query.lower()
    toks = {t for t in tokens(q) if t not in STOP}
    for g in term_groups():
        if any(w in q for w in g):
            for w in g:
                toks |= set(tokens(w))
    return toks


def search(query: str, limit: int = 10):
    toks = expand(query)
    results = []
    for p in W.iter_pages():
        if p.error:
            continue
        title = set(tokens(p.title))
        aliases = set(tokens(" ".join(p.xw.get("aliases") or [])))
        desc = set(tokens(p.meta.get("description", "")))
        body = tokens(p.body)
        score = 0
        for t in toks:
            score += 5 * (t in title) + 4 * (t in aliases) + 2 * (t in desc) + min(body.count(t), 5)
        if score:
            results.append((score, p))
    results.sort(key=lambda x: (-x[0], x[1].rel))
    return results[:limit]


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print(__doc__)
        return 2
    res = search(" ".join(argv))
    if not res:
        print("No matching pages - the wiki has no evidence for this query.")
        return 0
    for score, p in res:
        rv = (p.xw.get("review") or {}).get("state")
        print(f"{score:4}  wiki/{p.rel}  [{p.type}; {p.meta.get('status')}; review {rv}; evidence {p.xw.get('evidence')}]  {p.title}")
    print("\nCandidates only: read the pages and check evidence before answering.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
