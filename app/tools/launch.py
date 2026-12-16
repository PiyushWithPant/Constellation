"""Quiet local setup and launcher. --check never downloads or connects."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parent.parent


def local_environment(root: Path) -> dict[str, str]:
    env = os.environ.copy()
    if env.get("WIKI_ROOT") and Path(env["WIKI_ROOT"]).resolve() != root.resolve():
        print("Ignoring inherited WIKI_ROOT: this launcher always uses its own application folder.", flush=True)
    env["WIKI_ROOT"] = str(root)
    return env


def pinned_requirements(root: Path) -> dict[str, str]:
    pins = {}
    for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9.!+_-]*)", line.strip())
        if not match:
            raise ValueError("Setup requires reviewed, exactly pinned requirements.txt entries.")
        pins[match[1]] = match[2]
    if not pins:
        raise ValueError("requirements.txt contains no pinned dependencies.")
    return pins


def dependencies_match(python: Path, pins: dict[str, str], env: dict[str, str]) -> bool:
    code = (
        "import importlib.metadata as m,json,sys\n"
        "installed={}\n"
        "for name in json.loads(sys.argv[1]):\n"
        " try: installed[name]=m.version(name)\n"
        " except m.PackageNotFoundError: installed[name]=None\n"
        "print(json.dumps(installed))\n"
    )
    result = subprocess.run(
        [str(python), "-c", code, json.dumps(pins)], env=env,
        check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout) == pins


class Progress:
    def __init__(self) -> None:
        self.terminal = sys.stdout.isatty()
        self.color = self.terminal and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
        self.width = 0
        if self.color and os.name == "nt":
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.windll.kernel32
            kernel.GetStdHandle.restype = wintypes.HANDLE
            kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            handle = kernel.GetStdHandle(-11)
            mode = wintypes.DWORD()
            self.color = bool(kernel.GetConsoleMode(handle, ctypes.byref(mode))
                              and kernel.SetConsoleMode(handle, mode.value | 4))
        print(self.paint("\n       C O N S T E L L A T I O N", "96"))
        print("       Knowledge, beautifully connected.\n", flush=True)

    def paint(self, text: str, color: str) -> str:
        return f"\033[{color}m{text}\033[0m" if self.color else text

    def update(self, percent: int, label: str) -> None:
        filled = percent * 24 // 100
        bar = self.paint("=" * filled, "96") + self.paint("." * (24 - filled), "90")
        line = f"  [{bar}] {percent:3}%  {label}"
        plain_width = 35 + len(label)
        if self.terminal:
            print("\r" + line + " " * max(0, self.width - plain_width), end="", flush=True)
            self.width = plain_width
        else:
            print(line, flush=True)

    def end(self) -> None:
        if self.terminal and self.width:
            print(flush=True)
            self.width = 0


def prepare_python(root: Path, env: dict[str, str], *,
                   log: TextIO | None = None, progress: Progress | None = None) -> Path:
    if progress:
        progress.update(10, "Preparing Python")
    python = root / ".venv" / "Scripts" / "python.exe"
    pins = pinned_requirements(root)
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")],
                       check=True, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    version_check = "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)"
    subprocess.run([str(python), "-c", version_check], check=True, env=env,
                   stdout=log, stderr=subprocess.STDOUT)
    if progress:
        progress.update(35, "Preparing app components")
    if not dependencies_match(python, pins, env):
        subprocess.run(
            [str(python), "-m", "pip", "--disable-pip-version-check", "--no-input", "install", "-r", str(root / "requirements.txt")],
            check=True, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        )
        if not dependencies_match(python, pins, env):
            raise RuntimeError("Installed dependency versions do not match requirements.txt.")
    if env.get("COPILOT_CLI_PATH"):
        if not Path(env["COPILOT_CLI_PATH"]).is_file():
            raise ValueError("COPILOT_CLI_PATH points to a missing runtime; correct or remove that override.")
    else:
        if progress:
            progress.update(70, "Preparing Copilot")
        subprocess.run([str(python), "-m", "copilot", "download-runtime"], check=True,
                       cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    return python


def initialize_workspace(root: Path, python: Path, env: dict[str, str]) -> None:
    for folder in ("wiki", "raw/incoming", "raw/archive", "evidence", "registry", ".local"):
        root.joinpath(*folder.split("/")).mkdir(parents=True, exist_ok=True)
    for name, text in (("wiki/log.md", "# Log\n"), ("registry/sources.jsonl", ""), ("registry/runs.jsonl", "")):
        path = root.joinpath(*name.split("/"))
        if not path.exists():
            with path.open("x", encoding="utf-8") as target:
                target.write(text)
    artifacts = ("wiki/index.md", "build/graph/graph.json", "build/graph/graph.html", "build/search/index.json")
    if any(not root.joinpath(*name.split("/")).is_file() for name in artifacts):
        print("Building missing local indexes and graph...", flush=True)
        subprocess.run([str(python), str(root / "tools" / "build.py")], check=True, cwd=root, env=env)


def run_app(root: Path, python: Path, env: dict[str, str], port: int,
            log: TextIO, progress: Progress) -> None:
    progress.update(90, "Opening your workspace")
    command = [str(python), "-u", str(root / "tools" / "webapp.py"),
               "--open", "--auto-port", "--port", str(port)]
    ready = False
    with subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace") as process:
        try:
            assert process.stdout is not None
            for line in process.stdout:
                log.write(line)
                log.flush()
                if line.startswith("Constellation: http://127.0.0.1:"):
                    ready = True
                    progress.update(100, "Ready")
                    progress.end()
                    print("\n  Open " + progress.paint(line.split(" ", 1)[1].strip(), "96"))
                    print("  Keep this window open. Press Ctrl+C to close.\n", flush=True)
            code = process.wait()
        except KeyboardInterrupt:
            progress.end()
            print("\n  Closing Constellation...", flush=True)
            code = process.wait()
        if code:
            raise RuntimeError(f"Workspace exited with code {code}.")
        if not ready:
            raise RuntimeError("Workspace stopped before it became ready.")


def configure_account_host(root: Path) -> None:
    from services.auth_hosts import configured_host, validate_host
    from services.copilot_ingestion import write_atomic

    host = configured_host(root)
    marker = root / ".local" / "github-host-confirmed"
    previous = marker.read_text(encoding="ascii").strip() if marker.is_file() else None
    if previous == host:
        return
    print("\n  GitHub.com: press Enter. Enterprise Cloud: enter your organization.ghe.com host.")
    chosen = validate_host(input(f"  Account host [{host}]: ").strip() or host)
    path = root / "config" / "wiki.yaml"
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(r"(?m)^  github_host: [^\r\n]+$", "  github_host: " + chosen, text)
    if count != 1:
        raise ValueError("Expected one copilot.github_host setting. Review config/wiki.yaml manually.")
    write_atomic(path, updated)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(chosen + "\n", encoding="ascii")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check this interpreter's pinned dependencies and initialize missing artifacts, without downloads/AI.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535.")
    try:
        if sys.version_info < (3, 11):
            raise ValueError("Python 3.11 or newer is required. Install an approved version and relaunch.")
        env = local_environment(ROOT)
        if args.check:
            from webapp import instance_guard

            python = Path(sys.executable)
            if not dependencies_match(python, pinned_requirements(ROOT), env):
                raise ValueError("This interpreter does not have the pinned requirements.txt versions. Run the normal launcher.")
            with instance_guard(ROOT):
                initialize_workspace(ROOT, python, env)
            print("Local setup check passed. No downloads, account connection or AI calls were made.")
            return
        progress = Progress()
        log_path = ROOT / ".local" / "launcher.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        env["PYTHONIOENCODING"] = "utf-8"
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"\n--- Launch {datetime.now().isoformat(timespec='seconds')} ---\n")
            try:
                python = prepare_python(ROOT, env, log=log, progress=progress)
                progress.end()
                configure_account_host(ROOT)
                run_app(ROOT, python, env, args.port, log, progress)
            except (OSError, ValueError, RuntimeError, EOFError, subprocess.CalledProcessError):
                traceback.print_exc(file=log)
                progress.end()
                print(progress.paint("\n  Constellation could not finish starting.", "91"))
                parser.exit(1, f"  Details: {log_path}\n  Fix the reported problem, then launch again. Your knowledge is unchanged.\n")
            except KeyboardInterrupt:
                progress.end()
                print("\n  Setup paused. Launch again when ready.", flush=True)
    except (OSError, ValueError, RuntimeError, EOFError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Constellation could not start: {exc}\n")


if __name__ == "__main__":
    main()
