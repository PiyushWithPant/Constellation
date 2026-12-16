"""Explicit browser asset paths, shared by both HTTP services."""
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
GRAPH_TEMPLATE = WEB / "templates" / "graph.html"
FILES = {
    **{name: WEB / "pages" / name for name in ("index.html", "teamhub.html", "guide.html")},
    **{name: WEB / "scripts" / name for name in (
        "app.js", "teamhub.js", "usage.js", "theme.js", "markdown.js", "job-status.js")},
    **{name: WEB / "styles" / name for name in ("style.css", "teamhub.css", "usage.css")},
    "favicon.svg": WEB / "images" / "favicon.svg",
}
SHARED_ASSETS = frozenset({"theme.js", "markdown.js", "job-status.js", "favicon.svg"})
PERSONAL_ASSETS = SHARED_ASSETS | {"app.js", "usage.js", "style.css", "usage.css", "guide.html"}
TEAM_ASSETS = SHARED_ASSETS | {"teamhub.js", "teamhub.css"}
CONTENT_TYPES = {
    ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
}


def read_asset(name: str) -> tuple[bytes, str]:
    path = FILES[name]
    return path.read_bytes(), CONTENT_TYPES[path.suffix] + "; charset=utf-8"
