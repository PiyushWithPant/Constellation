"""Constellation local UI. Run with .venv\\Scripts\\python.exe tools\\webapp.py."""
from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import copy
import errno
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from http.client import HTTPConnection, HTTPException
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

import wikilib as W
import review as page_review
from build import graph_html, node_details
from services.copilot_ingestion import DEFAULT_PET_NAME, CopilotAgent, check_policy, normalize_pet_name, run_tool, write_atomic
from services.wiki_workflows import MergeRecoveryError, UpdateProposal
from services.knowledge_bases import KnowledgeBases, MAX_BUNDLE
from services.team_store import AccessDenied, SESSION_SECONDS, TeamStore, digest
from services.usage import ACTOR, REPORT, UsageStore, account_key
from web_assets import PERSONAL_ASSETS, read_asset

MAX_UPLOAD = 25 * 1024 * 1024
MAX_UPDATE_REQUEST = MAX_UPLOAD + 64 * 1024
MAX_UPDATE_INSTRUCTIONS = 4000
VIEW_PATHS = {"/", "/login", "/overview", "/dashboard", "/ingest", "/pages",
              "/copilot", "/copilot/ingest", "/copilot/update", "/copilot/health",
              "/search", "/settings", "/settings/usage", "/about", "/teams", "/copilot/review"}
LOCAL_TEAM_COOKIE = "wiki_local_team"
TERMINAL = {"completed", "partial", "duplicate", "blocked", "failed", "awaiting_merge", "discarded"}
LOG = logging.getLogger("wiki.web")


def safe_filename(name: str) -> str:
    if (not name or len(name) > 160 or name.startswith((".", "-"))
            or name.endswith((".", " ")) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or name.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL",
                *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}):
        raise ValueError("Choose a plain document filename without paths or special characters.")
    return name


def update_request(content_type: str, content: bytes) -> tuple[str, bytes, str | None, str]:
    if content_type.split(";", 1)[0].strip().lower() == "application/json":
        data = json.loads(content)
        if not isinstance(data, dict) or set(data) - {"source_id", "instructions"}:
            raise ValueError("Send update instructions and an optional source_id.")
        if data.get("source_id") is not None and not isinstance(data["source_id"], str):
            raise ValueError("source_id must be a registered source ID or empty.")
        return "", b"", data.get("source_id") or None, data.get("instructions", "")
    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii") + content)
    if message.get_content_type() != "multipart/form-data" or not message.is_multipart() or message.defects:
        raise ValueError("Send update instructions as JSON, or a multipart form with an optional document.")
    fields: dict[str, str] = {}
    seen = set()
    name, document = "", b""
    for part in message.iter_parts():
        field = part.get_param("name", header="content-disposition")
        if (part.get_content_disposition() != "form-data" or part.is_multipart() or part.defects
                or field not in {"document", "source_id", "instructions"} or field in seen):
            raise ValueError("Invalid or repeated update form field.")
        payload = part.get_payload(decode=True)
        if not isinstance(payload, bytes):
            raise ValueError("Invalid update field content.")
        seen.add(field)
        if field == "document":
            name, document = safe_filename(part.get_filename() or ""), payload
        else:
            if part.get_filename() is not None or len(payload) > 64 * 1024:
                raise ValueError("Update text fields are too large or contain a file.")
            fields[field] = payload.decode("utf-8")
    return name, document, fields.get("source_id") or None, fields.get("instructions", "")


def cleanup_upload(path: Path) -> None:
    for attempt in range(6):
        try:
            path.unlink(missing_ok=True)
            folder = path.parent
            if folder.is_dir() and not any(folder.iterdir()):
                # OneDrive can mark empty upload folders read-only on Windows.
                folder.chmod(folder.stat().st_mode | stat.S_IWRITE)
                folder.rmdir()
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.05 * 2 ** attempt)


