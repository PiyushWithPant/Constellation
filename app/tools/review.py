"""Record a HUMAN review of wiki pages (AI.md §2 rule 7, §11.5).

  python tools/review.py wiki/people/example-person.md --reviewer "Example Reviewer"
  python tools/review.py wiki/people/*.md --reviewer "Another Reviewer"
  python tools/review.py wiki/people/example-reviewer.md --reviewer "Example Reviewer" --changes-requested "Surname missing"

Approve  -> status: stable, review.state: reviewed, reviewer + date filled in.
Reject   -> status: draft,  review.state: changes_requested.
Pages with lint errors cannot be approved. Only a human may run this.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wikilib as W  # noqa: E402
import build  # noqa: E402
import lint  # noqa: E402
from log_run import add_log_line, updated_log  # noqa: E402
from services.copilot_ingestion import write_atomic  # noqa: E402

FM_RE = re.compile(r"\A(---\r?\n)(.*?\r?\n)(---\r?\n?)(.*)\Z", re.S)
REVIEW_RE = re.compile(r"^  review:[^\n]*\n(?:^ {4,}[^\n]*\n)*", re.M)
STATUS_RE = re.compile(r"^status:[^\n]*$", re.M)


def set_review(text: str, status: str, state: str, reviewer: str, at: str) -> str:
    m = FM_RE.match(text)
    if not m:
        raise ValueError("page has no frontmatter")
    fm = m.group(2)
    if not STATUS_RE.search(fm) or not REVIEW_RE.search(fm):
        raise ValueError("frontmatter lacks 'status:' or 'x_wiki.review:'")
    fm = STATUS_RE.sub(f"status: {status}", fm, count=1)
    block = (f"  review:\n    state: {state}\n    reviewer: {json.dumps(reviewer, ensure_ascii=False)}\n"
             f"    reviewed_at: \"{at}\"\n")
    fm = REVIEW_RE.sub(lambda _: block, fm, count=1)
    return m.group(1) + fm + m.group(3) + m.group(4)


class ReviewRecoveryError(RuntimeError):
    """Unrestored publication files require recovery before further writes."""


def review_page(path: str) -> W.Page:
    page = next((p for p in W.iter_pages() if f"wiki/{p.rel}" == path), None)
    if page is None or not page.path.resolve().is_relative_to(W.WIKI.resolve()):
        raise ValueError("Select an existing, non-reserved wiki page.")
    if page.error:
        raise ValueError(f"Fix the page before reviewing it: {page.error}")
    return page


def review_document(path: str) -> dict:
    page = review_page(path)
    return {"path": path, "title": page.title, "body": page.body,
            "revision": hashlib.sha256(page.text.encode("utf-8")).hexdigest(), "status": page.meta.get("status"),
            "review": page.xw.get("review") or {}, "dir": path.rsplit("/", 1)[0]}


def restore_review(journal: Path, data: dict) -> None:
    try:
        for index, item in reversed(list(enumerate(data["files"]))):
            target = (W.ROOT / item["path"]).resolve()
            allowed = (W.WIKI.resolve(), W.BUILD.resolve())
            if target != W.RUNS_JSONL.resolve() and not any(target.is_relative_to(p) for p in allowed):
                raise ValueError("Publication journal contains an invalid path.")
            current = W.sha256_file(target) if target.exists() else None
            if current not in (item["before"], item["after"]):
                raise ValueError(f"File changed externally: {item['path']}")
            if item["before"] is None:
                target.unlink(missing_ok=True)
            else:
                backup = journal.parent / f"{index}.bak"
                if W.sha256_file(backup) != item["before"]:
                    raise ValueError("Publication backup is damaged.")
                write_atomic(target, backup.read_bytes())
        write_atomic(journal, json.dumps(data | {"state": "rolled_back"}).encode("utf-8"))
    except (OSError, ValueError, RuntimeError) as exc:
        raise ReviewRecoveryError(
            f"Page publication needs recovery. Stop writing and restore backups from {journal.parent}: {exc}"
        ) from exc


def recover_reviews() -> None:
    for journal in sorted((W.ROOT / ".local" / "reviews").glob("*/transaction.json")):
        data = json.loads(journal.read_text(encoding="utf-8"))
        if data["state"] == "applying":
            restore_review(journal, data)


def publish_review(data: dict) -> dict:
    if data.get("approved") is not True:
        raise ValueError("Confirm that you have reviewed the page and its cited evidence.")
    reviewer = data.get("reviewer")
    if (not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 80
            or re.search(r"[\x00-\x1f\x7f]", reviewer)):
        raise ValueError("Enter the human reviewer's name, up to 80 characters without control characters.")
    reviewer = reviewer.strip()
    page = review_page(data.get("path"))
    revision = hashlib.sha256(page.text.encode("utf-8")).hexdigest()
    if data.get("revision") != revision:
        raise ValueError("This page changed since you opened it. Reload it before approving.")
    body = data.get("body")
    if not isinstance(body, str) or not body.strip() or len(body) > 262144:
        raise ValueError("Page content must contain 1-262,144 characters.")
    match = FM_RE.match(page.text)
    if match is None:
        raise ValueError("Page has no YAML frontmatter.")
    at = W.now_iso()
    candidate = copy.deepcopy(page)
    candidate.text = set_review("".join(match.group(i) for i in (1, 2, 3)) + body,
                                "stable", "reviewed", reviewer, at)
    frontmatter, candidate.body = W.split_frontmatter(candidate.text)
    if frontmatter is None:
        raise ValueError("Page has no YAML frontmatter.")
    candidate.meta = W.yaml_load(frontmatter)
    pages = W.iter_pages()
    baseline = build.wiki_fingerprint(pages)
    proposed = [candidate if p.path == page.path else p for p in pages]
    report = lint.Report()
    lint.check_config(report)
    sources = lint.check_registry(report)
    lint.check_pages(report, proposed, sources)
    lint.check_source_pages(report, proposed, sources)
    errors = [item["message"] for item in report.items if item["level"] == "error"
              and (item["where"] == data["path"] or item["where"].startswith(("registry/", "config/")))]
    if errors:
        raise ValueError("Cannot approve this page. Fix validation errors:\n- " + "\n- ".join(errors))
    summary = f"1 page {'edited and approved' if body != page.body else 'approved'}: {page.rel}"
    run = {"op_id": f"run-{uuid.uuid4().hex}", "timestamp": at, "actor": f"human/{reviewer}",
           "operation": "review", "source_ids": [], "source_hashes": {},
           "affected_paths": [data["path"]], "result": "ok", "summary": summary}
    old_runs = W.RUNS_JSONL.read_text(encoding="utf-8") if W.RUNS_JSONL.exists() else ""
    old_log = (W.WIKI / "log.md").read_text(encoding="utf-8-sig") if (W.WIKI / "log.md").exists() else "# Log\n"
    outputs = build.outputs([p for p in proposed if not p.error])
    outputs[page.path] = candidate.text
    outputs[W.RUNS_JSONL] = old_runs.rstrip("\n") + ("\n" if old_runs else "") + json.dumps(run, ensure_ascii=False) + "\n"
    outputs[W.WIKI / "log.md"] = updated_log(old_log, "review", summary, at[:10])
    if (build.wiki_fingerprint(W.iter_pages()) != baseline
            or hashlib.sha256(review_page(data["path"]).text.encode("utf-8")).hexdigest() != revision):
        raise ValueError("The wiki changed during validation. Reload the page before approving.")
    folder = W.ROOT / ".local" / "reviews" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    files = []
    encoded = {path: text.encode("utf-8") for path, text in outputs.items()}
    for index, (path, content) in enumerate(encoded.items()):
        before = path.read_bytes() if path.exists() else None
        if before is not None:
            write_atomic(folder / f"{index}.bak", before)
        files.append({"path": path.relative_to(W.ROOT).as_posix(),
                      "before": hashlib.sha256(before).hexdigest() if before is not None else None,
                      "after": hashlib.sha256(content).hexdigest()})
    journal, transaction = folder / "transaction.json", {"state": "applying", "files": files}
    write_atomic(journal, json.dumps(transaction).encode("utf-8"))
    try:
        for path, content in encoded.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(path, content)
        write_atomic(journal, json.dumps(transaction | {"state": "committed"}).encode("utf-8"))
    except (OSError, ValueError, RuntimeError) as exc:
        restore_review(journal, transaction)
        raise RuntimeError(f"Publication failed; original files were restored: {exc}") from exc
    return review_document(data["path"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pages", nargs="+", help="page paths, e.g. wiki/people/example-person.md")
    ap.add_argument("--reviewer", required=True, help="name of the human reviewer")
    ap.add_argument("--changes-requested", metavar="REASON", help="reject instead of approve")
    a = ap.parse_args(argv)

    paths = []
    for p in a.pages:
        path = (W.ROOT / p).resolve() if not Path(p).is_absolute() else Path(p)
        if not path.is_file() or W.WIKI.resolve() not in path.parents:
            raise SystemExit(f"not a wiki page: {p}")
        if path.name in W.RESERVED and path.parent == W.WIKI.resolve():
            raise SystemExit(f"{p} is a reserved file and is not reviewed")
        paths.append(path)

    approve = a.changes_requested is None
    if approve:
        errors = [i for i in lint.run().items if i["level"] == "error"]
        for path in paths:
            where = "wiki/" + path.relative_to(W.WIKI.resolve()).as_posix()
            mine = [e["message"] for e in errors if e["where"] == where]
            if mine:
                raise SystemExit(f"cannot approve {where}; fix lint errors first:\n  - " + "\n  - ".join(mine))

    at = W.now_iso()
    status, state = ("stable", "reviewed") if approve else ("draft", "changes_requested")
    rels = []
    for path in paths:
        path.write_text(set_review(path.read_text(encoding="utf-8"), status, state, a.reviewer, at), encoding="utf-8")
        rels.append("wiki/" + path.relative_to(W.WIKI.resolve()).as_posix())

    verb = "approved" if approve else f"changes requested ({a.changes_requested})"
    summary = f"{len(rels)} page(s) {verb}: " + ", ".join(r.removeprefix("wiki/") for r in rels)
    W.append_jsonl(W.RUNS_JSONL, {
        "op_id": f"run-{at[:19].replace(':', '').replace('-', '')}-{uuid.uuid4().hex[:6]}", "timestamp": at,
        "actor": f"human/{a.reviewer}", "operation": "review", "source_ids": [], "source_hashes": {},
        "affected_paths": rels, "result": "ok", "summary": summary})
    add_log_line("review", summary, at[:10])
    pages = [p for p in W.iter_pages() if not p.error]
    for out, content in build.outputs(pages).items():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
