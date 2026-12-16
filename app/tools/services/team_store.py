"""Local SQLite accounts, membership and planning data for the optional Team Hub."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import date
from pathlib import Path

CAPABILITIES = ("ask", "ingest", "update", "health", "tasks", "review")
SESSION_SECONDS = 8 * 60 * 60


class AccessDenied(Exception):
    pass


def text(value: object, label: str, maximum: int, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text.")
    value = value.strip()
    if (required and not value) or len(value) > maximum or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value):
        raise ValueError(f"{label} must contain {'1' if required else '0'}-{maximum} printable characters.")
    return value


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class TeamStore:
    def __init__(self, folder: Path):
        self.folder = folder.resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "hub.sqlite3"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
                    salt TEXT NOT NULL, password TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (
                    hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
                    csrf TEXT NOT NULL, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS copilot_identities (
                    host TEXT NOT NULL, login TEXT NOT NULL, user_id TEXT UNIQUE NOT NULL REFERENCES users(id),
                    PRIMARY KEY(host,login));
                CREATE TABLE IF NOT EXISTS teams (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                    owner TEXT NOT NULL REFERENCES users(id), ai_enabled INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS members (
                    team_id TEXT NOT NULL REFERENCES teams(id), user_id TEXT NOT NULL REFERENCES users(id),
                    capabilities TEXT NOT NULL DEFAULT '[]', role TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(team_id,user_id));
                CREATE TABLE IF NOT EXISTS invites (
                    hash TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id),
                    expires REAL NOT NULL, remaining INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id),
                    title TEXT NOT NULL, description TEXT NOT NULL, project TEXT NOT NULL,
                    assignee TEXT, due TEXT NOT NULL, status TEXT NOT NULL,
                    revision INTEGER NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS chats (
                    team_id TEXT NOT NULL REFERENCES teams(id), chat_id TEXT NOT NULL,
                    user_id TEXT NOT NULL REFERENCES users(id), PRIMARY KEY(team_id,chat_id));
                CREATE TABLE IF NOT EXISTS activity (
                    id INTEGER PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id),
                    user_id TEXT NOT NULL REFERENCES users(id), action TEXT NOT NULL, at REAL NOT NULL);
            """)

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def register(self, data: dict) -> dict:
        username = text(data.get("username"), "Username", 40).lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,39}", username):
            raise ValueError("Use 3-40 letters, numbers, dots, underscores or hyphens for your username.")
        name = text(data.get("name"), "Display name", 80)
        password = data.get("password")
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise ValueError("Use a password of 12-256 characters. Do not reuse your work password.")
        salt = secrets.token_hex(16)
        hashed = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
        user = {"id": uuid.uuid4().hex, "username": username, "name": name}
        try:
            with self.db() as db:
                db.execute("INSERT INTO users VALUES (?,?,?,?,?)",
                           (user["id"], username, name, salt, hashed))
        except sqlite3.IntegrityError as exc:
            raise ValueError("That username is unavailable.") from exc
        return user

    def login(self, data: dict) -> dict:
        username = text(data.get("username"), "Username", 40).lower()
        password = data.get("password")
        if not isinstance(password, str) or len(password) > 256:
            raise AccessDenied("Invalid username or password.")
        with self.db() as db:
            user = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        salt = user["salt"] if user else "00" * 16
        hashed = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
        if user is None or not hmac.compare_digest(hashed, user["password"]):
            raise AccessDenied("Invalid username or password.")
        return {key: user[key] for key in ("id", "username", "name")}

    def session(self, user_id: str) -> tuple[str, str]:
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.db() as db:
            db.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES (?,?,?,?)",
                       (digest(token), user_id, csrf, time.time() + SESSION_SECONDS))
        return token, csrf

    def copilot_user(self, identity: dict, legacy_session: str = "") -> dict:
        """Only the protected local backend may supply a freshly verified SDK identity."""
        host, login = identity.get("host"), identity.get("login")
        from services.auth_hosts import configured_host

        if (host != configured_host() or not isinstance(login, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", login)):
            raise AccessDenied("A verified Copilot username on the configured GitHub host is required.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT u.id,u.username,u.name FROM users u JOIN copilot_identities c ON c.user_id=u.id
                                WHERE c.host=? AND c.login=?""", (host, login.lower())).fetchone()
            if row:
                return dict(row)
            owner = db.execute("SELECT id FROM users ORDER BY rowid LIMIT 1").fetchone()
            legacy = None
            if owner and legacy_session:
                try:
                    legacy = self.authenticate(legacy_session)
                except AccessDenied:
                    logging.getLogger(__name__).info("Expired or foreign legacy cookie; verifying the Copilot profile independently.")
                if legacy and db.execute("SELECT 1 FROM copilot_identities WHERE user_id=?", (legacy["id"],)).fetchone():
                    logging.getLogger(__name__).info("Legacy profile already linked; it cannot grant access to another Copilot identity.")
                    legacy = None
            if legacy:
                uid = legacy["id"]
            else:
                if owner and not db.execute("SELECT 1 FROM copilot_identities WHERE user_id=?",
                                            (owner["id"],)).fetchone():
                    raise AccessDenied("Sign in to your existing Team Hub account once in the previous Team Hub tab, "
                                       "then retry here to link it to Copilot. Existing teams will not be reassigned.")
                uid = uuid.uuid4().hex
                db.execute("INSERT INTO users VALUES (?,?,?,?,?)",
                           (uid, f"copilot:{host}:{login.lower()}", login, "", ""))
            db.execute("INSERT INTO copilot_identities VALUES (?,?,?)", (host, login.lower(), uid))
            return dict(db.execute("SELECT id,username,name FROM users WHERE id=?", (uid,)).fetchone())

    def matches_identity(self, user_id: str, identity: dict) -> bool:
        with self.db() as db:
            return db.execute("SELECT 1 FROM copilot_identities WHERE user_id=? AND host=? AND login=?",
                              (user_id, identity["host"], identity["login"].lower())).fetchone() is not None

    def authenticate(self, token: str) -> dict:
        with self.db() as db:
            row = db.execute("""SELECT u.id,u.username,u.name,s.csrf FROM sessions s
                                JOIN users u ON u.id=s.user_id WHERE s.hash=? AND s.expires>?""",
                             (digest(token), time.time())).fetchone()
        if row is None:
            raise AccessDenied("Sign in to Team Hub.")
        return dict(row)

    def logout(self, token: str) -> None:
        with self.db() as db:
            db.execute("DELETE FROM sessions WHERE hash=?", (digest(token),))

    def teams(self, user_id: str) -> list[dict]:
        with self.db() as db:
            return [dict(row) for row in db.execute(
                """SELECT t.id,t.name,t.description,t.owner FROM teams t JOIN members m ON m.team_id=t.id
                   WHERE m.user_id=? ORDER BY t.name""", (user_id,))]

    def is_host_owner(self, user_id: str) -> bool:
        with self.db() as db:
            row = db.execute("SELECT id FROM users ORDER BY rowid LIMIT 1").fetchone()
            return row is not None and row["id"] == user_id

    def initialized(self) -> bool:
        with self.db() as db:
            return db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    def team(self, team_id: str, user_id: str, capability: str = "") -> dict:
        with self.db() as db:
            row = db.execute(
                """SELECT t.*,m.capabilities,m.role FROM teams t JOIN members m ON m.team_id=t.id
                   WHERE t.id=? AND m.user_id=?""", (team_id, user_id)).fetchone()
        if row is None:
            raise AccessDenied("You do not have access to this team.")
        team = dict(row)
        team["is_owner"] = team["owner"] == user_id
        team["capabilities"] = list(CAPABILITIES) if team["is_owner"] else json.loads(team["capabilities"])
        if capability and not (team["is_owner"] or capability in team["capabilities"]):
            raise AccessDenied("The team owner has not granted you this permission.")
        return team

    def audit(self, team_id: str, user_id: str, action: str) -> None:
        with self.db() as db:
            self.record(db, team_id, user_id, action)

    @staticmethod
    def record(db, team_id: str, user_id: str, action: str) -> None:
        db.execute("INSERT INTO activity(team_id,user_id,action,at) VALUES (?,?,?,?)",
                   (team_id, user_id, action, time.time()))

    def create(self, user_id: str, data: dict) -> dict:
        if not self.is_host_owner(user_id):
            raise AccessDenied("Only the host owner can create team workspaces on this installation. Join with an invitation.")
        name = text(data.get("name"), "Team name", 80)
        description = text(data.get("description", ""), "Team introduction", 1000, required=False)
        identifier = uuid.uuid4().hex
        with self.db() as db:
            db.execute("INSERT INTO teams(id,name,description,owner) VALUES (?,?,?,?)",
                       (identifier, name, description, user_id))
            db.execute("INSERT INTO members(team_id,user_id) VALUES (?,?)", (identifier, user_id))
            self.record(db, identifier, user_id, "created the team")
        return self.team(identifier, user_id)

    def invite(self, team_id: str, user_id: str) -> dict:
        self.team(team_id, user_id, "owner")
        code = "TH-" + secrets.token_urlsafe(18)
        expires = time.time() + 7 * 86400
        with self.db() as db:
            db.execute("DELETE FROM invites WHERE team_id=?", (team_id,))
            db.execute("INSERT INTO invites VALUES (?,?,?,?)", (digest(code), team_id, expires, 20))
            self.record(db, team_id, user_id, "created a new invitation; earlier codes revoked")
        return {"code": code, "expires": expires, "uses": 20}

    def join(self, user_id: str, code: object) -> dict:
        code = text(code, "Invitation code", 100)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM invites WHERE hash=? AND expires>? AND remaining>0",
                             (digest(code), time.time())).fetchone()
            if row is None:
                raise ValueError("Invitation is invalid, expired or fully used. Ask the owner for a new code.")
            if db.execute("SELECT 1 FROM members WHERE team_id=? AND user_id=?",
                          (row["team_id"], user_id)).fetchone() is None:
                db.execute("INSERT INTO members(team_id,user_id) VALUES (?,?)", (row["team_id"], user_id))
                db.execute("UPDATE invites SET remaining=remaining-1 WHERE hash=?", (digest(code),))
                self.record(db, row["team_id"], user_id, "joined the team with read-only access")
            identifier = row["team_id"]
        return self.team(identifier, user_id)

    def detail(self, team_id: str, user_id: str) -> dict:
        team = self.team(team_id, user_id)
        with self.db() as db:
            members = [dict(row) for row in db.execute(
                """SELECT u.id,u.name,COALESCE(c.login,u.username) AS username,c.host AS account_host,
                          m.role,m.capabilities FROM members m JOIN users u ON u.id=m.user_id
                   LEFT JOIN copilot_identities c ON c.user_id=u.id
                   WHERE m.team_id=? ORDER BY u.name""", (team_id,))]
            for member in members:
                member["is_owner"] = member["id"] == team["owner"]
                member["capabilities"] = list(CAPABILITIES) if member["is_owner"] else json.loads(member["capabilities"])
            tasks = [dict(row) for row in db.execute(
                "SELECT * FROM tasks WHERE team_id=? ORDER BY updated DESC", (team_id,))]
            activity = [dict(row) for row in db.execute(
                """SELECT u.name,a.action,a.at FROM activity a JOIN users u ON u.id=a.user_id
                   WHERE a.team_id=? ORDER BY a.id DESC LIMIT 50""", (team_id,))]
        return {"team": team, "members": members, "tasks": tasks, "activity": activity}

    def member(self, team_id: str, user_id: str, data: dict) -> None:
        self.team(team_id, user_id, "owner")
        target = text(data.get("id"), "Member identifier", 32)
        team = self.team(team_id, target)
        if team["owner"] == target:
            raise ValueError("Owner membership cannot be changed here.")
        remove = data.get("remove", False)
        if not isinstance(remove, bool):
            raise ValueError("Invalid removal request.")
        capabilities = data.get("capabilities", [])
        if (not isinstance(capabilities, list) or any(not isinstance(c, str) or c not in CAPABILITIES
                                                    for c in capabilities)):
            raise ValueError("Choose only the supported member permissions.")
        role = text(data.get("role", ""), "Work role", 120, required=False)
        with self.db() as db:
            if remove:
                db.execute("DELETE FROM members WHERE team_id=? AND user_id=?", (team_id, target))
                db.execute("DELETE FROM invites WHERE team_id=?", (team_id,))
                db.execute("UPDATE tasks SET assignee=NULL,revision=revision+1 WHERE team_id=? AND assignee=?",
                           (team_id, target))
            else:
                db.execute("UPDATE members SET capabilities=?,role=? WHERE team_id=? AND user_id=?",
                           (json.dumps(sorted(set(capabilities))), role, team_id, target))
            self.record(db, team_id, user_id, "removed a member and revoked invitations" if remove else
                        "updated member permissions and work role")

    def enable_ai(self, team_id: str, user_id: str, approved: object) -> None:
        self.team(team_id, user_id, "owner")
        if not isinstance(approved, bool):
            raise ValueError("Confirm the approved host-managed Copilot connection.")
        with self.db() as db:
            db.execute("UPDATE teams SET ai_enabled=? WHERE id=?", (int(approved), team_id))
            self.record(db, team_id, user_id, "enabled the approved team Copilot service" if approved else
                        "disabled new team Copilot operations")

    def task(self, team_id: str, user_id: str, data: dict) -> dict:
        self.team(team_id, user_id, "tasks")
        title = text(data.get("title"), "Task title", 160)
        description = text(data.get("description", ""), "Task notes", 4000, required=False)
        project = text(data.get("project", ""), "Project page", 240, required=False)
        assignee = data.get("assignee") or None
        if assignee is not None:
            if not isinstance(assignee, str):
                raise ValueError("Choose a team member.")
            self.team(team_id, assignee)
        due = text(data.get("due", ""), "Due date", 10, required=False)
        if due and (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due) or date.fromisoformat(due).isoformat() != due):
            raise ValueError("Use a valid YYYY-MM-DD due date.")
        status = data.get("status", "todo")
        if status not in ("todo", "doing", "done"):
            raise ValueError("Choose To do, In progress or Done.")
        identifier = data.get("id") or uuid.uuid4().hex
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise ValueError("Invalid task identifier.")
        if data.get("id") and (type(data.get("revision")) is not int or data["revision"] < 1):
            raise ValueError("Refresh the task before editing it.")
        with self.db() as db:
            if data.get("id"):
                cursor = db.execute(
                    """UPDATE tasks SET title=?,description=?,project=?,assignee=?,due=?,status=?,
                       revision=revision+1,updated=? WHERE id=? AND team_id=? AND revision=?""",
                    (title, description, project, assignee, due, status, time.time(), identifier,
                     team_id, data.get("revision")))
                if cursor.rowcount != 1:
                    raise ValueError("Task changed or is unavailable. Refresh before editing.")
            else:
                db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (identifier, team_id, title, description, project, assignee, due, status, 1, time.time()))
            self.record(db, team_id, user_id, "updated a task" if data.get("id") else "created a task")
            return dict(db.execute("SELECT * FROM tasks WHERE id=?", (identifier,)).fetchone())

    def owns_chat(self, team_id: str, user_id: str, chat_id: str) -> bool:
        with self.db() as db:
            return db.execute("SELECT 1 FROM chats WHERE team_id=? AND user_id=? AND chat_id=?",
                              (team_id, user_id, chat_id)).fetchone() is not None

    def remember_chat(self, team_id: str, user_id: str, chat_id: str) -> None:
        with self.db() as db:
            db.execute("INSERT INTO chats VALUES (?,?,?)", (team_id, chat_id, user_id))
