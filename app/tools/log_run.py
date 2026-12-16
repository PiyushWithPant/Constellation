"""Record an operation in registry/runs.jsonl and wiki/log.md (AI.md §12).

  python tools/log_run.py ingest --sources src-0001 --paths wiki/sources/x.md wiki/people/y.md \
      --summary "src-0001 about_me.txt -> created 4 pages"

Never put secrets or personal data in the summary.
"""
from __future__ import annotations

import argparse
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wikilib as W  # noqa: E402


def updated_log(text: str, op: str, summary: str, date: str) -> str:
    entry = f"- **{op}** {summary}"
    heading = f"## {date}"
    if heading in text:
        text = text.replace(heading + "\n", f"{heading}\n{entry}\n", 1)
    else:
        m = re.search(r"^## ", text, re.M)
        block = f"{heading}\n{entry}\n\n"
        text = text[:m.start()] + block + text[m.start():] if m else text.rstrip() + "\n\n" + block
    return text.rstrip() + "\n"


def add_log_line(op: str, summary: str, date: str):
    f = W.WIKI / "log.md"
    text = f.read_text(encoding="utf-8-sig") if f.exists() else "# Log\n"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(updated_log(text, op, summary, date), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("operation", choices=["setup", "ingest", "query", "update", "lint", "build", "review"])
    ap.add_argument("--sources", nargs="*", default=[])
    ap.add_argument("--paths", nargs="*", default=[])
    ap.add_argument("--result", default="ok", choices=["ok", "partial", "failed", "skipped"])
    ap.add_argument("--summary", required=True)
    ap.add_argument("--actor", default="copilot/unknown")
    ap.add_argument("--no-log-md", action="store_true", help="only write runs.jsonl")
    a = ap.parse_args(argv)
    manifest = {m["id"]: m for m in W.read_jsonl(W.SOURCES_JSONL)}
    missing = [s for s in a.sources if s not in manifest]
    if missing:
        raise SystemExit(f"unknown source ids: {missing}")
    ts = W.now_iso()
    run = {"op_id": f"run-{ts[:19].replace(':', '').replace('-', '')}-{uuid.uuid4().hex[:6]}", "timestamp": ts,
           "actor": a.actor, "operation": a.operation, "source_ids": a.sources,
           "source_hashes": {s: manifest[s]["sha256"] for s in a.sources}, "affected_paths": a.paths,
           "result": a.result, "summary": a.summary}
    W.append_jsonl(W.RUNS_JSONL, run)
    if not a.no_log_md:
        add_log_line(a.operation, a.summary, ts[:10])
    print(run["op_id"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
