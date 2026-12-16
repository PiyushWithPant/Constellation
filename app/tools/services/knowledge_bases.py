"""Portable wiki data bundles; application code and local secrets never travel."""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath

import wikilib as W
from services.copilot_ingestion import replace_atomic, run_tool, write_atomic

MAX_BUNDLE = 100 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_FILES = 5000
DATA_FOLDERS = ("wiki", "raw/archive", "evidence", "registry")
CONFIG_FILES = ("config/relations.yaml", "config/terminology.yaml")
GRAPH = "build/graph/graph.json"


def portable_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if (not name or len(name) > 240 or path.is_absolute() or path.as_posix() != name
            or any(part in (".", "..") or part.endswith((".", " "))
                   or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
                   or part.split(".")[0].upper() in {
                       "CON", "PRN", "AUX", "NUL",
                       *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
                   for part in path.parts)):
        raise ValueError(f"Unsafe bundle path: {name!r}")
    return path


def data_path(name: str) -> bool:
    return (name in CONFIG_FILES or name in ("registry/sources.jsonl", "registry/runs.jsonl")
            or name.startswith(("raw/archive/", "evidence/"))
            or (name.startswith("wiki/") and name.endswith(".md")))


def data_files(root: Path) -> dict[str, Path]:
    result = {}
    for folder in DATA_FOLDERS:
        for path in sorted((root / folder).rglob("*")):
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"Linked files are not portable: {path.name}")
            if path.is_file():
                name = path.relative_to(root).as_posix()
                portable_path(name)
                if data_path(name):
                    result[name] = path
    for name in CONFIG_FILES:
        path = root / name
        if path.is_file():
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"Linked configuration is not portable: {name}")
            result[name] = path
    return result