class App:
    def __init__(self, usage_home: Path | None = None):
        self.lock = threading.RLock()
        self.token = secrets.token_urlsafe(32)
        self.jobs: dict[str, dict] = {}
        self.chats: dict[str, dict] = {}
        self.recovery_error: str | None = None
        self.connection = {"state": "disconnected", "message": "Connect to check Copilot availability."}
        self.usage = UsageStore((usage_home or W.ROOT) / ".local" / "usage.sqlite3")
        self.quota: dict = {}
        self.quota_attempt_at = 0.0
        self.quota_received_at = 0.0
        self.quota_future: concurrent.futures.Future | None = None
        self.worker = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="wiki-ingest")
        self.tasks: list[concurrent.futures.Future] = []
        self.export_download: tuple[str, bytes, float] | None = None
        self.team_hub_process = None
        self.team_hub_stop: Path | None = None
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.loop_thread.start()
        self.agent = CopilotAgent(self.set_connection, self.usage)
        try:
            self.usage.recover()
        except (OSError, sqlite3.Error) as exc:
            self.agent.usage_failure(exc)
        self.load_history()

    def load_history(self) -> None:
        self.local = W.ROOT / ".local"
        self.jobs_dir, self.chats_dir = self.local / "jobs", self.local / "chats"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.chats_dir.mkdir(parents=True, exist_ok=True)
        self.jobs, self.chats = {}, {}
        self.recovery_error = None
        try:
            page_review.recover_reviews()
        except page_review.ReviewRecoveryError as exc:
            LOG.exception("Human page publication recovery failed")
            self.recovery_error = str(exc)
        for path in sorted(self.jobs_dir.glob("*.json")):
            job = json.loads(path.read_text(encoding="utf-8"))
            job.setdefault("operation", "ingest")
            recovered = UpdateProposal(job["id"]).recover() if job["operation"] == "update" else None
            if recovered == "rolled_back":
                job.update(status="failed", error="The interrupted merge was rolled back. Prepare a new proposal.")
                self.save(job)
            if job["status"] not in TERMINAL:
                if recovered == "committed":
                    job.update(status="partial" if job.get("partial") else "completed",
                               pages=job.get("proposed_paths", []), error=None)
                else:
                    job.update(status="failed", error="Server stopped during this job. Retry safely."
                               + (" The interrupted merge was rolled back." if recovered == "rolled_back" else ""))
                self.save(job)
            self.jobs[job["id"]] = job
        for path in self.chats_dir.glob("*.json"):
            chat = json.loads(path.read_text(encoding="utf-8"))
            if chat["id"] != path.stem or not re.fullmatch(r"[a-f0-9]{32}", chat["id"]):
                raise ValueError(f"Invalid chat history identifier in {path.name}.")
            if chat["messages"][-1].get("status") == "pending":
                chat["messages"][-1].update(status="failed", error="Server stopped while answering. Send your question again.")
                chat["revision"] += 1
                self.save_chat(chat)
            self.chats[chat["id"]] = chat

    def set_connection(self, state: dict) -> None:
        with self.lock:
            if state.get("state") != "ready" or account_key(state.get("account")) != account_key(self.connection.get("account")):
                self.quota = {}
                self.quota_attempt_at = 0
                self.quota_received_at = 0
            self.connection = state

    def refresh_quota(self, force: bool = False) -> None:
        with self.lock:
            account = account_key(self.connection.get("account"))
            if self.busy() or self.connection["state"] in ("connecting", "signing_in", "sign_in"):
                return
            if (self.connection["state"] != "ready" or account is None) and not force:
                return
            if self.quota_future is not None and not self.quota_future.done():
                return
            if time.monotonic() - self.quota_attempt_at < (15 if force else 120):
                return
            self.quota_attempt_at = time.monotonic()
            future = asyncio.run_coroutine_threadsafe(self.agent.account_quota(), self.loop)
            self.quota_future = future

            def finished(result: concurrent.futures.Future) -> None:
                if result.cancelled():
                    return
                exc = result.exception()
                if exc is not None:
                    LOG.warning("Account allowance refresh failed (%s).", type(exc).__name__)
                with self.lock:
                    current_account = account_key(self.connection.get("account"))
                    if self.connection["state"] != "ready" or (account is not None and current_account != account):
                        if account is None and exc is not None:
                            self.quota = {"error": "The provider allowance could not be refreshed. Connect Copilot and try again."}
                        return
                    if exc is None and result.result().get("account") != current_account:
                        return
                    if exc is not None:
                        self.quota = self.quota | {"account": current_account, "stale": True,
                                                  "error": "The provider allowance could not be refreshed. Try again."}
                    else:
                        self.quota = result.result() | {"stale": False}
                        self.quota_received_at = time.monotonic()
            future.add_done_callback(finished)

    def usage_details(self, actor: str | None = None, *, quota_allowed: bool = True, period: str = "month") -> dict:
        with self.lock:
            account = account_key(self.connection.get("account")) if self.connection["state"] == "ready" else None
            summary = self.usage.summary(actor or account or "not-connected", period)
            if not quota_allowed:
                quota = {"status": "restricted", "message": "Charged to the host account. Its balance is visible only to the team owner."}
            elif account is None:
                quota = {"status": "unavailable", "message": self.quota.get("error") or
                         "Connect Copilot to read your account allowance."}
            else:
                self.refresh_quota()
                quota = copy.deepcopy(self.quota) if self.quota.get("account") == account else {}
                quota.setdefault("status", "unavailable")
                quota["stale"] = quota.get("stale", False) or time.monotonic() - self.quota_received_at > 300
                quota.setdefault("message", "Waiting for the provider's account allowance.")
            if quota_allowed:
                quota["refreshing"] = self.quota_future is not None and not self.quota_future.done()
            return summary | {"account_balance": quota, "actor": actor or account,
                              "scope": "Your activity in this Team workspace" if actor else "Your activity across Personal knowledge bases",
                              "warning": getattr(self.agent, "usage_warning", None)}

    def run_ai(self, coroutine, actor: str | None = None, *, job: dict | None = None):
        async def attributed():
            token = ACTOR.set(actor)
            report_token = REPORT.set((lambda report: self.update(job, usage=report)) if job is not None else None)
            try:
                return await coroutine
            finally:
                REPORT.reset(report_token)
                ACTOR.reset(token)
                with self.lock:
                    self.quota_attempt_at = 0
                    if self.quota:
                        self.quota["stale"] = True
        return asyncio.run_coroutine_threadsafe(attributed(), self.loop).result()

    def verified_identity(self) -> dict:
        if self.connection["state"] != "ready":
            raise AccessDenied("Connect your Copilot account before entering the team workspace.")
        return asyncio.run_coroutine_threadsafe(self.agent.identity(), self.loop).result(timeout=100)

    def save(self, job: dict) -> None:
        path = self.jobs_dir / f"{job['id']}.json"
        write_atomic(path, json.dumps(job, indent=2, ensure_ascii=False))

    def update(self, job: dict, **fields) -> None:
        with self.lock:
            job.update(fields, updated_at=W.now_iso())
            self.save(job)

    def progress(self, job: dict, message: str) -> None:
        with self.lock:
            job["events"].append({"at": W.now_iso(), "message": message})
            self.save(job)

    def snapshot(self) -> dict:
        with self.lock:
            return {"connection": copy.deepcopy(self.connection), "token": self.token,
                    "jobs": copy.deepcopy(sorted(self.jobs.values(), key=lambda j: j["created_at"], reverse=True)),
                    "chats": [{"id": c["id"], "title": c["title"], "updated_at": c["updated_at"],
                               "revision": c["revision"], "status": c["messages"][-1]["status"],
                               "persona": c.get("persona", "copilot")}
                              for c in sorted(self.chats.values(),
                                              key=lambda c: (c["updated_at"], c.get("updated_order", 0)), reverse=True)],
                    "workspace": str(self.local.parent.resolve()),
                    "capabilities": ["source_updates", "health_checks", "page_review", "audie_chat"],
                    "busy": self.busy(),
                    "recovery_error": self.recovery_error,
                    "max_upload": MAX_UPLOAD}

    def busy(self) -> bool:
        return (bool(self.recovery_error) or any(not task.done() for task in self.tasks)
                or any(j["status"] not in TERMINAL for j in self.jobs.values())
                or any(c["messages"][-1].get("status") == "pending" for c in self.chats.values()))

    def enqueue(self, callback: Callable[..., None], *args: object) -> None:
        self.tasks = [task for task in self.tasks if not task.done()]
        self.tasks.append(self.worker.submit(callback, *args))

    def publish_page(self, data: dict) -> dict:
        with self.lock:
            if self.busy():
                raise ValueError("Wait for the current operation to finish before publishing a page.")
            try:
                return page_review.publish_review(data)
            except page_review.ReviewRecoveryError as exc:
                self.recovery_error = str(exc)
                raise

    def switch_knowledge_base(self, store: KnowledgeBases, identifier: str) -> None:
        with self.lock:
            if self.busy() or self.connection["state"] in ("connecting", "signing_in"):
                raise ValueError("Wait for the current operation or sign-in before switching knowledge bases.")
            root = store.root(identifier)
            if root == W.ROOT.resolve():
                return
            if identifier != "home":
                store.runtime_files(root)
                run_tool("build.py", root=root)
            previous = (W.ROOT, self.local, self.jobs_dir, self.chats_dir,
                        self.jobs, self.chats, self.recovery_error)
            committed = False
            try:
                W.set_root(root)
                self.load_history()
                store.remember(identifier)
                committed = True
            finally:
                if not committed:
                    old_root, self.local, self.jobs_dir, self.chats_dir, self.jobs, self.chats, self.recovery_error = previous
                    W.set_root(old_root)
            self.token = secrets.token_urlsafe(32)
            self.export_download = None

    def save_chat(self, chat: dict) -> None:
        write_atomic(self.chats_dir / f"{chat['id']}.json", json.dumps(chat, indent=2, ensure_ascii=False))

    def get_chat(self, chat_id: str) -> dict:
        with self.lock:
            if not re.fullmatch(r"[a-f0-9]{32}", chat_id) or chat_id not in self.chats:
                raise KeyError("Chat not found.")
            return copy.deepcopy(self.chats[chat_id])

    def delete_chat(self, chat_id: str) -> None:
        with self.lock:
            chat = self.get_chat(chat_id)
            if chat["messages"][-1].get("status") == "pending":
                raise ValueError("Wait for this answer to finish before deleting the chat.")
            (self.chats_dir / f"{chat_id}.json").unlink()
            del self.chats[chat_id]

    def rename_chat(self, chat_id: str, title: str) -> dict:
        if not isinstance(title, str):
            raise ValueError("Enter a chat name of 1-80 characters.")
        title = " ".join(title.split())
        if not title or len(title) > 80 or re.search(r"[\x00-\x1f\x7f]", title):
            raise ValueError("Enter a chat name of 1-80 characters without control characters.")
        with self.lock:
            chat = self.get_chat(chat_id)
            chat.update(title=title, updated_at=W.now_iso(), updated_order=time.time_ns(),
                        revision=chat["revision"] + 1)
            self.save_chat(chat)
            self.chats[chat_id] = chat
            return copy.deepcopy(chat)

    def ask(self, message: str, chat_id: str | None = None, persona: str = "copilot",
            pet_name: object = DEFAULT_PET_NAME, *, usage_actor: str | None = None) -> dict:
        check_policy()
        if persona not in ("copilot", "audie"):
            raise ValueError("Choose a supported chat persona: copilot or audie.")
        pet_name = normalize_pet_name(pet_name)
        if not isinstance(message, str) or not message.strip() or len(message) > 4000:
            raise ValueError("Ask a non-empty question of at most 4,000 characters.")
        if chat_id is not None and not isinstance(chat_id, str):
            raise ValueError("Invalid chat identifier.")
        with self.lock:
            if self.connection["state"] != "ready":
                raise ValueError("Connect and sign in to Copilot before asking a question.")
            if self.busy():
                raise ValueError("Wait for the current Copilot answer or ingestion to finish.")
            chat = self.get_chat(chat_id) if chat_id else {
                "id": uuid.uuid4().hex, "title": " ".join(message.split())[:80],
                "created_at": W.now_iso(), "updated_at": W.now_iso(), "revision": 0, "messages": [],
                "persona": persona,
            }
            if chat.get("persona", "copilot") != persona:
                raise ValueError("This conversation belongs to a different chat persona. Select the matching chat.")
            if len(chat["messages"]) >= 64 or sum(len(m["content"]) for m in chat["messages"]) + len(message) > 120000:
                raise ValueError("This conversation has reached its context limit. Start a new chat.")
            if persona == "audie":
                chat["pet_name"] = pet_name
            chat["usage_actor"] = usage_actor
            chat["messages"].extend([
                {"role": "user", "content": message.strip()},
                {"role": "assistant", "content": "", "status": "pending", "sources": [],
                 "activity": "Connecting to your Copilot...", "error": None},
            ])
            chat.update(updated_at=W.now_iso(), updated_order=time.time_ns(), revision=chat["revision"] + 1)
            self.save_chat(chat)
            self.chats[chat["id"]] = chat
            self.enqueue(self.process_chat, chat["id"])
            return copy.deepcopy(chat)

    def process_chat(self, chat_id: str) -> None:
        def progress(message: str) -> None:
            with self.lock:
                chat = self.chats[chat_id]
                chat["messages"][-1]["activity"] = message
                chat["revision"] += 1

        def partial(content: str) -> None:
            with self.lock:
                chat = self.chats[chat_id]
                chat["messages"][-1]["content"] = content
                chat["revision"] += 1

        try:
            chat = self.get_chat(chat_id)
            history = []
            for index in range(0, len(chat["messages"]) - 2, 2):
                if chat["messages"][index + 1]["status"] == "completed":
                    history.extend(chat["messages"][index:index + 2])
            history.append(chat["messages"][-2])
            answer_task = (self.agent.chat(history, progress, partial, persona="audie",
                                          pet_name=chat.get("pet_name", DEFAULT_PET_NAME))
                           if chat.get("persona") == "audie" else self.agent.chat(history, progress, partial))
            answer, sources = self.run_ai(answer_task, chat.get("usage_actor"))
            with self.lock:
                updated = self.get_chat(chat_id)
                updated["messages"][-1].update(content=answer, sources=sources, status="completed", activity="")
                updated.update(updated_at=W.now_iso(), updated_order=time.time_ns(), revision=updated["revision"] + 1)
                self.save_chat(updated)
                self.chats[chat_id] = updated
        except Exception as exc:
            LOG.exception("Copilot chat %s failed", chat_id)
            with self.lock:
                chat = self.chats[chat_id]
                chat["messages"][-1].update(status="failed", error=str(exc), activity="")
                chat.update(updated_at=W.now_iso(), updated_order=time.time_ns(), revision=chat["revision"] + 1)
                try:
                    self.save_chat(chat)
                except OSError as save_exc:
                    LOG.exception("Could not save chat failure")
                    chat["messages"][-1]["error"] += f" Chat history could not be saved: {save_exc}"

    def connect(self, login=False) -> None:
        with self.lock:
            if self.connection["state"] in ("connecting", "signing_in"):
                raise ValueError("A connection or sign-in is already in progress.")
            if self.busy():
                raise ValueError("Wait for the current Copilot answer or ingestion before reconnecting.")
            self.connection = {"state": "connecting", "message": "Starting the Copilot runtime..."}
        future = asyncio.run_coroutine_threadsafe(self.agent.login() if login else self.agent.connect(), self.loop)

        def finished(f):
            try:
                f.result()
            except Exception as exc:
                LOG.warning("Copilot connection failed: %s", exc)
                self.set_connection({"state": "error", "message": str(exc)})
        future.add_done_callback(finished)

    def cancel_login(self) -> None:
        with self.lock:
            if self.connection["state"] != "signing_in":
                raise ValueError("No sign-in is currently in progress.")
            self.connection = {"state": "connecting", "message": "Cancelling sign-in..."}
        future = asyncio.run_coroutine_threadsafe(self.agent.cancel_login(), self.loop)

        def finished(f):
            try:
                f.result()
            except Exception as exc:
                LOG.warning("Could not cancel sign-in: %s", exc)
                self.set_connection({"state": "error", "message": f"Could not cancel sign-in: {exc}"})
        future.add_done_callback(finished)

    def sources(self) -> list[dict]:
        return [{"id": s["id"], "name": s["original_name"], "status": s["status"]}
                for s in W.read_jsonl(W.SOURCES_JSONL)
                if s.get("classification") == "Public" and s["status"] not in ("deleted", "superseded")
                and not s.get("superseded_by")]

    def get_job(self, job_id: str) -> dict:
        with self.lock:
            if not re.fullmatch(r"[a-f0-9]{32}", job_id) or job_id not in self.jobs:
                raise KeyError("Job not found.")
            return copy.deepcopy(self.jobs[job_id])

    def submit(self, name: str, content: bytes, *, supersedes: str | None = None,
               instructions: str = "", usage_actor: str | None = None) -> dict:
        check_policy()
        if not isinstance(instructions, str) or len(instructions) > MAX_UPDATE_INSTRUCTIONS:
            raise ValueError("Update instructions must be text of at most 4000 characters.")
        instructions = instructions.strip()
        has_document = bool(name or content)
        if not has_document and not instructions:
            raise ValueError("Provide a document or update instructions, or both.")
        if has_document:
            safe_filename(name)
            if not content or len(content) > MAX_UPLOAD:
                raise ValueError("Document must be non-empty and at most 25 MiB.")
            if instructions and not supersedes:
                raise ValueError("Select the current source being replaced by the document.")
        if supersedes is not None and (not isinstance(supersedes, str) or not re.fullmatch(r"src-\d{4,}", supersedes)):
            raise ValueError("Select a current, registered Public source to update.")
        updating = supersedes is not None or bool(instructions)
        with self.lock:
            if self.connection["state"] != "ready":
                raise ValueError("Connect and sign in to Copilot before uploading.")
            if self.busy():
                raise ValueError("One Copilot operation at a time; wait for the current answer or ingestion.")
            if supersedes is not None and supersedes not in {s["id"] for s in self.sources()}:
                raise ValueError("Select a current, registered Public source to update.")
            jid = uuid.uuid4().hex
            if has_document:
                folder = self.local / "uploads" / jid
                folder.mkdir(parents=True)
                (folder / name).write_bytes(content)
            job = {"id": jid, "operation": "update" if updating else "ingest",
                   "filename": name if has_document else "Instruction-based update",
                   "has_document": has_document, "instructions": instructions,
                   "status": "queued", "created_at": W.now_iso(),
                   "updated_at": W.now_iso(), "events": [], "pages": [], "error": None, "report": ""}
            if supersedes:
                job["supersedes"] = supersedes
            job["usage_actor"] = usage_actor
            self.save(job)
            self.jobs[jid] = job
            self.enqueue(self.process_update if updating else self.process, job)
            return copy.deepcopy(job)

    def process_update(self, job: dict) -> None:
        try:
            check_policy()
            self.update(job, status="running")
            state = asyncio.run_coroutine_threadsafe(self.agent.connect(), self.loop).result()
            if state["state"] != "ready":
                raise RuntimeError("Sign in to Copilot before preparing an update.")
            previous = job.get("supersedes")
            has_document = job.get("has_document", True)
            if has_document and not previous:
                raise ValueError("Select the current source being replaced by the document.")
            if previous and previous not in {s["id"] for s in self.sources()}:
                raise ValueError("The previous source is no longer current or Public.")
            proposal = UpdateProposal(job["id"])
            self.progress(job, "Creating an isolated proposal. The live wiki and originals will not change.")
            proposal.prepare()
            sid = None
            if has_document:
                incoming = proposal.root / "raw" / "incoming" / job["filename"]
                incoming.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.local / "uploads" / job["id"] / job["filename"], incoming)
                result = json.loads(run_tool("ingest.py", str(incoming), "--supersedes", previous,
                                             root=proposal.root))[0]
                if result["outcome"] == "duplicate":
                    if not job.get("instructions"):
                        self.update(job, status="duplicate", report=f"Same content already registered as {result['of']}. "
                                    "No update or source-version link was applied.")
                        return
                    self.progress(job, "Document content is already registered. Applying instructions to existing evidence only.")
                    cleanup_upload(self.local / "uploads" / job["id"] / job["filename"])
                    has_document = False
                    self.update(job, has_document=False)
                else:
                    sid = result.get("id")
                    if not sid:
                        raise RuntimeError(f"Source registration failed: {result}")
                    self.update(job, source_id=sid)
            sources = {s["id"]: s for s in W.read_jsonl(proposal.root / "registry" / "sources.jsonl")}
            if sid:
                source = sources[sid]
                if source.get("classification") != "Public":
                    raise ValueError("The proposed source is not Public; it cannot be sent to Copilot.")
                for gap in source["extraction"]["gaps"]:
                    self.progress(job, f"Extraction warning: {gap}")
                if source["status"] == "blocked" or source["extraction"]["coverage"] == "none":
                    self.update(job, status="blocked", report=json.dumps(source["extraction"], indent=2))
                    return
            self.progress(job, "Copilot is reviewing existing evidence and preparing cited draft changes.")
            options = {"instructions": job["instructions"]} if job.get("instructions") else {}
            report, paths = self.run_ai(
                self.agent.ingest(sid, lambda message: self.progress(job, message),
                                  root=proposal.root, supersedes=previous, **options), job.get("usage_actor"), job=job)
            self.update(job, report=report)
            baseline = json.loads(proposal.manifest.read_text(encoding="utf-8"))["baseline"]
            if sid is None and not any(
                path.startswith("wiki/") and baseline.get(path) != W.sha256_file(proposal.root / path)
                for path in paths
            ):
                self.progress(job, "No supported page changes proposed. Read the report for evidence gaps or clarification.")
                self.update(job, status="completed", report="No wiki changes proposed.\n\n" + report)
                return
            source_ids = {sid, previous} if sid and previous else {
                source["id"] for path in paths if path.startswith("wiki/") and path.endswith(".md")
                for source in W.Page(proposal.root / path, proposal.root / "wiki").meta.get("sources", [])
            }
            partial = any(sources[s]["extraction"]["coverage"] != "complete"
                          for s in source_ids)
            if sid is None:
                for source_id in sorted(source_ids):
                    for gap in sources[source_id]["extraction"]["gaps"]:
                        self.progress(job, f"Extraction warning: {gap}")
            summary = (f"{previous} -> {sid}" if sid else "Instruction-guided update; no new source version")
            run_tool("log_run.py", "update", "--sources", *sorted(source_ids), "--paths", *paths,
                     "--actor", "copilot/ui", "--result", "partial" if partial else "ok",
                     "--summary", summary + "; proposal prepared for explicit merge; draft review pending.",
                     root=proposal.root)
            run_tool("build.py", root=proposal.root)
            self.progress(job, run_tool("lint.py", "--json", root=proposal.root))
            proposed_paths = proposal.finalize(sid)
            if has_document:
                cleanup_upload(self.local / "uploads" / job["id"] / job["filename"])
            self.progress(job, "Proposal ready. Review the differences and explicitly merge or discard.")
            self.update(job, status="awaiting_merge", proposed_paths=proposed_paths, partial=partial)
        except Exception as exc:
            LOG.exception("Source update %s failed", job["id"])
            self.update(job, status="failed", error=str(exc))

    def merge_update(self, job_id: str) -> dict:
        check_policy()
        with self.lock:
            saved = self.get_job(job_id)
            if saved["operation"] != "update" or saved["status"] != "awaiting_merge":
                raise ValueError("Only a ready source-update proposal can be merged.")
            if self.busy():
                raise ValueError("Wait for the current Copilot operation to finish.")
            UpdateProposal(job_id).check_current()
            job = self.jobs[job_id]
            self.update(job, status="merging")
            self.enqueue(self.process_merge, job)
            return copy.deepcopy(job)

    def process_merge(self, job: dict) -> None:
        try:
            check_policy()
            self.progress(job, "Merging your approved proposal with conflict checks and recovery backups.")
            UpdateProposal(job["id"]).merge()
            self.update(job, status="partial" if job.get("partial") else "completed",
                        pages=job["proposed_paths"])
            self.progress(job, "Merged. Original versions are preserved; generated pages still need human review.")
        except Exception as exc:
            LOG.exception("Update merge %s failed", job["id"])
            if isinstance(exc, MergeRecoveryError):
                with self.lock:
                    self.recovery_error = str(exc)
            self.update(job, status="failed", error=str(exc))

    def discard_update(self, job_id: str) -> dict:
        with self.lock:
            saved = self.get_job(job_id)
            if saved["operation"] != "update" or saved["status"] != "awaiting_merge":
                raise ValueError("Only a ready source-update proposal can be discarded.")
            job = self.jobs[job_id]
            self.update(job, status="discarded")
            return copy.deepcopy(job)

    def scan_health(self, *, usage_actor: str | None = None) -> dict:
        check_policy()
        with self.lock:
            if self.connection["state"] != "ready":
                raise ValueError("Connect and sign in to Copilot before a health check.")
            if self.busy():
                raise ValueError("Wait for the current Copilot operation to finish.")
            job = {"id": uuid.uuid4().hex, "operation": "health", "filename": "Wiki health check", "usage_actor": usage_actor,
                   "status": "queued", "created_at": W.now_iso(), "updated_at": W.now_iso(),
                   "events": [], "pages": [], "error": None, "report": ""}
            self.save(job)
            self.jobs[job["id"]] = job
            self.enqueue(self.process_health, job)
            return copy.deepcopy(job)

    def process_health(self, job: dict) -> None:
        try:
            check_policy()
            self.update(job, status="running")
            self.progress(job, "Running local schema, citation, source-hash and graph freshness checks (read-only).")
            checks = json.loads(run_tool("lint.py", "--json", expected_codes=(0, 1)))
            self.update(job, checks=checks)
            self.progress(job, "Copilot is reviewing Public pages and evidence for semantic issues.")
            report, sources, unread = self.run_ai(
                self.agent.health(checks, lambda message: self.progress(job, message)), job.get("usage_actor"))
            self.update(job, report=report, consulted=sources, unread=unread,
                        status="partial" if unread else "completed")
            self.progress(job, f"Read-only scan finished; {len(unread)} Public page(s) not read by Copilot. "
                          "Findings are suggestions, not engineering approval.")
        except Exception as exc:
            LOG.exception("Health check %s failed", job["id"])
            self.update(job, status="failed", error=str(exc))

    def process(self, job: dict) -> None:
        sid = None
        logged = False
        try:
            check_policy()
            self.update(job, status="running")
            self.progress(job, "Checking Copilot authentication before registering the document.")
            state = asyncio.run_coroutine_threadsafe(self.agent.connect(), self.loop).result()
            if state["state"] != "ready":
                raise RuntimeError("Copilot is not signed in; document has not been registered.")
            self.progress(job, "Registering the original and extracting evidence with existing tools.")
            incoming = W.INCOMING / job["id"] / job["filename"]
            incoming.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.local / "uploads" / job["id"] / job["filename"], incoming)
            result = json.loads(run_tool("ingest.py", str(incoming)))[0]
            sid = result.get("id") or result.get("of")
            if not sid:
                raise RuntimeError(f"Registration failed: {result}")
            self.update(job, source_id=sid)
            source = next(s for s in W.read_jsonl(W.SOURCES_JSONL) if s["id"] == sid)
            if source.get("classification") != "Public":
                raise ValueError("The registered source is not Public; it cannot be sent to Copilot.")
            for gap in source["extraction"]["gaps"]:
                self.progress(job, f"Extraction warning: {gap}")
            if result["outcome"] == "duplicate":
                self.progress(job, f"Same content already registered as {sid}; no new source was created.")
                complete = any(r.get("operation") == "ingest" and r.get("result") == "ok"
                               and sid in r.get("source_ids", []) for r in W.read_jsonl(W.RUNS_JSONL))
                if complete:
                    self.update(job, status="duplicate", report=f"Already ingested as {sid}. No pages were duplicated.")
                    return
                self.progress(job, "No successful prior ingestion recorded; resuming synthesis for this source.")
            if source["status"] == "blocked" or source["extraction"]["coverage"] == "none":
                self.update(job, status="blocked", report=json.dumps(source["extraction"], indent=2))
                return
            self.progress(job, "Copilot is reading evidence, finding related pages and writing cited drafts.")
            report, paths = self.run_ai(
                self.agent.ingest(sid, lambda message: self.progress(job, message)), job.get("usage_actor"), job=job)
            self.update(job, pages=paths, report=report)
            self.progress(job, "Rebuilding the wiki index and graph, then validating the result.")
            run_tool("build.py")
            validation = run_tool("lint.py", "--json")
            self.progress(job, validation)
            partial = source["status"] == "partial" or source["extraction"]["coverage"] != "complete"
            run_tool("log_run.py", "ingest", "--sources", sid, "--paths", *paths,
                     "--actor", "copilot/ui", "--result", "partial" if partial else "ok",
                     "--summary", f"{sid}: UI ingestion; {len(paths)} affected paths; human review pending.")
            logged = True
            self.update(job, status="partial" if partial else "completed")
        except Exception as exc:
            LOG.exception("Ingestion job %s failed", job["id"])
            self.update(job, status="failed", error=str(exc))
        finally:
            if sid and not logged and job["status"] not in ("duplicate",):
                try:
                    run_tool("log_run.py", "ingest", "--sources", sid, "--actor", "copilot/ui",
                             "--result", "failed" if job["status"] == "failed" else "partial",
                             "--summary", f"{sid}: UI ingestion {job['status']}; see local job report.")
                except (OSError, RuntimeError) as exc:
                    self.progress(job, f"ERROR: could not record operation in wiki log: {exc}")
                    self.update(job, status="failed", error=f"Operation logging failed: {exc}")
            if job["status"] in ("completed", "partial", "duplicate"):
                try:
                    for p in (self.local / "uploads" / job["id"] / job["filename"],
                              W.INCOMING / job["id"] / job["filename"]):
                        cleanup_upload(p)
                except OSError as exc:
                    self.progress(job, f"ERROR: upload cleanup failed: {exc}")
                    self.update(job, status="failed", error=f"Output was written, but upload cleanup failed: {exc}")

    def close(self) -> None:
        self.worker.shutdown(wait=True)
        if self.quota_future is not None:
            self.quota_future.cancel()
        try:
            asyncio.run_coroutine_threadsafe(self.agent.close(), self.loop).result(timeout=30)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.loop_thread.join(timeout=5)
            self.loop.close()
            if self.team_hub_process is not None and self.team_hub_process.poll() is None:
                if self.team_hub_stop is None:
                    raise RuntimeError("The Team Hub companion is missing its shutdown marker.")
                self.team_hub_stop.touch()
                self.team_hub_process.wait(timeout=600)


