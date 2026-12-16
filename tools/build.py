"""Build only the clean local release and static recruiter site; never read live knowledge."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import re
import stat
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = "1.0.1"
DOWNLOAD = f"Constellation-local-{VERSION}.zip"
PREFIX = "Constellation/"
SITE_BASE = "/Constellation"
SITE_URL = "https://piyushwithpant.github.io" + SITE_BASE + "/"
SITE_TITLE = "Constellation | Piyush Pant's Knowledge Graph Project"
SITE_DESCRIPTION = ("Explore Piyush Pant's interactive knowledge graph and a preview of Constellation, "
                    "his knowledge workspace project at Audi.")
AUTHORSHIP = {"application": "Constellation", "original_author": {
    "name": "Piyush Pant", "email": "piyushpant15@gmail.com", "website": "https://piyushwithpant.github.io/"}}
APP_FILES = (
    "Constellation.cmd", "start-wiki.ps1", "requirements.txt", "README.md", "SHARING.md", "AI.md", "AUTHORS.json", "LICENSE",
    ".github/copilot-instructions.md",
    "tools/launch.py", "tools/build.py", "tools/impact.py", "tools/ingest.py",
    "tools/lint.py", "tools/log_run.py", "tools/review.py", "tools/search.py",
    "tools/teamhub.py", "tools/web_assets.py", "tools/webapp.py", "tools/wikilib.py",
    "tools/services/__init__.py", "tools/services/auth_hosts.py",
    "tools/services/copilot_ingestion.py", "tools/services/knowledge_bases.py",
    "tools/services/team_store.py", "tools/services/usage.py", "tools/services/wiki_workflows.py",
    "tools/web/pages/index.html", "tools/web/pages/teamhub.html", "tools/web/pages/guide.html",
    "tools/web/scripts/app.js", "tools/web/scripts/teamhub.js", "tools/web/scripts/usage.js",
    "tools/web/scripts/theme.js", "tools/web/scripts/markdown.js", "tools/web/scripts/job-status.js",
    "tools/web/styles/style.css", "tools/web/styles/teamhub.css", "tools/web/styles/usage.css",
    "tools/web/images/favicon.svg", "tools/web/templates/graph.html",
    "schemas/page.schema.json", "schemas/run.schema.json", "schemas/source-manifest.schema.json",
    "templates/analysis.md", "templates/change.md", "templates/component.md", "templates/concept.md",
    "templates/dataset.md", "templates/decision.md", "templates/glossary.md", "templates/issue.md",
    "templates/organization.md", "templates/person.md", "templates/project.md",
    "templates/requirement.md", "templates/source.md",
)
ASSETS = (
    "scripts/app.js", "scripts/teamhub.js", "scripts/usage.js", "scripts/theme.js",
    "scripts/markdown.js", "scripts/job-status.js", "styles/style.css", "styles/teamhub.css",
    "styles/usage.css", "images/favicon.svg",
)
PRIVATE = (
    re.compile(r"[A-Za-z]:[\\/]+Users[\\/]|/(?:home|Users)/"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16})\b"),
    re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    re.compile(r"(?im)^\s*(?:GITHUB_TOKEN|GH_TOKEN|COPILOT_TOKEN|API_KEY|CLIENT_SECRET)\s*[:=]\s*[\"']?[A-Za-z0-9_+/=-]{12,}"),
)


def no_links(path: Path, root: Path) -> None:
    if not path.absolute().is_relative_to(root.absolute()):
        raise ValueError("Build path must be inside the personal edition.")
    for current in (path, *path.parents):
        if current == root.parent:
            break
        if current.is_symlink() or (current.exists() and getattr(current.lstat(), "st_reparse_tag", 0) in (
            getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003),
            getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C),
        )):
            raise ValueError(f"Linked build input/output is not allowed: {path.name}")


def read(root: Path, relative: str) -> bytes:
    path = root.joinpath(*relative.split("/"))
    no_links(path, root)
    if not path.is_file():
        raise ValueError(f"Required source file is missing: {relative}")
    data = path.read_bytes()
    text = data.decode("utf-8")
    if any(pattern.search(text) for pattern in PRIVATE):
        raise ValueError(f"Possible private path or credential in outgoing input: {relative}")
    return data


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=True, indent=2) + "\n").encode("utf-8")


def add_manifest(files: dict[str, bytes], name: str) -> None:
    files[name] = json_bytes({"application": "Constellation", "version": VERSION,
        "original_author": AUTHORSHIP["original_author"],
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}})


def yaml_document(root: Path, relative: str) -> dict:
    spec = importlib.util.spec_from_file_location("showcase_wikilib", root / "app" / "tools" / "wikilib.py")
    if spec is None or spec.loader is None:
        raise ValueError("The application YAML parser could not be loaded.")
    parser = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parser)
    document = parser.yaml_load(read(root, relative).decode())
    if not isinstance(document, dict):
        raise ValueError(f"Expected YAML settings: {relative}")
    return document


def local_files(root: Path) -> dict[str, bytes]:
    files = {name: read(root, "app/" + name) for name in APP_FILES}
    if json.loads(files["AUTHORS.json"]) != AUTHORSHIP:
        raise ValueError("Original application authorship metadata differs from the reviewed release.")
    for name in ("wiki.yaml", "relations.yaml", "terminology.yaml"):
        files["config/" + name] = read(root, "starter/" + name)
    settings = yaml_document(root, "starter/wiki.yaml")
    copilot, access = settings.get("copilot"), settings.get("access")
    if (not isinstance(copilot, dict) or not isinstance(access, dict)
            or copilot.get("enabled") is not True or copilot.get("service_approved") is not True
            or access.get("classification") != "Public"):
        raise ValueError("Release starter settings must enable only the Public-content Copilot configuration.")
    if copilot.get("github_host") != "github.com":
        raise ValueError("Fresh release must default to GitHub.com.")
    files.update({"VERSION.txt": (VERSION + "\n").encode(), "wiki/log.md": b"# Log\n",
                  "registry/sources.jsonl": b"", "registry/runs.jsonl": b""})
    add_manifest(files, "release-manifest.json")
    return files


def archive_bytes(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(PREFIX + name)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return buffer.getvalue()


def dataset(root: Path, name: str) -> dict:
    data = json.loads(read(root, "showcase/" + name + ".json"))
    ids, sources = set(), set()
    for source in data["sources"]:
        if not re.fullmatch(r"[a-z0-9-]+", source["id"]) or source["id"] in sources or not source["text"].strip():
            raise ValueError(f"Invalid or duplicate public source in {name}.")
        sources.add(source["id"])
    for page in data["pages"]:
        source = page.get("source")
        provenance_valid = (source in sources and page.get("locator")) or (
            source is None and page.get("provenance") == "self_reported")
        if (not re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+", page["id"]) or page["id"] in ids
                or not provenance_valid or not page.get("body")
                or not page.get("title") or not page.get("type") or not page.get("description")):
            raise ValueError(f"Invalid, duplicate or uncited public page in {name}.")
        ids.add(page["id"])
    for edge in data["relations"]:
        if edge["source"] not in ids or edge["target"] not in ids:
            raise ValueError(f"Broken graph relationship in {name}.")
    return data


def graph_html(root: Path, data: dict) -> bytes:
    vocabulary = {**yaml_document(root, "starter/relations.yaml")["kinds"], **data.get("relation_kinds", {})}
    nodes = []
    for page in data["pages"]:
        source = next((source for source in data["sources"] if source["id"] == page.get("source")), None)
        nodes.append({"id": page["id"], "title": page["title"], "type": page["type"],
            "status": "draft", "review": "pending", "path": "wiki/" + page["id"] + ".md",
            "details": {"description": page["description"], "classification": "Public",
                "review": {"state": "pending"}, "tags": [], "aliases": [],
                "evidence": "supported" if source else "self-reported",
                "open_questions": [], "body": page["body"],
                "dir": "wiki/" + page["id"].rsplit("/", 1)[0], "uid": page["id"],
                "sources": [{"id": source["id"], "title": source["title"],
                             "path": "raw/archive/" + source["id"] + "/brief.md"}] if source else []}})
    edges = []
    for edge in data["relations"]:
        if edge["kind"] not in vocabulary:
            raise ValueError("Showcase relation is not in the starter vocabulary.")
        if edge.get("past_kind") and edge["past_kind"] not in vocabulary:
            raise ValueError("Showcase past relation is not in the vocabulary.")
        if edge.get("valid_through") and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", edge["valid_through"]):
            raise ValueError("Invalid relation end month.")
        page = next(page for page in data["pages"] if page["id"] == edge["source"])
        spec = vocabulary[edge["kind"]]
        edges.append(edge | {"label": spec["label"], "inverse": spec["inverse"],
                             "basis": "explicit" if page.get("source") else "self_reported",
                             "source_ids": [page["source"]] if page.get("source") else [],
                             "locator": edge.get("locator", page.get("locator", ""))})
    payload = json.dumps({"nodes": nodes, "edges": edges, "relation_kinds": vocabulary}, ensure_ascii=True).replace("</", "<\\/")
    template = read(root, "app/tools/web/templates/graph.html").decode()
    return (template.replace("__THEME__", read(root, "app/tools/web/scripts/theme.js").decode())
            .replace("__MARKDOWN__", read(root, "app/tools/web/scripts/markdown.js").decode())
            .replace("__DATA__", payload)).encode()


def site_files(root: Path, release: bytes) -> dict[str, bytes]:
    personal, team = dataset(root, "portfolio"), dataset(root, "workspace")
    files = {"AUTHORS.json": read(root, "app/AUTHORS.json"), "LICENSE": read(root, "app/LICENSE"),
             ".nojekyll": b"",
             "googlec58b502eff80df3a.html": read(root, "showcase/googlec58b502eff80df3a.html")}
    for name in ASSETS:
        content = read(root, "app/tools/web/" + name)
        if name == "scripts/app.js":
            content = content.replace(b"Private chats saved on the team host", b"Example chats: tab memory only")
            text = content.decode()
            text = text.replace('document.title = "Constellation";', f'document.title = {json.dumps(SITE_TITLE)};')
            text = re.sub(r"(?<![\w.])location\.pathname", "window.ConstellationPaths.logical(location.pathname)", text)
            text = text.replace('$("team-frame").contentWindow.location.pathname',
                                'window.ConstellationPaths.logical($("team-frame").contentWindow.location.pathname)')
            text = text.replace("history[", "window.ConstellationPaths.history[")
            text = text.replace("history.replaceState(", "window.ConstellationPaths.history.replaceState(")
            text = text.replace("const url = new URL(path, location.origin);",
                                "const url = new URL(path, location.origin);\n  url.pathname = window.ConstellationPaths.logical(url.pathname);")
            text = text.replace("frame.contentWindow.location.replace(path)", "frame.contentWindow.location.replace(window.ConstellationPaths.url(path))")
            text = text.replace('location.replace("/settings")', 'location.replace(window.ConstellationPaths.url("/settings"))')
            text = text.replace('return "/background";', 'return window.ConstellationPaths.url("/background");')
            text = text.replace('return teamWiki ? teamWiki + "/build/graph/graph.html" : "/graph";',
                                'return window.ConstellationPaths.url(teamWiki ? teamWiki + "/build/graph/graph.html" : "/graph");')
            content = text.encode()
        if name == "scripts/teamhub.js":
            content = content.replace(b'location.pathname.startsWith("/team-hub/")',
                                      b'window.ConstellationPaths.logical(location.pathname).startsWith("/team-hub/")')
        files[name.rsplit("/", 1)[1]] = content
    injection = ('<script src="/showcase-paths.js"></script>'
                 '<link rel="stylesheet" href="/showcase.css"><script src="/showcase.js"></script>')
    html_pages = {}
    for source, target in (("index.html", "index.html"), ("teamhub.html", "team-hub/index.html")):
        html = read(root, "app/tools/web/pages/" + source).decode()
        if source == "index.html":
            description = '<meta name="description" content="Knowledge, beautifully connected. A single detail is a spark; connected, they become a constellation.">'
            hero = '<p class="hero-description">A single detail is a spark; connected, they become a constellation.</p>'
            credit = 'Made by <strong>Piyush Pant</strong></span>'
            for expected in (description, hero, credit, "<title>Constellation</title>"):
                if html.count(expected) != 1:
                    raise ValueError("Preview SEO source markup has changed; update the site builder.")
            structured_data = {"@context": "https://schema.org", "@type": "WebSite",
                               "name": "Constellation", "url": SITE_URL,
                               "description": SITE_DESCRIPTION,
                               "creator": {"@type": "Person", "name": "Piyush Pant",
                                           "url": AUTHORSHIP["original_author"]["website"]}}
            metadata = (f'<meta name="description" content="{SITE_DESCRIPTION}">\n'
                        f'<link rel="canonical" href="{SITE_URL}">\n'
                        f'<meta property="og:type" content="website">\n'
                        f'<meta property="og:site_name" content="Constellation">\n'
                        f'<meta property="og:title" content="{SITE_TITLE}">\n'
                        f'<meta property="og:description" content="{SITE_DESCRIPTION}">\n'
                        f'<meta property="og:url" content="{SITE_URL}">\n'
                        '<meta name="twitter:card" content="summary">\n'
                        f'<script type="application/ld+json">{json.dumps(structured_data)}</script>')
            html = html.replace(description, metadata)
            html = html.replace("<title>Constellation</title>", f"<title>{SITE_TITLE}</title>")
            html = html.replace(hero, '<p class="hero-description">Explore Piyush Pant\'s interactive knowledge graph and AI workspace.</p>')
            html = html.replace(credit, 'Made by <strong>Piyush Pant</strong>'
                '<small class="showcase-credit-note">This is only a preview of the project I built at Audi.'
                ' <a href="/downloads/' + DOWNLOAD + '" class="showcase-download-link">Download app</a></small></span>')
        else:
            html = html.replace("</head>", '<meta name="robots" content="noindex, follow"></head>')
        html = html.replace("</head>", injection + "</head>")
        html = html.replace('src="./', 'src="/').replace('href="./', 'href="/')
        html = html.replace("http://127.0.0.1:8765/dashboard", "/dashboard")
        html = html.replace("http://127.0.0.1:8766/", "/team-hub/")
        html = html.replace("History saved on this PC", "Example history: resets on reload")
        html = html.replace('src="/', 'src="' + SITE_BASE + '/').replace('href="/', 'href="' + SITE_BASE + '/')
        files[target] = html.encode()
        html_pages[target] = html
    guide = read(root, "app/tools/web/pages/guide.html").decode()
    files["guide.html"] = guide.replace('<p class="tag">', '<p class="note">This guide is for the real local application. This hosted site is a static showcase: no sign-in, uploads or AI. <a href="' + SITE_BASE + '/downloads/' + DOWNLOAD + '">Download the local application</a> to follow the steps.</p><p class="tag">', 1).encode()
    files["showcase-paths.js"] = read(root, "showcase/paths.js")
    files["showcase.js"] = (read(root, "showcase/showcase.js")
        .replace(b'nativeFetch("/" + name)', b'nativeFetch(window.ConstellationPaths.url("/" + name))'))
    files["showcase.css"] = read(root, "showcase/showcase.css")
    files["portfolio.json"], files["workspace.json"] = json_bytes(personal), json_bytes(team)
    preview_note = b'Made by <strong>Piyush Pant</strong></span>'
    with_preview_note = b'Made by <strong>Piyush Pant</strong><small>This is only a preview of the project I built at Audi.</small></span>'
    graph = graph_html(root, personal)
    graph = graph.replace(b'href="../../${esc(n.path)}"', b'href="../${esc(n.path)}"')
    graph = graph.replace(b'esc("../../" + s.path)', b'esc("../" + s.path)')
    files["graphs/personal.html"] = (graph
        .replace(b"<body>", b'<body data-portfolio-preview="true">', 1)
        .replace(b"</head>", b'<meta name="robots" content="noindex, follow"></head>', 1)
        .replace(preview_note, with_preview_note))
    team_graph = graph_html(root, team).replace(b'href="../../${esc(n.path)}"', b'href="../${esc(n.path)}"')
    team_graph = team_graph.replace(b'esc("../../" + s.path)', b'esc("../" + s.path)')
    team_graph = team_graph.replace(b'const teamLayout = /(?:^|\\/)api\\/teams\\/[a-f0-9]{32}\\/wiki\\//.test(location.pathname);',
                                    b'const teamLayout = true;')
    files["graphs/team.html"] = (team_graph
        .replace(b"</head>", b'<meta name="robots" content="noindex, follow"></head>', 1)
        .replace(preview_note, with_preview_note))
    for data in (personal, team):
        for source in data["sources"]:
            path = "raw/archive/" + source["id"] + "/brief.md"
            if path in files and files[path] != source["text"].encode():
                raise ValueError("Public workspace source IDs must not collide.")
            files[path] = source["text"].encode()
        for page in data["pages"]:
            provenance = ("Source: " + page["source"] + ", " + page["locator"]) if page.get("source") else "Self-reported portfolio information."
            files["wiki/" + page["id"] + ".md"] = (page["body"] + "\n\n" + provenance + "\n").encode()
    files["downloads/" + DOWNLOAD] = release
    files["downloads/" + DOWNLOAD + ".sha256"] = (hashlib.sha256(release).hexdigest() + "  " + DOWNLOAD + "\n").encode()
    routes = [
        "/graph /graphs/personal.html 200", "/background /graphs/personal.html 200",
        "/team-hub/api/teams/:id/wiki/build/graph/graph.html /graphs/team.html 200",
        "/team-hub/ /team-hub/index.html 200",
    ]
    for source in team["sources"]:
        suffix = "/raw/archive/" + source["id"] + "/brief.md"
        routes.append("/team-hub/api/teams/:id/wiki" + suffix + " " + suffix + " 200")
    for page in team["pages"]:
        suffix = "/wiki/" + page["id"] + ".md"
        routes.append("/team-hub/api/teams/:id/wiki" + suffix + " " + suffix + " 200")
    for route in ("/login", "/dashboard", "/pages", "/copilot", "/copilot/ingest", "/copilot/update",
                  "/copilot/health", "/copilot/review", "/settings", "/settings/usage", "/about", "/teams"):
        routes.append(route + " /index.html 200")
        files[route.lstrip("/") + "/index.html"] = html_pages["index.html"].encode()
    files["_redirects"] = ("\n".join(routes) + "\n").encode()
    files["sitemap.xml"] = (f'<?xml version="1.0" encoding="UTF-8"?>\n'
                            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                            f'<url><loc>{SITE_URL}</loc></url></urlset>\n').encode()
    files["_headers"] = b"""/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=()
  Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-src 'self'; frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'none'