class KnowledgeBases:
    def __init__(self, home: Path):
        self.home = home.resolve()
        self.folder = self.home / ".local" / "knowledge-bases"
        self.selection = self.folder / "active.json"

    def catalog(self) -> list[dict]:
        entries = [{"id": "home", "name": "My knowledge graph"}]
        for path in sorted(self.folder.glob("*/metadata.json")):
            if re.fullmatch(r"[a-f0-9]{32}", path.parent.name):
                entry = json.loads(path.read_text(encoding="utf-8"))
                entries.append({"id": path.parent.name, "name": entry["name"]})
        return entries

    def root(self, identifier: str) -> Path:
        if identifier == "home":
            return self.home
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise ValueError("Select a saved knowledge base.")
        root = self.folder / identifier / "workspace"
        if not root.is_dir() or root.is_symlink() or not root.resolve().is_relative_to(self.folder):
            raise ValueError("Knowledge base not found.")
        return root

    def current(self) -> dict:
        for entry in self.catalog():
            if self.root(entry["id"]) == W.ROOT.resolve():
                return entry
        raise ValueError("The active knowledge base is not registered.")

    def saved(self) -> str:
        return json.loads(self.selection.read_text(encoding="utf-8"))["id"] if self.selection.exists() else "home"

    def remember(self, identifier: str) -> None:
        self.root(identifier)
        write_atomic(self.selection, json.dumps({"id": identifier}))

    def runtime_files(self, root: Path) -> None:
        shutil.copyfile(self.home / "AI.md", root / "AI.md")
        (root / "config").mkdir(exist_ok=True)
        shutil.copyfile(self.home / "config" / "wiki.yaml", root / "config" / "wiki.yaml")
        for name in ("schemas", "templates"):
            shutil.copytree(self.home / name, root / name, dirs_exist_ok=True)

    def validate(self, root: Path) -> list[dict]:
        source_schema = json.loads((self.home / "schemas" / "source-manifest.schema.json").read_text(encoding="utf-8"))
        seen = set()
        for source in W.read_jsonl(root / "registry" / "sources.jsonl"):
            if not isinstance(source, dict) or W.validate_schema(source, source_schema):
                raise ValueError("Invalid source registry in bundle.")
            sid = source["id"]
            if sid in seen:
                raise ValueError(f"Duplicate source identifier: {sid}")
            seen.add(sid)
            for name in [source["archived_path"], *source["extraction"]["evidence_files"]]:
                portable_path(name)
                prefix = f"raw/archive/{sid}/" if name == source["archived_path"] else f"evidence/{sid}/"
                if not name.startswith(prefix) or not (root / name).is_file():
                    raise ValueError(f"Missing or invalid source/evidence path: {name}")
            original = root / source["archived_path"]
            if W.sha256_file(original) != source["sha256"] or original.stat().st_size != source["size_bytes"]:
                raise ValueError(f"Original source integrity check failed: {sid}")
        page_schema = json.loads((self.home / "schemas" / "page.schema.json").read_text(encoding="utf-8"))
        for page in W.iter_pages(wiki_root=root / "wiki"):
            if page.error:
                raise ValueError(f"Invalid Markdown page: {page.rel}: {page.error}")
            if not isinstance(page.meta, dict) or W.validate_schema(page.meta, page_schema):
                raise ValueError(f"Invalid frontmatter: {page.rel}")
            for source in page.meta.get("sources") or []:
                if not isinstance(source, dict):
                    raise ValueError(f"Invalid page sources: {page.rel}")
                resource = source.get("resource")
                if resource and (not isinstance(resource, str) or "\\" in resource
                                 or not W.resolve_link(page.path, resource).is_relative_to(root / "raw" / "archive")):
                    raise ValueError(f"Source reference escapes the source archive: {page.rel}")
            for relation in page.xw.get("relations") or []:
                if (not isinstance(relation, dict) or not isinstance(relation.get("target"), str)
                        or "\\" in relation["target"]
                        or not W.resolve_link(page.path, relation["target"]).is_relative_to(root / "wiki")):
                    raise ValueError(f"Relation escapes the wiki: {page.rel}")
        run_tool("build.py", root=root)
        findings = json.loads(run_tool("lint.py", "--json", root=root, expected_codes=(0, 1)))
        errors = [item for item in findings if item["level"] == "error"]
        if errors:
            raise ValueError("Knowledge bundle validation failed: " + "; ".join(
                f"{item['where']}: {item['message']}" for item in errors[:5]))
        return findings

    def export(self, root: Path, name: str) -> bytes:
        before = {name: W.sha256_file(path) for name, path in data_files(root).items()}
        with tempfile.TemporaryDirectory(prefix="wiki-export-") as directory:
            staged = Path(directory)
            for relative, path in data_files(root).items():
                target = staged / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
            if before != {name: W.sha256_file(path) for name, path in data_files(staged).items()}:
                raise ValueError("The knowledge base changed during export. Retry when idle.")
            self.runtime_files(staged)
            self.validate(staged)
            files = data_files(staged)
            files[GRAPH] = staged / GRAPH
            if (len(files) > MAX_FILES or any(p.stat().st_size > MAX_BUNDLE for p in files.values())
                    or sum(p.stat().st_size for p in files.values()) > MAX_EXPANDED):
                raise ValueError("Knowledge base exceeds the portable bundle limits (5,000 files / 512 MiB).")
            manifest = {"format": "audi-wiki-kg", "version": 1, "name": name,
                        "files": {relative: W.sha256_file(path) for relative, path in files.items()}}
            encoded_manifest = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
            if sum(p.stat().st_size for p in files.values()) + len(encoded_manifest) > MAX_EXPANDED:
                raise ValueError("Knowledge bundle exceeds the expanded size limit.")
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("bundle.json", encoded_manifest)
                for relative, path in files.items():
                    archive.write(path, relative)
            if buffer.tell() > MAX_BUNDLE:
                raise ValueError("The compressed knowledge bundle exceeds 100 MiB.")
            return buffer.getvalue()

    def import_bundle(self, content: bytes, name: str = "") -> dict:
        if not content or len(content) > MAX_BUNDLE:
            raise ValueError("Choose a knowledge bundle of at most 100 MiB.")
        self.folder.mkdir(parents=True, exist_ok=True)
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                infos = archive.infolist()
                names = [info.filename for info in infos]
                if (len(infos) > MAX_FILES + 1 or len({n.casefold() for n in names}) != len(names)
                        or sum(info.file_size for info in infos) > MAX_EXPANDED
                        or any(info.file_size > MAX_BUNDLE for info in infos)):
                    raise ValueError("Bundle has duplicate paths or exceeds the file/size limits.")
                for info in infos:
                    portable_path(info.filename)
                    if (info.flag_bits & 1 or info.is_dir()
                            or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
                            or not (info.filename == "bundle.json" or info.filename == GRAPH or data_path(info.filename))):
                        raise ValueError(f"Unsupported bundle entry: {info.filename}")
                if "bundle.json" not in names:
                    raise ValueError("Not a portable wiki bundle: bundle.json is missing.")
                if archive.getinfo("bundle.json").file_size > 2 * 1024 * 1024:
                    raise ValueError("Bundle manifest is too large.")
                manifest = json.loads(archive.read("bundle.json"))
                if (not isinstance(manifest, dict) or manifest.get("format") != "audi-wiki-kg"
                        or manifest.get("version") != 1 or not isinstance(manifest.get("files"), dict)):
                    raise ValueError("Unsupported knowledge bundle format or version.")
                if set(manifest["files"]) != set(names) - {"bundle.json"} or GRAPH not in names:
                    raise ValueError("Bundle manifest does not match its data and graph files.")
                label = name.strip() or manifest.get("name")
                if not isinstance(label, str) or not label.strip() or len(label) > 80 or re.search(r"[\x00-\x1f]", label):
                    raise ValueError("Name the knowledge base using 1-80 printable characters.")
                identifier = uuid.uuid4().hex
                with tempfile.TemporaryDirectory(prefix=".import-", dir=self.folder) as directory:
                    container = Path(directory)
                    root = container / "workspace"
                    root.mkdir()
                    for relative, expected in manifest["files"].items():
                        data = archive.read(relative)
                        if hashlib.sha256(data).hexdigest() != expected:
                            raise ValueError(f"Bundle checksum failed: {relative}")
                        path = root / relative
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(data)
                    supplied_graph = json.loads((root / GRAPH).read_text(encoding="utf-8"))
                    self.runtime_files(root)
                    findings = self.validate(root)
                    if supplied_graph != json.loads((root / GRAPH).read_text(encoding="utf-8")):
                        raise ValueError("The supplied graph does not match the Markdown pages and relations.")
                    metadata = {"name": label.strip(), "imported_at": W.now_iso(), "findings": findings}
                    write_atomic(container / "metadata.json", json.dumps(metadata, ensure_ascii=False))
                    replace_atomic(container, self.folder / identifier)
                return {"id": identifier, "name": label.strip(), "findings": findings}
        except (zipfile.BadZipFile, UnicodeError, NotImplementedError) as exc:
            raise ValueError(f"Unreadable knowledge bundle: {exc}") from exc
