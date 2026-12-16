"""Isolated source-update proposals and recoverable, conflict-checked merges."""
from __future__ import annotations

import difflib
import json
import shutil
import stat
from pathlib import Path

import wikilib as W
from services.copilot_ingestion import WikiTools, run_tool, write_atomic

SNAPSHOT_PATHS = ("AI.md", "wiki", "registry", "raw/archive", "evidence",
                  "config", "schemas", "templates")

class MergeRecoveryError(RuntimeError):
    """A failed rollback requires recovery before any further Copilot work."""


def fingerprint(root: Path) -> dict[str, str]:
    result = {}
    for relative in SNAPSHOT_PATHS:
        start = root / relative
        files = [start] if start.is_file() else sorted(start.rglob("*")) if start.exists() else []
        for path in files:
            if not path.is_file():
                continue
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"Workspace contains a file outside its root: {relative}")
            result[path.relative_to(root).as_posix()] = W.sha256_file(path)
    return result


def copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(target, source.read_bytes())
    shutil.copystat(source, target)


class UpdateProposal:
    def __init__(self, job_id: str):
        self.folder = W.ROOT / ".local" / "proposals" / job_id
        self.root = self.folder / "workspace"
        self.manifest = self.folder / "manifest.json"
        self.journal = self.folder / "merge.json"

    def prepare(self) -> None:
        baseline = fingerprint(W.ROOT)
        self.root.mkdir(parents=True, exist_ok=False)
        for relative in baseline:
            copy_file(W.ROOT / relative, self.root / relative)
        if fingerprint(W.ROOT) != baseline or fingerprint(self.root) != baseline:
            raise ValueError("The wiki changed while preparing this update. Retry with the current source.")
        write_atomic(self.manifest, json.dumps({"baseline": baseline}))

    def finalize(self, source_id: str | None) -> list[str]:
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        if fingerprint(W.ROOT) != data["baseline"]:
            raise ValueError("The wiki changed during this proposal. Prepare a new update.")
        proposed = fingerprint(self.root)
        if data["baseline"].keys() - proposed.keys():
            raise ValueError("An update proposal cannot delete existing files.")
        changes = sorted(path for path, digest in proposed.items() if data["baseline"].get(path) != digest)
        access = WikiTools(source_id, lambda message: None, root=self.root)
        diffs = []
        for relative in changes:
            path = Path(relative)
            new_source_file = source_id is not None and relative.startswith((f"raw/archive/{source_id}/", f"evidence/{source_id}/"))
            page = relative.startswith("wiki/") and path.suffix == ".md"
            allowed = relative in ("registry/runs.jsonl", "config/relations.yaml")
            allowed |= source_id is not None and relative == "registry/sources.jsonl"
            allowed |= new_source_file and relative not in data["baseline"]
            allowed |= page and (path.name in W.RESERVED or access.public_page(access.page(self.root / relative)))
            if not allowed:
                raise ValueError(f"Unexpected proposed change: {relative}")
            if (page and path.name not in W.RESERVED) or relative == "config/relations.yaml":
                before = (W.ROOT / relative).read_text(encoding="utf-8") if relative in data["baseline"] else ""
                after = (self.root / relative).read_text(encoding="utf-8")
                diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                                  fromfile=f"current/{relative}", tofile=f"proposed/{relative}"))
                diffs.append({"path": relative, "diff": diff})
        if not diffs:
            raise ValueError("Copilot produced no reviewable page changes.")
        data.update(proposed=proposed, changes=changes, diffs=diffs)
        write_atomic(self.manifest, json.dumps(data, ensure_ascii=False))
        return [item["path"] for item in diffs]

    def preview(self) -> dict:
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        return {"changes": data["diffs"]}

    def check_current(self) -> dict:
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        if fingerprint(W.ROOT) != data["baseline"]:
            raise ValueError("The wiki changed since this proposal. Prepare a new update before merging.")
        if fingerprint(self.root) != data["proposed"]:
            raise ValueError("The stored proposal changed. Prepare a new update; it cannot be merged safely.")
        return data

    def _rollback(self, data: dict) -> None:
        for relative in reversed(data["changes"]):
            target = W.ROOT / relative
            if target.exists() and W.sha256_file(target) not in (
                data["baseline"].get(relative), data["proposed"].get(relative)
            ):
                raise RuntimeError(f"Cannot restore externally changed file {relative}; backups: {self.folder}")
            if relative in data["baseline"]:
                copy_file(self.folder / "backup" / relative, target)
            elif target.exists():
                target.chmod(target.stat().st_mode | stat.S_IWRITE)
                target.unlink()
                parent = target.parent
                while parent != W.ROOT and not any(parent.iterdir()):
                    parent.rmdir()
                    parent = parent.parent
        run_tool("build.py")
        write_atomic(self.journal, json.dumps({"state": "rolled_back"}))

    def recover(self) -> str | None:
        if not self.journal.exists():
            return None
        state = json.loads(self.journal.read_text(encoding="utf-8"))["state"]
        if state == "applying":
            data = json.loads(self.manifest.read_text(encoding="utf-8"))
            self._rollback(data)
            return "rolled_back"
        return state

    def merge(self) -> None:
        data = self.check_current()
        run_tool("build.py", root=self.root)
        run_tool("lint.py", "--json", root=self.root)
        self.check_current()
        for relative in data["changes"]:
            if relative in data["baseline"]:
                copy_file(W.ROOT / relative, self.folder / "backup" / relative)
        write_atomic(self.journal, json.dumps({"state": "applying"}))
        try:
            for relative in sorted(data["changes"], key=lambda p: (
                0 if p.startswith(("raw/", "evidence/")) else 1 if p.startswith("registry/") else 2, p
            )):
                copy_file(self.root / relative, W.ROOT / relative)
            run_tool("build.py")
            run_tool("lint.py", "--json")
            write_atomic(self.journal, json.dumps({"state": "committed"}))
        except Exception as exc:
            try:
                self._rollback(data)
            except Exception as recovery_error:
                raise MergeRecoveryError(f"Merge failed ({exc}); rollback also failed ({recovery_error}). "
                                   f"Stop writing to the wiki and restore backups from {self.folder}.") from exc
            raise RuntimeError(f"Merge failed; original files were restored: {exc}") from exc