class Handler(BaseHTTPRequestHandler):
    def usage_access(self) -> tuple[str | None, bool]:
        return None, True

    server: "Server"

    def reply(self, status: int, data: bytes, content_type="application/json", attachment=False, cookie="") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                         "connect-src 'self'; frame-ancestors 'self'; object-src 'none'; base-uri 'none'")
        if attachment:
            self.send_header("Content-Disposition", "attachment")
        self.end_headers()
        self.wfile.write(data)

    def json(self, status: int, obj: dict, cookie="") -> None:
        self.reply(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), cookie=cookie)

    def trusted(self, mutate=False) -> bool:
        host = self.headers.get("Host", "")
        port = self.server.server_port
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            self.json(403, {"error": "Only localhost requests are permitted."})
            return False
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{host}":
            self.json(403, {"error": "Cross-origin requests are not permitted."})
            return False
        if mutate and not secrets.compare_digest(self.headers.get("X-Wiki-Token", ""), self.server.app.token):
            self.json(403, {"error": "Invalid request token. Refresh the page."})
            return False
        return True

    def do_GET(self) -> None:
        with self.server.workspace_lock:
            if urlsplit(self.path).path.startswith("/team-hub/"):
                self.team_proxy("GET")
            else:
                self.handle_get()

    def handle_get(self) -> None:
        if not self.trusted():
            return
        path = unquote(urlsplit(self.path).path)
        try:
            if path == "/api/status":
                self.json(200, self.server.app.snapshot() | {
                    "app_home": str(self.server.bases.home),
                    "knowledge_base": self.server.bases.current(),
                    "knowledge_bases": self.server.bases.catalog(),
                    "bundle_limit": MAX_BUNDLE,
                })
            elif path == "/api/usage":
                period = parse_qs(urlsplit(self.path).query).get("period", ["month"])[0]
                if period not in ("month", "7d", "30d", "all"):
                    self.json(400, {"error": "Choose this month, 7 days, 30 days, or all time."})
                    return
                actor, quota_allowed = self.usage_access()
                try:
                    self.json(200, self.server.app.usage_details(actor, quota_allowed=quota_allowed, period=period))
                except (OSError, sqlite3.Error):
                    LOG.exception("Could not read the usage ledger")
                    self.json(503, {"error": "Usage history is unavailable. Check the host log and try again."})
            elif path.startswith("/api/chats/"):
                self.json(200, {"chat": self.server.app.get_chat(path.removeprefix("/api/chats/"))})
            elif path == "/api/sources":
                self.json(200, {"sources": self.server.app.sources()})
            elif re.fullmatch(r"/api/knowledge-bases/download/[a-f0-9]{32}", path):
                download = self.server.app.export_download
                if (download is None or not secrets.compare_digest(download[0], path.rsplit("/", 1)[1])
                        or time.monotonic() > download[2]):
                    raise KeyError("Download expired or unavailable. Prepare a new export.")
                self.reply(200, download[1], "application/zip", attachment=True)
            elif re.fullmatch(r"/api/jobs/[a-f0-9]{32}/proposal", path):
                job_id = path.split("/")[3]
                job = self.server.app.get_job(job_id)
                if job["operation"] != "update" or not job.get("proposed_paths"):
                    raise KeyError("Proposal not found.")
                self.json(200, UpdateProposal(job_id).preview())
            elif path == "/api/pages":
                self.json(200, {"pages": [
                    {"path": f"wiki/{p.rel}", "title": p.title, "type": p.type,
                     "description": p.meta.get("description", ""),
                     "status": p.meta.get("status"), "review": (p.xw.get("review") or {}).get("state")}
                    for p in W.iter_pages() if not p.error]})
            elif path == "/api/page":
                requested = parse_qs(urlsplit(self.path).query).get("path", [""])[0]
                page = next((p for p in W.iter_pages() if f"wiki/{p.rel}" == requested and not p.error), None)
                if page is None:
                    raise KeyError("Wiki page not found in this knowledge base.")
                self.json(200, {"page": node_details(page)})
            elif path == "/api/page/review":
                requested = parse_qs(urlsplit(self.path).query).get("path", [""])[0]
                self.json(200, {"page": page_review.review_document(requested)})
            elif path in VIEW_PATHS or path.removeprefix("/") in PERSONAL_ASSETS:
                content, content_type = read_asset("index.html" if path in VIEW_PATHS else path[1:])
                self.reply(200, content, content_type)
            elif path == "/background":
                self.reply(200, graph_html([], {"nodes": [], "edges": []}).encode("utf-8"),
                           "text/html; charset=utf-8")
            elif path == "/graph":
                p = W.BUILD / "graph" / "graph.html"
                self.reply(200, p.read_bytes(), "text/html; charset=utf-8")
            elif path.startswith(("/wiki/", "/evidence/", "/raw/archive/")):
                p = (W.ROOT / path.lstrip("/")).resolve()
                allowed = (W.WIKI.resolve(), W.EVIDENCE.resolve(), W.ARCHIVE.resolve())
                if not any(p.is_relative_to(root) for root in allowed) or not p.is_file():
                    self.json(404, {"error": "File not found."})
                elif p.suffix in (".md", ".txt", ".json"):
                    self.reply(200, p.read_bytes(), "text/plain; charset=utf-8")
                else:
                    self.reply(200, p.read_bytes(), "application/octet-stream", attachment=True)
            else:
                self.json(404, {"error": "Not found."})
        except KeyError as exc:
            self.json(404, {"error": str(exc)})
        except FileNotFoundError:
            self.json(404, {"error": "File not found. The graph is available after a wiki build."})
        except (OSError, ValueError) as exc:
            LOG.exception("Read request failed")
            self.json(500, {"error": str(exc)})

    def do_POST(self) -> None:
        with self.server.workspace_lock:
            path = urlsplit(self.path).path
            if path == "/api/team-hub/enter":
                self.enter_team_hub()
            elif path.startswith("/team-hub/"):
                self.team_proxy("POST")
            else:
                self.handle_post()

    def cookies(self) -> SimpleCookie:
        result = SimpleCookie()
        try:
            result.load(self.headers.get("Cookie", ""))
        except CookieError as exc:
            raise AccessDenied("Invalid session cookie. Refresh the app.") from exc
        return result

    def enter_team_hub(self) -> None:
        if not self.trusted(mutate=True):
            return
        try:
            identity = self.server.app.verified_identity()
            start_team_hub(self.server.app, self.server.bases.home)
            store = TeamStore(self.server.bases.home / ".local" / "team-hub")
            cookies = self.cookies()
            legacy = cookies["wiki_team_session"].value if "wiki_team_session" in cookies else ""
            user = store.copilot_user(identity, legacy)
            session, _ = store.session(user["id"])
            cookie = (f"{LOCAL_TEAM_COOKIE}={session}; Path=/team-hub/; HttpOnly; "
                      f"SameSite=Strict; Max-Age={SESSION_SECONDS}")
            self.json(200, {"url": "/team-hub/", "account": identity, "user": user}, cookie=cookie)
        except AccessDenied as exc:
            self.json(403, {"error": str(exc)})
        except (ValueError, TimeoutError) as exc:
            self.json(400, {"error": str(exc)})
        except (OSError, RuntimeError, sqlite3.Error) as exc:
            LOG.exception("Could not enter the unified team workspace")
            self.json(503, {"error": str(exc)})

    def team_proxy(self, method: str) -> None:
        if not self.trusted():
            return
        try:
            identity = self.server.app.verified_identity()
            cookies = self.cookies()
            if LOCAL_TEAM_COOKIE not in cookies:
                raise AccessDenied("Choose Team workspace again to sign in with your Copilot account.")
            session = cookies[LOCAL_TEAM_COOKIE].value
            store = TeamStore(self.server.bases.home / ".local" / "team-hub")
            user = store.authenticate(session)
            if not store.matches_identity(user["id"], identity):
                raise AccessDenied("The Copilot account changed. Choose Team workspace again.")
            parsed = urlsplit(self.path)
            target = "/" + parsed.path.removeprefix("/team-hub/")
            if target.startswith("/api/auth/"):
                raise AccessDenied("This workspace uses your local Copilot sign-in. Manage it from the main app.")
            headers = {key: self.headers[key] for key in (
                "Content-Type", "X-Team-CSRF", "X-Source-Approved", "X-Upload-Name",
                "X-Previous-Source", "X-Merge-Approved") if key in self.headers}
            headers["Cookie"] = f"wiki_team_session={session}"
            if self.headers.get("Origin"):
                headers["Origin"] = "http://127.0.0.1:8766"
            body = self.read_body(MAX_UPDATE_REQUEST) if method == "POST" else None
            connection = HTTPConnection("127.0.0.1", 8766, timeout=180)
            try:
                connection.request(method, target + ("?" + parsed.query if parsed.query else ""), body, headers)
                response = connection.getresponse()
                self.reply(response.status, response.read(), response.getheader("Content-Type", "application/json"))
            finally:
                connection.close()
        except AccessDenied as exc:
            self.json(403, {"error": str(exc)})
        except (ValueError, TimeoutError) as exc:
            self.json(400, {"error": str(exc)})
        except (OSError, RuntimeError, sqlite3.Error, HTTPException) as exc:
            LOG.exception("Unified team request failed")
            self.json(503, {"error": str(exc)})

    def read_body(self, limit: int) -> bytes:
        if self.headers.get("Transfer-Encoding"):
            raise ValueError("Chunked requests are not supported.")
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= limit:
            raise ValueError(f"Request must be non-empty and at most {limit // (1024 * 1024)} MiB.")
        self.connection.settimeout(30)
        content = self.rfile.read(size)
        if len(content) != size:
            raise ValueError("Incomplete request. Please retry.")
        return content

    def handle_post(self) -> None:
        self.close_connection = True
        if not self.trusted(mutate=True):
            return
        try:
            path = urlsplit(self.path).path
            if path == "/api/usage/refresh":
                _, quota_allowed = self.usage_access()
                if not quota_allowed:
                    self.json(403, {"error": "Only the team owner can read the host account allowance."})
                    return
                self.server.app.refresh_quota(force=True)
                self.json(202, {"message": "Allowance refresh requested. It waits until Copilot is idle; requests are rate limited."})
                return
            if path == "/api/page/review":
                if self.headers.get_content_type() != "application/json":
                    raise ValueError("Send a JSON page review.")
                data = json.loads(self.read_body(2 * 1024 * 1024))
                if not isinstance(data, dict):
                    raise ValueError("Send a JSON object with the page review.")
                self.json(200, {"page": self.server.app.publish_page(data)})
                return
            if path == "/api/team-hub/start":
                self.json(200, {"url": start_team_hub(self.server.app, self.server.bases.home)})
                return
            if re.fullmatch(r"/api/chats/[^/]+/rename", path):
                if self.headers.get_content_type() != "application/json":
                    raise ValueError("Send a JSON object with a chat title.")
                data = json.loads(self.read_body(4096))
                if not isinstance(data, dict):
                    raise ValueError("Send a JSON object with a chat title.")
                self.json(200, {"chat": self.server.app.rename_chat(path.split("/")[3], data.get("title"))})
                return
            if path in ("/api/knowledge-bases/import", "/api/knowledge-bases/export", "/api/knowledge-bases/switch"):
                if self.server.app.busy() or self.server.app.connection["state"] in ("connecting", "signing_in"):
                    raise ValueError("Wait for the current operation or sign-in before knowledge transfer or switching.")
                if path.endswith("/switch"):
                    data = json.loads(self.read_body(4096))
                    if not isinstance(data, dict) or not isinstance(data.get("id"), str):
                        raise ValueError("Select a saved knowledge base.")
                    self.server.app.switch_knowledge_base(self.server.bases, data["id"])
                    self.json(200, {"knowledge_base": self.server.bases.current()})
                    return
                if self.headers.get("X-Transfer-Approved") != "local-wiki-bundle":
                    raise ValueError("Confirm that you may transfer this knowledge and its original sources.")
                if path.endswith("/export"):
                    current = self.server.bases.current()
                    data = self.server.bases.export(W.ROOT, current["name"])
                    identifier = uuid.uuid4().hex
                    self.server.app.export_download = (identifier, data, time.monotonic() + 600)
                    self.json(200, {"download_url": f"/api/knowledge-bases/download/{identifier}",
                                    "filename": "knowledge-base.kg.zip"})
                else:
                    result = self.server.bases.import_bundle(
                        self.read_body(MAX_BUNDLE), unquote(self.headers.get("X-Knowledge-Name", "")))
                    self.json(201, {"knowledge_base": result})
                return
            if path in ("/api/connect", "/api/login"):
                self.server.app.connect(login=path == "/api/login")
                self.json(202, {"message": "Connecting to Copilot."})
                return
            if path == "/api/cancel-login":
                self.server.app.cancel_login()
                self.json(202, {"message": "Cancelling sign-in."})
                return
            if path == "/api/health" or re.fullmatch(r"/api/jobs/[a-f0-9]{32}/(merge|discard)", path):
                if self.headers.get("X-Source-Approved") != "public-non-sensitive":
                    raise ValueError("Confirm Public/non-sensitive scope before this operation.")
                if path == "/api/health":
                    job = self.server.app.scan_health(usage_actor=self.usage_access()[0])
                elif path.endswith("/merge"):
                    if self.headers.get("X-Merge-Approved") != "merge-drafts":
                        raise ValueError("Review the proposal and explicitly confirm merging as drafts.")
                    job = self.server.app.merge_update(path.split("/")[3])
                else:
                    job = self.server.app.discard_update(path.split("/")[3])
                self.json(202, {"job": job})
                return
            if path == "/api/chat":
                if self.headers.get("X-Source-Approved") != "public-non-sensitive":
                    raise ValueError("Confirm that your question is Public/non-sensitive and approved for Copilot.")
                if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                    raise ValueError("Send a JSON question with a Content-Length.")
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 64 * 1024:
                    raise ValueError("The question request is empty or too large.")
                self.connection.settimeout(30)
                content = self.rfile.read(size)
                if len(content) != size:
                    raise ValueError("Incomplete question. Please retry.")
                data = json.loads(content)
                if not isinstance(data, dict):
                    raise ValueError("Send a JSON object with your question.")
                self.json(202, {"chat": self.server.app.ask(
                    data.get("message"), data.get("chat_id"), data.get("persona", "copilot"),
                    pet_name=data.get("pet_name", DEFAULT_PET_NAME), usage_actor=self.usage_access()[0])})
                return
            if path not in ("/api/ingest", "/api/update"):
                self.json(404, {"error": "Not found."})
                return
            if self.headers.get("X-Source-Approved") != "public-non-sensitive":
                raise ValueError("Confirm that the document is Public/non-sensitive and approved for Copilot.")
            if path == "/api/update" and self.headers.get_content_type() in ("application/json", "multipart/form-data"):
                name, content, previous, instructions = update_request(
                    self.headers.get("Content-Type", ""), self.read_body(MAX_UPDATE_REQUEST))
                if name and not previous:
                    raise ValueError("Select the current source being replaced by the document.")
                self.json(202, {"job": self.server.app.submit(name, content, supersedes=previous,
                    instructions=instructions, usage_actor=self.usage_access()[0])})
                return
            name = safe_filename(unquote(self.headers.get("X-Upload-Name", "")))
            if self.headers.get("Transfer-Encoding"):
                raise ValueError("Chunked uploads are not supported.")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_UPLOAD:
                self.json(413, {"error": "Document must be non-empty and at most 25 MiB."})
                return
            self.connection.settimeout(30)
            content = self.rfile.read(size)
            if len(content) != size:
                raise ValueError("Incomplete upload. Please retry.")
            if path == "/api/update":
                previous = self.headers.get("X-Previous-Source", "")
                if not re.fullmatch(r"src-\d{4,}", previous):
                    raise ValueError("Select the previous source version.")
                self.json(202, {"job": self.server.app.submit(name, content, supersedes=previous,
                                                            usage_actor=self.usage_access()[0])})
            else:
                self.json(202, {"job": self.server.app.submit(name, content, usage_actor=self.usage_access()[0])})
        except KeyError:
            self.json(404, {"error": "Chat not found."})
        except (ValueError, TimeoutError) as exc:
            self.json(400, {"error": str(exc)})
        except (OSError, RuntimeError) as exc:
            LOG.exception("Upload request failed")
            self.json(500, {"error": str(exc)})

    def do_DELETE(self) -> None:
        with self.server.workspace_lock:
            if urlsplit(self.path).path.startswith("/team-hub/"):
                self.team_proxy("DELETE")
            else:
                self.handle_delete()

    def handle_delete(self) -> None:
        if not self.trusted(mutate=True):
            return
        path = urlsplit(self.path).path
        if not path.startswith("/api/chats/"):
            self.json(404, {"error": "Not found."})
            return
        try:
            self.server.app.delete_chat(path.removeprefix("/api/chats/"))
            self.json(200, {"deleted": True})
        except KeyError:
            self.json(404, {"error": "Chat not found."})
        except ValueError as exc:
            self.json(400, {"error": str(exc)})
        except OSError as exc:
            LOG.exception("Could not delete chat history")
            self.json(500, {"error": str(exc)})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, app: App, bases: KnowledgeBases | None = None):
        self.app = app
        self.bases = bases or KnowledgeBases(W.ROOT)
        self.workspace_lock = threading.RLock()
        super().__init__(("127.0.0.1", port), Handler)


