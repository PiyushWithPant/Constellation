"""Optional Team Hub. Separate service and data; the personal wiki stays localhost-only."""
from __future__ import annotations

import argparse
import http.client
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import wikilib as W
from services.copilot_ingestion import run_tool, write_atomic
from services.knowledge_bases import KnowledgeBases
from services.team_store import AccessDenied, SESSION_SECONDS, TeamStore, digest
from web_assets import TEAM_ASSETS, read_asset
from webapp import App, Handler, MAX_UPDATE_REQUEST, Server, instance_guard

LOG = logging.getLogger("wiki.teams")
TOOLS = Path(__file__).resolve().parent
HOME = TOOLS.parent
COOKIE = "wiki_team_session"


class WorkerHandler(Handler):
    def usage_access(self) -> tuple[str, bool]:
        actor = self.headers.get("X-Usage-Actor", "")
        if not re.fullmatch(r"member:[a-f0-9]{32}", actor):
            raise ValueError("A verified Team member is required for usage accounting.")
        return actor, self.headers.get("X-Usage-Quota") == "owner"

    def trusted(self, mutate=False) -> bool:
        supplied = self.headers.get("X-Team-Worker", "")
        if not secrets.compare_digest(supplied, getattr(self.server, "worker_secret", "")):
            self.json(403, {"error": "Private team worker."})
            return False
        return True

    def do_POST(self) -> None:
        if self.path == "/api/worker/shutdown":
            if self.trusted(mutate=True):
                self.json(202, {"message": "Stopping private worker after active operations finish."})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        super().do_POST()


class WikiWorker:
    def __init__(self, root: Path):
        self.root = root
        self.secret = secrets.token_urlsafe(32)
        self.port = 0
        self.process: subprocess.Popen | None = None

    def start(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if self.process is not None:
            exit_code = self.process.poll()
            if exit_code is None:
                return
            LOG.warning("Team wiki worker stopped (exit code %s); restarting and recovering interrupted jobs.", exit_code)
            self.process = None
            self.port = 0
        KnowledgeBases(HOME).runtime_files(self.root)
        for name in ("relations.yaml", "terminology.yaml"):
            target = self.root / "config" / name
            if not target.exists():
                shutil.copyfile(HOME / "config" / name, target)
        (self.root / "wiki").mkdir(exist_ok=True)
        (self.root / "registry").mkdir(exist_ok=True)
        (self.root / ".local").mkdir(exist_ok=True)
        ready = self.root / ".local" / "worker-port.json"
        ready.unlink(missing_ok=True)
        log = (self.root / ".local" / "worker.log").open("ab")
        try:
            self.process = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--worker", str(self.root)],
                cwd=HOME, env=dict(os.environ, WIKI_ROOT=str(self.root), TEAM_WORKER_SECRET=self.secret,
                                  PYTHONIOENCODING="utf-8"),
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            )
        finally:
            log.close()
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("The team wiki worker could not start. Check its local worker.log.")
            if ready.exists():
                self.port = json.loads(ready.read_text(encoding="utf-8"))["port"]
                status, _, _ = self.request("GET", "/api/status")
                if status == 200:
                    return
                raise RuntimeError("The team wiki worker did not pass its readiness check.")
            time.sleep(.1)
        self.close()
        raise RuntimeError("The team wiki worker did not become ready within 180 seconds.")

    def request(self, method: str, path: str, body: bytes | None = None,
                headers: dict | None = None) -> tuple[int, bytes, str]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=180)
        try:
            connection.request(method, path, body=body, headers={
                **(headers or {}), "X-Team-Worker": self.secret,
            })
            response = connection.getresponse()
            return response.status, response.read(), response.getheader("Content-Type", "application/json")
        finally:
            connection.close()

    def close(self) -> None:
        if self.process and self.process.poll() is None:
            try:
                if self.port:
                    self.request("POST", "/api/worker/shutdown", b"{}")
                else:
                    self.process.terminate()
                self.process.wait(timeout=240)
            except (OSError, http.client.HTTPException) as exc:
                LOG.warning("Could not stop team worker gracefully: %s", exc)
                self.process.terminate()
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                LOG.error("Team worker did not stop within 240 seconds; forcing shutdown. Check interrupted jobs on restart.")
                self.process.kill()
                self.process.wait(timeout=5)


class HubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], store: TeamStore, public_url: str = ""):
        self.store = store
        self.public_url = public_url.rstrip("/")
        self.secure = self.public_url.startswith("https://")
        self.workers: dict[str, WikiWorker] = {}
        self.worker_lock = threading.Lock()
        self.limits: dict[tuple[str, str], tuple[float, int]] = {}
        self.limit_lock = threading.Lock()
        super().__init__(address, HubHandler)

    def worker(self, team_id: str) -> WikiWorker:
        with self.worker_lock:
            if team_id not in self.workers:
                if len(self.workers) >= 8:
                    raise ValueError("This host has reached its eight active team limit. Restart when all teams are idle.")
                self.workers[team_id] = WikiWorker(self.store.folder / "workspaces" / team_id)
            worker = self.workers[team_id]
            worker.start()
            return worker

    def rate_limit(self, address: str, kind: str) -> None:
        with self.limit_lock:
            now = time.monotonic()
            self.limits = {key: value for key, value in self.limits.items() if now - value[0] < 300}
            key = (address, kind)
            start, count = self.limits.get(key, (now, 0))
            if count >= 12 or len(self.limits) >= 10000:
                raise AccessDenied("Too many attempts. Wait five minutes before retrying.")
            self.limits[key] = (start, count + 1)

    def server_close(self) -> None:
        super().server_close()
        for worker in self.workers.values():
            worker.close()


