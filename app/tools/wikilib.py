"""Shared helpers for the wiki tools (standard library only).

Includes a small YAML-subset parser because no YAML package is approved
for installation. Supported: block mappings, block sequences (incl. lists of
mappings), flow lists/maps of scalars, quoted/plain scalars, null/bool/number,
comments, and `|` / `>` block scalars.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
from pathlib import Path

ROOT = Path(os.environ.get("WIKI_ROOT", Path(__file__).resolve().parent.parent))
WIKI = ROOT / "wiki"
RAW = ROOT / "raw"
INCOMING = RAW / "incoming"
ARCHIVE = RAW / "archive"
EVIDENCE = ROOT / "evidence"
REGISTRY = ROOT / "registry"
SOURCES_JSONL = REGISTRY / "sources.jsonl"
RUNS_JSONL = REGISTRY / "runs.jsonl"
BUILD = ROOT / "build"
SCHEMAS = ROOT / "schemas"
CONFIG = ROOT / "config"
RESERVED = {"index.md", "log.md"}

def set_root(root: Path) -> None:
    """Select a workspace only while the single app worker is idle."""
    global ROOT, WIKI, RAW, INCOMING, ARCHIVE, EVIDENCE, REGISTRY
    global SOURCES_JSONL, RUNS_JSONL, BUILD, SCHEMAS, CONFIG
    ROOT = root.resolve()
    WIKI, RAW, EVIDENCE, REGISTRY = (ROOT / name for name in ("wiki", "raw", "evidence", "registry"))
    INCOMING, ARCHIVE = RAW / "incoming", RAW / "archive"
    SOURCES_JSONL, RUNS_JSONL = REGISTRY / "sources.jsonl", REGISTRY / "runs.jsonl"
    BUILD, SCHEMAS, CONFIG = (ROOT / name for name in ("build", "schemas", "config"))

# Order used for index.md sections.
PAGE_TYPES = [
    ("Source", "Sources"), ("Project", "Projects"), ("Organization", "Organizations"),
    ("Person", "People"), ("Component", "Components"), ("Concept", "Concepts"),
    ("Requirement", "Requirements"), ("Decision", "Decisions"), ("Dataset", "Datasets"),
    ("Issue", "Issues"), ("Change", "Changes"), ("Analysis", "Analyses"),
    ("Glossary", "Glossary"),
]


def now_iso() -> str:
    return _dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- JSONL
def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{n}: invalid JSON: {exc}") from exc
    return out


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- YAML subset
class YamlError(ValueError):
    pass


def _strip_comment(s: str) -> str:
    quote = None
    for i, ch in enumerate(s):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'" and (i == 0 or s[i - 1] in " [{,:-"):
            quote = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _split_flow(s: str) -> list[str]:
    parts, depth, quote, cur = [], 0, None, ""
    for ch in s:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
            continue
        cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


_KEY_RE = re.compile(r'^("(?:[^"\\]|\\.)*"|\'(?:[^\']|\'\')*\'|[^\s"\'\-?#\[{][^:]*?|-[^\s:][^:]*?)\s*:(?:\s+(.*))?$')


def _scalar(s: str):
    s = s.strip()
    if s == "" or s in ("~", "null", "Null", "NULL"):
        return None
    if s.startswith('"'):
        try:
            return json.loads(s)
        except json.JSONDecodeError as exc:
            raise YamlError(f"bad double-quoted string: {s}") from exc
    if s.startswith("'"):
        if not s.endswith("'") or len(s) < 2:
            raise YamlError(f"bad single-quoted string: {s}")
        return s[1:-1].replace("''", "'")
    if s.startswith("["):
        if not s.endswith("]"):
            raise YamlError(f"unterminated flow list: {s}")
        return [_scalar(p) for p in _split_flow(s[1:-1])]
    if s.startswith("{"):
        if not s.endswith("}"):
            raise YamlError(f"unterminated flow map: {s}")
        out = {}
        for p in _split_flow(s[1:-1]):
            m = _KEY_RE.match(p)
            if not m:
                raise YamlError(f"bad flow map entry: {p}")
            out[_scalar(m.group(1))] = _scalar(m.group(2) or "")
        return out
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if re.fullmatch(r"[-+]?\d+", s):
        return int(s)
    if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+)([eE][-+]?\d+)?", s):
        return float(s)
    return s


def yaml_load(text: str):
    raw = text.replace("\t", "    ").splitlines()
    lines = []  # [indent, content, raw_index]
    for idx, r in enumerate(raw):
        c = _strip_comment(r)
        if c.strip() in ("", "---", "..."):
            continue
        lines.append([len(c) - len(c.lstrip(" ")), c.strip(), idx])
    if not lines:
        return None
    val, i = _block(lines, raw, 0, lines[0][0])
    if i != len(lines):
        raise YamlError(f"unexpected content at line {lines[i][2] + 1}: {lines[i][1]}")
    return val


def _is_seq(content: str) -> bool:
    return content == "-" or content.startswith("- ")


def _block(lines, raw, i, indent):
    if _is_seq(lines[i][1]):
        return _seq(lines, raw, i, indent)
    if _KEY_RE.match(lines[i][1]):
        return _map(lines, raw, i, indent)
    return _scalar(lines[i][1]), i + 1


def _seq(lines, raw, i, indent):
    out = []
    while i < len(lines) and lines[i][0] == indent and _is_seq(lines[i][1]):
        content = lines[i][1]
        rest = content[1:].lstrip()
        if rest == "":
            if i + 1 < len(lines) and lines[i + 1][0] > indent:
                v, i = _block(lines, raw, i + 1, lines[i + 1][0])
            else:
                v, i = None, i + 1
        elif _KEY_RE.match(rest):
            new_indent = indent + (len(content) - len(rest))
            lines[i] = [new_indent, rest, lines[i][2]]
            v, i = _map(lines, raw, i, new_indent)
        else:
            v, i = _scalar(rest), i + 1
        out.append(v)
    return out, i


def _block_scalar(lines, raw, i, indent, style):
    start_raw = lines[i][2] + 1
    j = i + 1
    while j < len(lines) and lines[j][0] > indent:
        j += 1
    end_raw = lines[j][2] if j < len(lines) else len(raw)
    body = raw[start_raw:end_raw]
    nonblank = [b for b in body if b.strip()]
    ind = min((len(b) - len(b.lstrip(" ")) for b in nonblank), default=0)
    body = [b[ind:] for b in body]
    while body and not body[-1].strip():
        body.pop()
    text = "\n".join(body) if style == "|" else " ".join(b.strip() for b in body if b.strip())
    return text + "\n", j


def _map(lines, raw, i, indent):
    out = {}
    while i < len(lines) and lines[i][0] == indent and not _is_seq(lines[i][1]):
        m = _KEY_RE.match(lines[i][1])
        if not m:
            raise YamlError(f"expected 'key: value' at line {lines[i][2] + 1}: {lines[i][1]}")
        key = _scalar(m.group(1))
        rest = (m.group(2) or "").strip()
        if key in out:
            raise YamlError(f"duplicate key '{key}' at line {lines[i][2] + 1}")
        if rest in ("|", ">", "|-", ">-"):
            v, i = _block_scalar(lines, raw, i, indent, rest[0])
            if rest.endswith("-"):
                v = v.rstrip("\n")
        elif rest:
            v, i = _scalar(rest), i + 1
        elif i + 1 < len(lines) and lines[i + 1][0] > indent:
            v, i = _block(lines, raw, i + 1, lines[i + 1][0])
        elif i + 1 < len(lines) and lines[i + 1][0] == indent and _is_seq(lines[i + 1][1]):
            v, i = _seq(lines, raw, i + 1, indent)
        else:
            v, i = None, i + 1
        out[key] = v
    return out, i


def load_yaml_file(path: Path):
    return yaml_load(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- pages
_FM_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.S)


def split_frontmatter(text: str):
    """Return (frontmatter_text or None, body)."""
    m = _FM_RE.match(text)
    if not m:
        return None, text
    return m.group(1), m.group(2)


class Page:
    def __init__(self, path: Path, wiki_root: Path | None = None):
        self.path = path
        self.rel = path.relative_to(wiki_root or WIKI).as_posix()
        self.okf_id = self.rel[:-3]
        self.text = path.read_text(encoding="utf-8")
        fm_text, self.body = split_frontmatter(self.text)
        self.error = None
        self.meta = {}
        if fm_text is None:
            self.error = "missing YAML frontmatter"
        else:
            try:
                self.meta = yaml_load(fm_text) or {}
                if not isinstance(self.meta, dict):
                    self.error = "frontmatter is not a mapping"
                    self.meta = {}
            except YamlError as exc:
                self.error = f"YAML error: {exc}"

    @property
    def xw(self) -> dict:
        return self.meta.get("x_wiki") or {}

    @property
    def type(self):
        return self.meta.get("type")

    @property
    def title(self):
        return self.meta.get("title") or self.okf_id


def iter_pages(include_reserved: bool = False, *, wiki_root: Path | None = None):
    wiki_root = wiki_root or WIKI
    if not wiki_root.exists():
        return []
    pages = []
    for p in sorted(wiki_root.rglob("*.md")):
        rel = p.relative_to(wiki_root).as_posix()
        if rel in RESERVED and not include_reserved:
            continue
        pages.append(Page(p, wiki_root))
    return pages


def resolve_link(page_path: Path, target: str) -> Path:
    target = target.split("#", 1)[0]
    return (page_path.parent / target).resolve()


# ---------------------------------------------------------------- JSON schema subset
def validate_schema(value, schema: dict, root: dict | None = None, path: str = "$") -> list[str]:
    root = root or schema
    if "$ref" in schema:
        node = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node[part]
        return validate_schema(value, node, root, path)
    errs: list[str] = []
    types = schema.get("type")
    if types:
        types = [types] if isinstance(types, str) else types
        checks = {
            "string": lambda v: isinstance(v, str),
            "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
            "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
            "boolean": lambda v: isinstance(v, bool),
            "null": lambda v: v is None,
            "array": lambda v: isinstance(v, list),
            "object": lambda v: isinstance(v, dict),
        }
        if not any(checks[t](value) for t in types):
            return [f"{path}: expected {'/'.join(types)}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        errs.append(f"{path}: must be {schema['const']!r}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append(f"{path}: shorter than {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{path}: {value!r} does not match {schema['pattern']}")
    if isinstance(value, dict):
        for req in schema.get("required", []):
            if req not in value:
                errs.append(f"{path}: missing required field '{req}'")
        props = schema.get("properties", {})
        for k, v in value.items():
            if k in props:
                errs += validate_schema(v, props[k], root, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: unexpected field '{k}'")
            elif isinstance(schema.get("additionalProperties"), dict):
                errs += validate_schema(v, schema["additionalProperties"], root, f"{path}.{k}")
    if isinstance(value, list) and "items" in schema:
        for n, item in enumerate(value):
            errs += validate_schema(item, schema["items"], root, f"{path}[{n}]")
    return errs


def load_schema(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


def load_relations() -> dict:
    """Relation vocabulary from config/relations.yaml: {kind: {label, inverse, from, to, definition, added, retired?}}."""
    f = CONFIG / "relations.yaml"
    if not f.exists():
        return {}
    return (load_yaml_file(f) or {}).get("kinds") or {}
