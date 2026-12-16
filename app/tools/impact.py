"""Change-impact report (AI.md §11.3 steps 2 and 5).

  python tools/impact.py src-0001                  # pages citing a source + their neighbours
  python tools/impact.py people/example-person        # pages related to a page (OKF id or path)
  python tools/impact.py src-0001 --write          # also save build/reports/impact-<target>.md

Lists candidates for engineer confirmation; it never edits pages.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wikilib as W  # noqa: E402
from build import relation_edges  # noqa: E402


def impact(target: str) -> str:
    pages = [p for p in W.iter_pages() if not p.error]
    by_id = {p.okf_id: p for p in pages}
    edges = relation_edges(pages)
    lines = [f"# Impact report: `{target}`", "", f"_Generated {W.now_iso()} by tools/impact.py. Candidates only - confirm with an engineer._", ""]
    if target.startswith("src-"):
        direct = [p for p in pages if any(s.get("id") == target for s in p.meta.get("sources") or [])]
        lines.append(f"## Pages citing {target} ({len(direct)})")
        manifest = {m["id"]: m for m in W.read_jsonl(W.SOURCES_JSONL)}
        if target in manifest:
            m = manifest[target]
            lines.insert(4, f"Source: `{m['original_name']}` status **{m['status']}**, sha256 `{m['sha256'][:12]}…`"
                         + (f", superseded by {m['superseded_by']}" if m.get("superseded_by") else "") + "\n")
    else:
        oid = target.removeprefix("wiki/").removesuffix(".md")
        if oid not in by_id:
            return f"No page '{oid}' in the wiki."
        direct = [by_id[oid]]
        lines.append("## Page")
    seen = {p.okf_id for p in direct}
    for p in direct:
        rv = (p.xw.get("review") or {}).get("state")
        lines.append(f"- [{p.title}](../../wiki/{p.rel}) — {p.type}, {p.meta.get('status')}, review {rv}")
    lines += ["", "## Possibly affected neighbours (via relations)"]
    found = False
    for p in direct:
        for e in edges:
            other = e["target"] if e["source"] == p.okf_id else e["source"] if e["target"] == p.okf_id else None
            if other and other not in seen and other in by_id:
                found = True
                arrow = "→" if e["source"] == p.okf_id else "←"
                lines.append(f"- {p.okf_id} {arrow} **{e['kind']}** ({e['basis']}) {arrow} [{by_id[other].title}](../../wiki/{by_id[other].rel})")
    if not found:
        lines.append("- none recorded (the graph is not proof of completeness)")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    report = impact(a.target)
    print(report)
    if a.write:
        out = W.BUILD / "reports" / f"impact-{a.target.replace('/', '_')}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"saved {out.relative_to(W.ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