class HubHandler(BaseHTTPRequestHandler):
    server: HubServer

    def reply(self, status: int, data: bytes, kind="application/json", cookie: str = "") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
                         "frame-ancestors 'self'; object-src 'none'; base-uri 'none'; form-action 'self'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        if self.server.secure:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        self.end_headers()
        self.wfile.write(data)

    def json(self, status: int, data: dict, cookie: str = "") -> None:
        self.reply(status, json.dumps(data, ensure_ascii=False).encode(), cookie=cookie)

    def session_token(self) -> str:
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError as exc:
            raise AccessDenied("Invalid session cookie. Sign in again.") from exc
        return cookies[COOKIE].value if COOKIE in cookies else ""

    def cookie(self, value: str, age=SESSION_SECONDS) -> str:
        return (f"{COOKIE}={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}"
                + ("; Secure" if self.server.secure else ""))

    def trusted(self) -> None:
        host = self.headers.get("Host", "")
        if self.server.public_url:
            allowed = {urlsplit(self.server.public_url).netloc}
            origin = self.server.public_url
        else:
            allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            origin = f"http://{host}"
        if host not in allowed or self.headers.get("Origin", origin) != origin:
            raise AccessDenied("Cross-origin or unrecognized host request.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise AccessDenied("Cross-site requests are not permitted.")

    def user(self, *, mutate=False) -> dict:
        user = self.server.store.authenticate(self.session_token())
        if mutate and not secrets.compare_digest(self.headers.get("X-Team-CSRF", ""), user["csrf"]):
            raise AccessDenied("Invalid request token. Refresh Team Hub.")
        return user

    def body(self, maximum: int = 16384) -> bytes:
        if self.headers.get("Transfer-Encoding"):
            raise ValueError("Chunked requests are not supported.")
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= maximum:
            raise ValueError(f"Request must be non-empty and at most {maximum} bytes.")
        self.connection.settimeout(30)
        body = self.rfile.read(size)
        if len(body) != size:
            raise ValueError("Incomplete request.")
        return body

    def data(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Send a JSON object.")
        data = json.loads(self.body())
        if not isinstance(data, dict):
            raise ValueError("Send a JSON object.")
        return data

    def do_GET(self) -> None:
        self.dispatch("GET")

    def do_POST(self) -> None:
        self.dispatch("POST")

    def do_DELETE(self) -> None:
        self.dispatch("DELETE")

    def dispatch(self, method: str) -> None:
        self.close_connection = True
        try:
            self.trusted()
            path = urlsplit(self.path).path
            store = self.server.store
            if method == "GET" and (path in ("/", "/teams") or path.removeprefix("/") in TEAM_ASSETS):
                name = "teamhub.html" if path in ("/", "/teams") else path[1:]
                content, kind = read_asset(name)
                self.reply(200, content, kind)
                return
            if method == "GET" and path == "/api/hub/info":
                self.json(200, {"service": "audi-wiki-team-hub", "version": 1,
                                "installation": str(HOME),
                                "data_id": digest(str(store.folder)),
                                "remote_ready": self.server.secure, "public_url": self.server.public_url})
                return
            if method == "POST" and path in ("/api/auth/register", "/api/auth/login"):
                self.server.rate_limit(self.client_address[0], "auth")
                if (path.endswith("register") and not store.initialized()
                        and self.client_address[0] not in ("127.0.0.1", "::1")):
                    raise AccessDenied("The host owner must initialize this installation locally before remote registration.")
                data = self.data()
                user = store.register(data) if path.endswith("register") else store.login(data)
                session, csrf = store.session(user["id"])
                self.json(200, {"user": user, "csrf": csrf}, self.cookie(session))
                return
            user = self.user(mutate=method != "GET")
            uid = user["id"]
            if path == "/api/me" and method == "GET":
                self.json(200, {"user": {**{key: user[key] for key in ("id", "name", "username")},
                                        "is_host_owner": store.is_host_owner(uid)},
                                "csrf": user["csrf"], "teams": store.teams(uid)})
                return
            if path == "/api/auth/logout" and method == "POST":
                store.logout(self.session_token())
                self.json(200, {"ok": True}, self.cookie("", 0))
                return
            if path == "/api/teams" and method == "POST":
                self.server.rate_limit(self.client_address[0], "create")
                self.json(201, {"team": store.create(uid, self.data())})
                return
            if path == "/api/teams/join" and method == "POST":
                self.server.rate_limit(self.client_address[0], "join")
                self.json(200, {"team": store.join(uid, self.data().get("code"))})
                return
            match = re.fullmatch(r"/api/teams/([a-f0-9]{32})(?:/(.*))?", path)
            if not match:
                self.json(404, {"error": "Not found."})
                return
            team_id, action = match[1], match[2] or ""
            team = store.team(team_id, uid)
            if not action and method == "GET":
                self.json(200, store.detail(team_id, uid))
            elif action == "invites" and method == "POST":
                self.json(201, store.invite(team_id, uid))
            elif action == "members" and method == "POST":
                store.member(team_id, uid, self.data())
                self.json(200, {"ok": True})
            elif action == "ai" and method == "POST":
                store.enable_ai(team_id, uid, self.data().get("approved"))
                self.json(200, {"ok": True})
            elif action == "tasks" and method == "POST":
                self.json(200, {"task": store.task(team_id, uid, self.data())})
            elif action.startswith("wiki/"):
                worker_path = "/" + action.removeprefix("wiki/")
                query = urlsplit(self.path).query
                self.proxy(method, team, uid, worker_path, query)
            else:
                self.json(404, {"error": "Not found."})
        except AccessDenied as exc:
            self.json(403, {"error": str(exc)})
        except (ValueError, TimeoutError) as exc:
            self.json(400, {"error": str(exc)})
        except (OSError, RuntimeError, sqlite3.Error, http.client.HTTPException) as exc:
            LOG.exception("Team Hub request failed")
            self.json(503, {"error": f"Team Hub operation failed: {exc}"})

    def proxy(self, method: str, team: dict, uid: str, path: str, query: str) -> None:
        store, team_id = self.server.store, team["id"]
        if path == "/build/graph/graph.html":
            path = "/graph"
        allowed_get = path in ("/api/status", "/api/usage", "/api/pages", "/api/page", "/api/page/review", "/api/sources", "/graph")
        allowed_get |= bool(re.fullmatch(r"/api/jobs/[a-f0-9]{32}/proposal", path))
        allowed_get |= path.startswith(("/wiki/", "/evidence/", "/raw/archive/"))
        chat_match = re.fullmatch(r"/api/chats/([a-f0-9]{32})(/rename)?", path)
        if chat_match:
            if not store.owns_chat(team_id, uid, chat_match[1]):
                raise AccessDenied("Conversation is private to its member.")
            if (method, bool(chat_match[2])) not in (("GET", False), ("DELETE", False), ("POST", True)):
                raise ValueError("Unsupported conversation operation.")
        elif method == "GET":
            if not allowed_get:
                raise AccessDenied("This route is unavailable in shared workspaces.")
        elif method == "POST":
            permission = {"/api/ingest": "ingest", "/api/update": "update", "/api/health": "health",
                          "/api/chat": "ask", "/api/connect": "owner", "/api/login": "owner",
                          "/api/cancel-login": "owner", "/api/page/review": "review",
                          "/api/usage/refresh": "owner"}.get(path)
            if re.fullmatch(r"/api/jobs/[a-f0-9]{32}/(merge|discard)", path):
                permission = "update"
            if not permission:
                raise AccessDenied("This operation is unavailable in shared workspaces.")
            store.team(team_id, uid, permission)
            if path not in ("/api/page/review", "/api/usage/refresh") and not team["ai_enabled"]:
                raise AccessDenied("The owner must first enable the approved host-managed Copilot service.")
        else:
            raise AccessDenied("Unsupported shared workspace operation.")
        body = self.body(MAX_UPDATE_REQUEST) if method == "POST" else None
        if method == "POST" and path == "/api/page/review":
            data = json.loads(body or b"{}")
            if not isinstance(data, dict):
                raise ValueError("Send a JSON page review.")
            data["reviewer"] = self.user()["name"]
            body = json.dumps(data).encode("utf-8")
        if method == "POST" and path == "/api/chat":
            data = json.loads(body or b"{}")
            if not isinstance(data, dict):
                raise ValueError("Send a JSON object.")
            if data.get("chat_id") is not None and not isinstance(data["chat_id"], str):
                raise ValueError("Invalid conversation identifier.")
            if data.get("chat_id") and not store.owns_chat(team_id, uid, data["chat_id"]):
                raise AccessDenied("Conversation is private to its member.")
        headers = {key: self.headers[key] for key in (
            "Content-Type", "X-Source-Approved", "X-Upload-Name", "X-Previous-Source", "X-Merge-Approved"
        ) if key in self.headers}
        headers["X-Usage-Actor"] = "member:" + uid
        headers["X-Usage-Quota"] = "owner" if team["is_owner"] else "member"
        worker = self.server.worker(team_id)
        status, content, kind = worker.request(method, path + ("?" + query if query else ""), body, headers)
        if status == 200 and path == "/api/status":
            state = json.loads(content)
            state.pop("token", None)
            state.pop("workspace", None)
            state.pop("app_home", None)
            state.pop("knowledge_bases", None)
            state.pop("knowledge_base", None)
            state["team"] = {key: team[key] for key in ("id", "name", "ai_enabled", "capabilities", "is_owner")}
            state["chats"] = [c for c in state["chats"] if store.owns_chat(team_id, uid, c["id"])]
            if not team["is_owner"]:
                connection = state["connection"]
                state["connection"] = {"state": connection["state"],
                                       "message": "Copilot connection is managed by the team owner."}
            content = json.dumps(state).encode()
        if 200 <= status < 300 and method == "POST" and not chat_match:
            if path == "/api/chat":
                chat_id = json.loads(content)["chat"]["id"]
                if not store.owns_chat(team_id, uid, chat_id):
                    store.remember_chat(team_id, uid, chat_id)
            else:
                store.audit(team_id, uid, "requested " + path.removeprefix("/api/").replace("/", " "))
        self.reply(status, content, kind)


def worker_main(root: Path) -> None:
    W.set_root(root)
    if not os.environ.get("TEAM_WORKER_SECRET"):
        raise ValueError("A private worker secret is required.")
    with instance_guard():
        run_tool("build.py", root=root)
        app = App()
        try:
            with Server(0, app) as server:
                server.RequestHandlerClass = WorkerHandler
                server.worker_secret = os.environ["TEAM_WORKER_SECRET"]
                write_atomic(root / ".local" / "worker-port.json", json.dumps({"port": server.server_port}))
                server.serve_forever()
        finally:
            app.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--data", type=Path, default=HOME / ".local" / "team-hub")
    parser.add_argument("--public-url", default="")
    parser.add_argument("--cert", type=Path)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--stop-file", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.worker:
        worker_main(args.worker.resolve())
        return
    remote = args.host not in ("127.0.0.1", "localhost")
    if bool(args.cert) != bool(args.key):
        parser.error("--cert and --key must be supplied together.")
    public = urlsplit(args.public_url)
    if args.public_url and (public.scheme != "https" or not public.netloc or public.path not in ("", "/")
                            or public.username or public.password or public.query or public.fragment):
        parser.error("--public-url must be an HTTPS origin without a path or credentials.")
    if (remote or args.cert) and not (args.public_url and args.cert and args.key):
        parser.error("Shared hosting requires --public-url https://HOST:PORT --cert CERT.pem --key KEY.pem.")
    if args.public_url and not args.cert:
        parser.error("HTTPS requires --cert and --key.")
    with instance_guard(args.data.resolve()), HubServer(
            (args.host, args.port), TeamStore(args.data), args.public_url) as server:
        if args.cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(args.cert, args.key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
        address = args.public_url.rstrip("/") or f"http://127.0.0.1:{server.server_port}"
        print(f"Team Hub: {address}\nPersonal wiki is unchanged. Keep this host running for teammates.", flush=True)
        watching = threading.Event()
        if args.stop_file:
            def watch_stop():
                while not watching.wait(.3):
                    if args.stop_file.exists():
                        server.shutdown()
                        return
            threading.Thread(target=watch_stop, daemon=True).start()
        if args.open:
            import webbrowser
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping Team Hub. Active jobs will be recovered as interrupted on next start.", flush=True)
        finally:
            watching.set()
            if args.stop_file:
                args.stop_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