def bind_server(port: int, app: App, bases: KnowledgeBases, auto_port: bool = False) -> Server:
    try:
        return Server(port, app, bases)
    except OSError as exc:
        if (not auto_port or port == 0
                or (exc.errno not in (errno.EADDRINUSE, errno.EACCES)
                    and getattr(exc, "winerror", None) not in (10013, 10048))):
            raise
        LOG.info("Port %s is unavailable; choosing an available localhost port.", port)
        return Server(0, app, bases)


def existing_app_ports(preferred: int) -> list[int]:
    path = W.ROOT / ".local" / "ui-instance.json"
    if not path.is_file():
        return [preferred]
    try:
        port = json.loads(path.read_text(encoding="utf-8"))["port"]
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid recorded port.")
    except (OSError, ValueError, KeyError, TypeError):
        LOG.warning("Ignoring an unreadable or stale local UI address.", exc_info=True)
        return [preferred]
    return list(dict.fromkeys([port, preferred]))


def start_team_hub(app: App, home: Path) -> str:
    import subprocess
    import sys

    url = "http://127.0.0.1:8766"
    connection = HTTPConnection("127.0.0.1", 8766, timeout=2)
    try:
        connection.request("GET", "/api/hub/info")
        response = connection.getresponse()
        info = json.loads(response.read())
        if (response.status != 200 or info.get("service") != "audi-wiki-team-hub"
                or Path(info.get("installation", "")).resolve() != Path(__file__).resolve().parent.parent):
            raise ValueError("Port 8766 is occupied by a different service. Start Team Hub manually on another port.")
        if info.get("data_id") != digest(str((home / ".local" / "team-hub").resolve())):
            raise ValueError("Restart Team Hub with this installation's default data folder before using the workspace switcher.")
        return url
    except (ConnectionRefusedError, TimeoutError):
        pass
    finally:
        connection.close()
    if app.team_hub_process is not None and app.team_hub_process.poll() is None:
        raise ValueError("Team Hub is still starting. Try again shortly.")
    folder = home / ".local" / "team-hub"
    folder.mkdir(parents=True, exist_ok=True)
    app.team_hub_stop = folder / f"stop-{uuid.uuid4().hex}.marker"
    with (folder / "host.log").open("ab") as log:
        app.team_hub_process = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("teamhub.py")), "--data", str(folder),
             "--stop-file", str(app.team_hub_stop)],
            cwd=home, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        )
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if app.team_hub_process.poll() is not None:
            raise RuntimeError("Team Hub could not start. Check .local/team-hub/host.log.")
        probe = HTTPConnection("127.0.0.1", 8766, timeout=1)
        try:
            probe.request("GET", "/api/hub/info")
            response = probe.getresponse()
            if response.status == 200 and json.loads(response.read()).get("service") == "audi-wiki-team-hub":
                return url
        except (ConnectionRefusedError, TimeoutError):
            pass
        finally:
            probe.close()
        time.sleep(.1)
    raise RuntimeError("Team Hub did not become ready. Check .local/team-hub/host.log.")


