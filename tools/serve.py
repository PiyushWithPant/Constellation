"""Preview the generated static site locally."""
from __future__ import annotations

import argparse
import errno
import re
import subprocess
import sys
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

SITE = Path(__file__).resolve().parent.parent / "site"
SITE_BASE = "/Constellation"


def route(path: str, site: Path = SITE) -> str:
    candidate = (site / path.lstrip("/")).resolve()
    if not candidate.is_relative_to(site.resolve()):
        raise ValueError("Path leaves the static site.")
    if candidate.is_file():
        return path
    if candidate.is_dir() and (candidate / "index.html").is_file():
        return path.rstrip("/") + "/index.html"
    for line in (site / "_redirects").read_text(encoding="utf-8").splitlines():
        source, target, status = line.split()
        pattern = re.sub(r":[a-z]+", "[^/]+", re.escape(source))
        if status == "200" and re.fullmatch(pattern, path):
            return target
    return path


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE), **kwargs)

    def do_GET(self) -> None:
        requested = unquote(urlsplit(self.path).path)
        if requested == SITE_BASE or requested.startswith(SITE_BASE + "/"):
            requested = requested[len(SITE_BASE):] or "/"
        try:
            self.path = route(requested)
        except ValueError:
            self.send_error(403, "Path leaves the static site.")
            return
        super().do_GET()

    def end_headers(self) -> None:
        for line in (SITE / "_headers").read_text(encoding="utf-8").splitlines():
            if line.startswith("  "):
                name, value = line.strip().split(":", 1)
                self.send_header(name, value.strip())
        super().end_headers()


def create_server(port: int, auto_port: bool = False) -> ThreadingHTTPServer:
    try:
        return ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        if not auto_port or (exc.errno not in (errno.EACCES, errno.EADDRINUSE)
                             and getattr(exc, "winerror", None) not in (10013, 10048)):
            raise
        print(f"Port {port} is unavailable; choosing another localhost port.", flush=True)
        return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--auto-port", action="store_true", help="Choose another localhost port if this one is unavailable.")
    parser.add_argument("--open", action="store_true", help="Open the local preview in your browser.")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild the clean demo and download before previewing.")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Port must be between 0 and 65535.")
    if args.rebuild:
        print("\nCONSTELLATION\nKnowledge, beautifully connected.\n\nPreparing your local demo...", flush=True)
        result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("build.py"))],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.returncode:
            parser.exit(1, f"Preview build failed:\n{result.stdout}\n")
    if not (SITE / "site-manifest.json").is_file():
        parser.exit(1, "Build the site first: python tools\\build.py\n")
    try:
        server = create_server(args.port, args.auto_port)
    except OSError as exc:
        parser.exit(1, f"Could not start the local preview: {exc}\n")
    with server:
        url = f"http://127.0.0.1:{server.server_port}{SITE_BASE}/"
        print(f"Constellation static showcase: {url}", flush=True)
        print("Local demo only - no deployment or live AI.\nKeep this window open. Ctrl+C stops the preview.", flush=True)
        if args.open:
            try:
                opened = webbrowser.open(url)
            except webbrowser.Error as exc:
                print(f"Browser launch failed: {exc}. Open the URL above manually.", file=sys.stderr)
            else:
                if not opened:
                    print("Could not open the browser. Open the URL above manually.", file=sys.stderr)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping static preview.", flush=True)


if __name__ == "__main__":
    main()
