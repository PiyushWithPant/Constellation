"""Automated health checks (AI.md §11.4, left column).

  python tools/lint.py          # human-readable report; exit 1 on errors
  python tools/lint.py --json

Passing these checks does NOT mean the content is correct.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wikilib as W  # noqa: E402
import build  # noqa: E402

CLASS_ORDER = ["Public", "Internal", "Confidential", "Secret"]
LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FN_REF_RE = re.compile(r"\[\^([^\]]+)\](?!:)")
FN_DEF_RE = re.compile(r"^\[\^([^\]]+)\]:\s*(.*)$", re.M)
CODE_RE = re.compile(r"```.*?```|`[^`\n]*`", re.S)


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, where, msg):
        self.items.append({"level": level, "where": where, "message": msg})

    def err(self, w, m): self.add("error", w, m)
    def warn(self, w, m): self.add("warning", w, m)
    def info(self, w, m): self.add("info", w, m)


def class_rank(c):
    return CLASS_ORDER.index(c) if c in CLASS_ORDER else None


def check_registry(rep: Report) -> dict:
    try:
        manifest = W.read_jsonl(W.SOURCES_JSONL)
    except ValueError as exc:
        rep.err("registry/sources.jsonl", str(exc))
        return {}
    schema = W.load_schema("source-manifest.schema.json")
    by_id = {}
    for m in manifest:
        where = f"registry/sources.jsonl:{m.get('id', '?')}"
        for e in W.validate_schema(m, schema):
            rep.err(where, e)
        if m.get("id") in by_id:
            rep.err(where, "duplicate source id")
        by_id[m.get("id")] = m
        hashes = [x["sha256"] for x in manifest
                  if x.get("sha256") == m.get("sha256") and x.get("status") != "deleted"]
        if len(hashes) > 1 and m.get("status") != "deleted":
            rep.err(where, "same SHA-256 registered more than once (duplicate source)")
        arch = W.ROOT / m.get("archived_path", "")
        if m.get("status") == "deleted":
            rep.warn(where, "source marked deleted; dependent pages must be reviewed")
        elif not arch.is_file():
            rep.err(where, f"archived original missing: {m.get('archived_path')}")
        elif W.sha256_file(arch) != m.get("sha256"):
            rep.err(where, "archived original's hash CHANGED since registration (originals must be immutable)")
        for f in (m.get("extraction") or {}).get("evidence_files", []):
            if not (W.ROOT / f).is_file():
                rep.err(where, f"evidence file missing: {f}")
        st = m.get("status")
        if st in ("blocked", "partial"):
            ex = m.get("extraction") or {}
            rep.info(where, f"extraction {st}: {'; '.join(ex.get('gaps', []))} | needs: {ex.get('needs')}")
    if W.ARCHIVE.exists():
        for d in W.ARCHIVE.iterdir():
            if d.is_dir() and d.name not in by_id:
                rep.err(f"raw/archive/{d.name}", "archive folder without manifest entry")
    if W.INCOMING.exists():
        waiting = [p.name for p in W.INCOMING.iterdir() if p.is_file() and not p.name.startswith(".")]
        if waiting:
            rep.warn("raw/incoming", f"{len(waiting)} file(s) not yet ingested (or duplicates): {', '.join(waiting)}")
    try:
        rschema = W.load_schema("run.schema.json")
        for n, r in enumerate(W.read_jsonl(W.RUNS_JSONL), 1):
            for e in W.validate_schema(r, rschema):
                rep.err(f"registry/runs.jsonl:{n}", e)
    except ValueError as exc:
        rep.err("registry/runs.jsonl", str(exc))
    return by_id


def check_pages(rep: Report, pages, sources: dict):
    schema = W.load_schema("page.schema.json")
    vocab = W.load_relations()
    types = {p.path.resolve(): p.type for p in pages if not p.error}
    uids: dict[str, str] = {}
    titles: dict[str, str] = {}
    cited_sources = set()
    for p in pages:
        where = f"wiki/{p.rel}"
        if p.error:
            rep.err(where, p.error)
            continue
        for e in W.validate_schema(p.meta, schema):
            rep.err(where, e)
        if not re.fullmatch(r"[a-z0-9][a-z0-9\-/]*", p.okf_id):
            rep.warn(where, "OKF id should be lower-case kebab-case")
        uid = p.xw.get("uid")
        if uid in uids:
            rep.err(where, f"duplicate x_wiki.uid '{uid}' (also {uids[uid]})")
        uids[uid] = where
        tkey = (p.type, p.title.strip().lower())
        if tkey in titles:
            rep.warn(where, f"possible duplicate page: same type+title as {titles[tkey]}")
        titles[tkey] = where

        # review / status
        review = p.xw.get("review") or {}
        if p.meta.get("status") == "stable" and (review.get("state") != "reviewed" or not review.get("reviewer")):
            rep.err(where, "status 'stable' requires review.state 'reviewed' and a reviewer")
        if "verified" in p.meta and review.get("state") != "reviewed":
            rep.err(where, "OKF 'verified' set without a human review")

        # sources + classification
        page_src_ids = []
        strictest = None
        for s in p.meta.get("sources") or []:
            sid = s.get("id")
            page_src_ids.append(sid)
            cited_sources.add(sid)
            if sid not in sources:
                rep.err(where, f"source {sid} not in registry")
            else:
                r = class_rank(sources[sid].get("classification"))
                if r is not None and (strictest is None or r > strictest):
                    strictest = r
                if sources[sid].get("status") in ("superseded", "deleted"):
                    rep.warn(where, f"cites {sources[sid]['status']} source {sid}; review against newer version")
            if s.get("resource") and not W.resolve_link(p.path, s["resource"]).exists():
                rep.err(where, f"source resource not found: {s['resource']}")
        pc = class_rank(p.xw.get("classification"))
        if strictest is not None and (pc is None or pc < strictest):
            rep.err(where, f"classification must be at least '{CLASS_ORDER[strictest]}' (strictest source)")

        # citations
        body = CODE_RE.sub("", p.body)
        defs = dict(FN_DEF_RE.findall(body))
        refs = set(FN_REF_RE.findall(FN_DEF_RE.sub("", body)))
        for r in refs - defs.keys():
            rep.err(where, f"footnote [^{r}] has no definition")
        for d in defs.keys() - refs:
            rep.warn(where, f"footnote [^{d}] defined but never used")
        for fid, text in defs.items():
            base = next((s for s in page_src_ids if fid == s or fid.startswith(s + "-")), None)
            if not base:
                rep.err(where, f"footnote [^{fid}] does not match any sources[].id")
            if len(text.strip()) < 8:
                rep.err(where, f"footnote [^{fid}] lacks an exact locator")
        used = {s for s in page_src_ids if any(f == s or f.startswith(s + "-") for f in refs)}
        for s in set(page_src_ids) - used:
            rep.warn(where, f"source {s} listed but never cited in the body")
        if p.xw.get("evidence") == "supported" and not refs:
            rep.err(where, "evidence 'supported' but the page has no citations")

        # links
        for _, target in LINK_RE.findall(body):
            if re.match(r"[a-z]+:", target) or target.startswith("#"):
                continue
            if not W.resolve_link(p.path, target).exists():
                rep.err(where, f"broken link: {target}")

        # relations
        for r in p.xw.get("relations") or []:
            if not isinstance(r, dict):
                continue
            t = r.get("target", "")
            tpath = W.resolve_link(p.path, t)
            if not tpath.is_file():
                rep.err(where, f"relation target missing: {t}")
            kind = r.get("kind")
            spec = vocab.get(kind)
            if kind and not spec:
                rep.err(where, f"relation kind '{kind}' is not in config/relations.yaml (reuse an existing kind or register a new one)")
            elif spec:
                if spec.get("retired"):
                    rep.warn(where, f"relation kind '{kind}' is retired: {spec.get('definition', '')}")
                frm, to = spec.get("from") or ["any"], spec.get("to") or ["any"]
                if "any" not in frm and p.type not in frm:
                    rep.warn(where, f"relation '{kind}' is meant to start from {frm}, not {p.type}")
                if "any" not in to and tpath.is_file():
                    ttype = types.get(tpath.resolve())
                    if ttype and ttype not in to:
                        rep.warn(where, f"relation '{kind}' is meant to point to {to}, not {ttype} ({t})")
            if r.get("basis") == "explicit":
                ids = r.get("source_ids") or []
                if not ids:
                    rep.err(where, f"explicit relation to {t} needs source_ids")
                for i in ids:
                    if i not in page_src_ids:
                        rep.err(where, f"relation to {t} cites {i}, which is not in page sources")
                if not r.get("locator"):
                    rep.warn(where, f"explicit relation to {t} has no locator")
            elif r.get("basis") == "inferred" and not r.get("rationale"):
                rep.err(where, f"inferred relation to {t} needs a rationale")
    return cited_sources


def check_source_pages(rep: Report, pages, sources: dict):
    covered = {s.get("id") for p in pages if p.type == "Source" for s in p.meta.get("sources") or []}
    for sid, m in sources.items():
        if m.get("status") in ("extracted", "partial", "superseded") and sid not in covered:
            rep.warn(f"registry:{sid}", "registered source has no Source page in wiki/sources/")


def check_reserved(rep: Report, pages):
    for name in W.RESERVED:
        if not (W.WIKI / name).exists():
            rep.err(f"wiki/{name}", "reserved file missing")
    for s in build.stale(pages):
        rep.err(s, "stale generated artifact - run: python tools/build.py")


def check_config(rep: Report):
    for name in ("wiki.yaml", "terminology.yaml", "relations.yaml"):
        f = W.CONFIG / name
        if not f.exists():
            rep.err(f"config/{name}", "missing")
            continue
        try:
            W.load_yaml_file(f)
        except W.YamlError as exc:
            rep.err(f"config/{name}", f"YAML error: {exc}")
    try:
        vocab = W.load_relations()
    except W.YamlError:
        return
    for kind, spec in vocab.items():
        where = f"config/relations.yaml:{kind}"
        if not re.fullmatch(r"[a-z][a-z_]*", str(kind)):
            rep.err(where, "kind must be lower snake_case")
        if not isinstance(spec, dict):
            rep.err(where, "entry must be a mapping")
            continue
        for field in ("label", "inverse", "definition", "added"):
            if not spec.get(field):
                rep.err(where, f"missing '{field}'")


def run() -> Report:
    rep = Report()
    check_config(rep)
    sources = check_registry(rep)
    pages = W.iter_pages()
    check_pages(rep, pages, sources)
    check_source_pages(rep, pages, sources)
    check_reserved(rep, [p for p in pages if not p.error])
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rep = run()
    errors = sum(i["level"] == "error" for i in rep.items)
    warns = sum(i["level"] == "warning" for i in rep.items)
    if a.json:
        print(json.dumps(rep.items, indent=2, ensure_ascii=False))
    else:
        for i in sorted(rep.items, key=lambda x: ["error", "warning", "info"].index(x["level"])):
            print(f"{i['level'].upper():8} {i['where']}: {i['message']}")
        print(f"\n{errors} error(s), {warns} warning(s). Automated checks only - content correctness needs human review.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