def open_existing_app(port: int) -> bool:
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/api/status")
        response = connection.getresponse()
        if response.status != 200:
            return False
        status = json.loads(response.read())
        if (not isinstance(status, dict) or not isinstance(status.get("workspace"), str)
                or Path(status.get("app_home", status["workspace"])).resolve() != W.ROOT.resolve()):
            return False
    except (OSError, HTTPException, ValueError):
        return False  # No matching, responsive wiki instance; try normal startup.
    finally:
        connection.close()
    import webbrowser
    url = f"http://127.0.0.1:{port}"
    print(f"Constellation: {url}", flush=True)
    webbrowser.open(url)
    return True


@contextmanager
def instance_guard(root: Path | None = None):
    local = (root or W.ROOT) / ".local"
    local.mkdir(parents=True, exist_ok=True)
    with (local / "writer.lock").open("a+b") as guard:
        try:
            if os.name == "nt":
                import msvcrt
                if guard.tell() == 0:
                    guard.write(b"0")
                    guard.flush()
                guard.seek(0)
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another UI instance is already using this wiki.") from exc
        yield


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--auto-port", action="store_true", help="Use an available localhost port if the requested port is unavailable.")
    parser.add_argument("--open", action="store_true", help="Open the local UI in your default browser.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535.")
    if args.open and any(open_existing_app(port) for port in existing_app_ports(args.port)):
        return
    with instance_guard():
        from launch import initialize_workspace, local_environment

        initialize_workspace(W.ROOT, Path(sys.executable), local_environment(W.ROOT))
        bases = KnowledgeBases(W.ROOT)
        selected = bases.saved()
        root = bases.root(selected)
        if selected != "home":
            bases.runtime_files(root)
            run_tool("build.py", root=root)
        W.set_root(root)
        app = App(usage_home=bases.home)
        try:
            with bind_server(args.port, app, bases, args.auto_port) as server:
                address_file = bases.home / ".local" / "ui-instance.json"
                write_atomic(address_file, json.dumps({"port": server.server_port, "pid": os.getpid()}))
                print(f"Constellation: http://127.0.0.1:{server.server_port}", flush=True)
                try:
                    if args.open:
                        import webbrowser
                        webbrowser.open(f"http://127.0.0.1:{server.server_port}")
                    server.serve_forever()
                finally:
                    address_file.unlink(missing_ok=True)
        except KeyboardInterrupt:
            print("\nStopping; waiting for any active ingestion to finish.", flush=True)
        finally:
            app.close()


if __name__ == "__main__":
    main()