"""
    add_manifest(files, "site-manifest.json")
    return files


def verify_zip(data: bytes, expected: dict[str, bytes]) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names) or set(names) != {PREFIX + name for name in expected}:
            raise ValueError("Application ZIP has missing, extra or duplicate members.")
        if any(archive.read(PREFIX + name) != content for name, content in expected.items()):
            raise ValueError("Application ZIP differs from the clean release inputs.")


def write_tree(root: Path, folder: str, files: dict[str, bytes], verify: bool) -> None:
    output = root / folder
    no_links(output, root)
    existing = {}
    if output.exists():
        for path in output.rglob("*"):
            no_links(path, root)
            if path.is_file():
                existing[path.relative_to(output).as_posix()] = path
    extras = existing.keys() - files.keys()
    if extras:
        raise ValueError(f"Unexpected files in {folder}; inspect/remove them before release: {', '.join(sorted(extras))}")
    for name, content in files.items():
        path = output.joinpath(*name.split("/"))
        no_links(path, root)
        if verify:
            if not path.is_file() or path.read_bytes() != content:
                raise ValueError(f"Missing, stale or modified generated file: {folder}/{name}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)


def build(root: Path = ROOT, *, verify: bool = False) -> dict:
    application = local_files(root)
    release = archive_bytes(application)
    verify_zip(release, application)
    site = site_files(root, release)
    checksum = (hashlib.sha256(release).hexdigest() + "  " + DOWNLOAD + "\n").encode()
    write_tree(root, "dist", {DOWNLOAD: release, DOWNLOAD + ".sha256": checksum}, verify)
    write_tree(root, "site", site, verify)
    if not verify:
        for name in ("wiki.yaml", "relations.yaml", "terminology.yaml"):
            target = root / "app" / "config" / name
            no_links(target, root)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as file:
                    file.write(read(root, "starter/" + name))
    return {"application_files": len(application), "site_files": len(site), "sha256": hashlib.sha256(release).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Compare existing artifacts against current reviewed inputs.")
    args = parser.parse_args()
    try:
        result = build(verify=args.verify)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Build failed: {exc}\n")
    print(("Verified" if args.verify else "Built") + f" {result['application_files']} clean app files and {result['site_files']} static site files.")
    print(f"Application: dist\\{DOWNLOAD}\nDeploy only: site\\\nSHA-256: {result['sha256']}")
    print("No deployment, account connection or AI call was made. No resume files were bundled.")


if __name__ == "__main__":
    main()
