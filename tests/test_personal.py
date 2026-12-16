"""Synthetic local-provider, release-boundary and fresh-extraction checks."""
from __future__ import annotations

import asyncio
import errno
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "tools"))
import wikilib as W
import launch
from services import copilot_ingestion as C
from services.auth_hosts import configured_host, valid_auth_url, validate_host
from services.team_store import AccessDenied, TeamStore

spec = importlib.util.spec_from_file_location("public_release", ROOT / "tools" / "build.py")
assert spec is not None and spec.loader is not None
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
serve_spec = importlib.util.spec_from_file_location("static_preview", ROOT / "tools" / "serve.py")
assert serve_spec is not None and serve_spec.loader is not None
preview = importlib.util.module_from_spec(serve_spec)
serve_spec.loader.exec_module(preview)


class ConfigSandbox:
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="constellation-personal-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "config").mkdir()
        self.config = self.root / "config" / "wiki.yaml"
        self.starter = (ROOT / "starter" / "wiki.yaml").read_text(encoding="utf-8")
        self.config.write_text(self.starter, encoding="utf-8")
        self.patcher = patch.object(W, "CONFIG", self.root / "config")
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def host(self, host):
        self.config.write_text(self.starter.replace("github_host: github.com", "github_host: " + host), encoding="utf-8")


class ProviderTests(ConfigSandbox, unittest.IsolatedAsyncioTestCase):
    async def test_creator_reply_uses_public_contacts_without_model_or_affiliation(self):
        agent = C.CopilotAgent(lambda state: None)
        agent.connect = AsyncMock(return_value={"state": "ready"})
        agent.client = SimpleNamespace(create_session=AsyncMock(side_effect=AssertionError("No model needed")))
        partials = []
        reply, sources = await agent.chat(
            [{"role": "user", "content": "Who created this application?"}],
            lambda message: None, partials.append, persona="audie")
        author = json.loads((ROOT / "app" / "AUTHORS.json").read_text())["original_author"]
        self.assertIn(author["name"], reply)
        self.assertIn(f'[Website]({author["website"]})', reply)
        self.assertIn(author["email"], reply)
        self.assertNotIn("EVV2", reply)
        self.assertEqual(partials, [reply])
        self.assertEqual(sources, [])
        agent.client.create_session.assert_not_awaited()

    async def test_individual_and_enterprise_use_the_correct_sdk_provider(self):
        from copilot.rpc import AuthLoginResultDto, AuthLoginResultStatus, AuthLoginStep, AuthLoginStepKind, LoginProviderKind

        for host, provider in (("github.com", LoginProviderKind.GIT_HUB),
                               ("northstar.ghe.com", LoginProviderKind.GIT_HUB_ENTERPRISE_CLOUD)):
            with self.subTest(host=host):
                self.host(host)
                device = AuthLoginStep(kind=AuthLoginStepKind.DEVICE_CODE,
                    user_code="EXAMPLE-CODE", verification_uri=f"https://{host}/login/device")
                complete = AuthLoginStep(kind=AuthLoginStepKind.COMPLETED,
                    result=AuthLoginResultDto(status=AuthLoginResultStatus.COMPLETED))
                enterprise = host != "github.com"
                api = SimpleNamespace(begin=AsyncMock(return_value=SimpleNamespace(flow_id="test-flow",
                    step=AuthLoginStep(kind=AuthLoginStepKind.INPUT_REQUIRED) if enterprise else device)),
                    advance=AsyncMock(side_effect=[device, complete] if enterprise else [complete]), cancel=AsyncMock())
                session = SimpleNamespace(rpc=SimpleNamespace(accounts=SimpleNamespace(login=api)))
                client = SimpleNamespace(get_auth_status=AsyncMock(side_effect=[
                    SimpleNamespace(is_authenticated=False, status_message=None, host=None, login=None),
                    SimpleNamespace(is_authenticated=True, status_message=None, host=f"https://{host}", login="test-reader"),
                ]), create_session=AsyncMock(return_value=session))
                updates = []
                agent = C.CopilotAgent(updates.append)
                agent.client = client
                await agent.login()
                await agent.login_task
                self.assertEqual(api.begin.await_args.args[0].kind, provider)
                self.assertEqual(updates[-1]["state"], "ready")
                self.assertEqual(updates[-1]["account"]["host"], host)
                supplied = [call.args[0].input for call in api.advance.await_args_list]
                self.assertEqual(supplied, [f"https://{host}", None] if enterprise else [None])
                self.assertEqual(client.create_session.call_args.kwargs["tools"], {"available_tools": []})
                self.assertFalse(client.create_session.call_args.kwargs["enable_config_discovery"])
                api.cancel.assert_not_awaited()

    async def test_wrong_and_unknown_hosts_never_become_ready(self):
        for expected, actual in (("github.com", "northstar.ghe.com"),
                                 ("northstar.ghe.com", "github.com"), ("github.com", None)):
            self.host(expected)
            agent = C.CopilotAgent(lambda _: None)
            agent.client = SimpleNamespace(get_auth_status=AsyncMock(return_value=SimpleNamespace(
                is_authenticated=True, status_message=None, host=actual, login="same-reader")))
            state = await agent.connect()
            self.assertEqual(state["state"], "sign_in")
            self.assertIsNone(state["account"])
            with self.assertRaises(ValueError):
                await agent.identity()

    async def test_wrong_authorization_hosts_and_plaintext_consent_are_rejected(self):
        from copilot.rpc import AuthLoginResultDto, AuthLoginResultStatus, AuthLoginStep, AuthLoginStepKind

        for host, other in (("github.com", "northstar.ghe.com"), ("northstar.ghe.com", "github.com")):
            self.host(host)
            for step in (
                AuthLoginStep(kind=AuthLoginStepKind.DEVICE_CODE, user_code="EXAMPLE",
                              verification_uri=f"https://{other}/login/device"),
                AuthLoginStep(kind=AuthLoginStepKind.COMPLETED,
                              result=AuthLoginResultDto(status=AuthLoginResultStatus.NEEDS_PLAINTEXT_CONSENT)),
            ):
                updates = []
                api = SimpleNamespace(advance=AsyncMock(), cancel=AsyncMock())
                agent = C.CopilotAgent(updates.append)
                agent.auth_session = SimpleNamespace(rpc=SimpleNamespace(accounts=SimpleNamespace(login=api)))
                await agent._finish_login("test-flow", step, host)
                self.assertEqual(updates[-1]["state"], "error")
                api.advance.assert_not_awaited()
                api.cancel.assert_awaited_once()

    async def test_individual_login_never_answers_unexpected_input(self):
        from copilot.rpc import AuthLoginStep, AuthLoginStepKind

        api = SimpleNamespace(advance=AsyncMock(), cancel=AsyncMock())
        updates = []
        agent = C.CopilotAgent(updates.append)
        agent.auth_session = SimpleNamespace(rpc=SimpleNamespace(accounts=SimpleNamespace(login=api)))
        await agent._finish_login("test-flow", AuthLoginStep(kind=AuthLoginStepKind.INPUT_REQUIRED), "github.com")
        self.assertIn("unexpected", updates[-1]["message"])
        api.advance.assert_not_awaited()

    async def test_cancel_cleans_the_pending_flow(self):
        from copilot.rpc import AuthLoginStep, AuthLoginStepKind

        waiting = asyncio.Event()

        async def advance(*_args, **_kwargs):
            waiting.set()
            await asyncio.Event().wait()

        api = SimpleNamespace(advance=AsyncMock(side_effect=advance), cancel=AsyncMock())
        updates = []
        agent = C.CopilotAgent(updates.append)
        agent.auth_session = SimpleNamespace(rpc=SimpleNamespace(accounts=SimpleNamespace(login=api)))
        step = AuthLoginStep(kind=AuthLoginStepKind.DEVICE_CODE, user_code="EXAMPLE",
                            verification_uri="https://github.com/login/device")
        agent.login_task = asyncio.create_task(agent._finish_login("test-flow", step, "github.com"))
        await asyncio.wait_for(waiting.wait(), 2)
        await agent.cancel_login()
        api.cancel.assert_awaited_once()
        self.assertEqual(updates[-1]["state"], "sign_in")

    async def test_desktop_auth_keeps_os_credential_storage(self):
        client = SimpleNamespace(start=AsyncMock(), get_auth_status=AsyncMock(return_value=SimpleNamespace(
            is_authenticated=False, status_message=None, host=None, login=None)))
        agent = C.CopilotAgent(lambda _: None)
        with patch("copilot.CopilotClient", return_value=client) as factory:
            await agent.connect()
        self.assertEqual(factory.call_args.kwargs["mode"], "coding-agent")

    async def test_chat_and_updates_use_auto_model_unless_overridden(self):
        (self.root / "AI.md").write_text("Test instructions", encoding="utf-8")
        for configured, expected in (("", "auto"), ("chosen-model", "chosen-model")):
            for operation in ("chat", "update"):
                with self.subTest(configured=configured, operation=operation):
                    session = MagicMock()
                    session.__aenter__ = AsyncMock(return_value=session)
                    session.__aexit__ = AsyncMock(return_value=False)
                    session.send_and_wait = AsyncMock(return_value=SimpleNamespace(data=SimpleNamespace(content="Done")))
                    agent = C.CopilotAgent(lambda _: None)
                    agent.connect = AsyncMock(return_value={"state": "ready", "account": {"host": "github.com", "login": "test"}})
                    agent.client = SimpleNamespace(create_session=AsyncMock(return_value=session))
                    with patch.dict(os.environ, {"WIKI_COPILOT_MODEL": configured}):
                        if operation == "chat":
                            await agent.chat([{"role": "user", "content": "Hello"}], lambda _: None, lambda _: None)
                        else:
                            await agent.ingest(None, lambda _: None, root=self.root, instructions="Review")
                    self.assertEqual(agent.client.create_session.await_args.kwargs["model"], expected)


class HostAndSetupTests(ConfigSandbox, unittest.TestCase):
    def test_only_supported_cloud_hosts_and_exact_secure_authorization_urls_are_allowed(self):
        self.assertEqual(validate_host(" GitHub.com "), "github.com")
        self.assertEqual(validate_host("northstar.ghe.com"), "northstar.ghe.com")
        for host in ("https://github.com", "github.com/other", "github.com:443", "github.com.example.invalid",
                     "ghe.com", ".ghe.com", "northstar.ghe.com.evil.invalid", "self-hosted.example.invalid", "", None):
            with self.subTest(host=host), self.assertRaises(ValueError):
                validate_host(host)
        for url in ("http://github.com/login/device", "https://github.com.evil.invalid/login/device",
                    "https://user@github.com/login/device", "https://github.com:8443/login/device"):
            self.assertFalse(valid_auth_url(url, "github.com"))
        self.assertTrue(valid_auth_url("https://github.com/login/device", "github.com"))

    def test_hostname_setup_keeps_public_policy_and_asks_only_once(self):
        with patch("builtins.input", return_value="northstar.ghe.com"):
            launch.configure_account_host(self.root)
        self.assertEqual(configured_host(self.root), "northstar.ghe.com")
        cfg = W.load_yaml_file(self.config)["copilot"]
        self.assertTrue(cfg["enabled"])
        self.assertTrue(cfg["service_approved"])
        with patch("builtins.input", side_effect=AssertionError("Must not ask again")):
            launch.configure_account_host(self.root)
        self.assertEqual(configured_host(self.root), "northstar.ghe.com")

    def test_accounts_on_different_hosts_cannot_inherit_team_identity(self):
        store = TeamStore(self.root / "hub")
        first = store.copilot_user({"host": "github.com", "login": "same-reader"})
        self.host("northstar.ghe.com")
        other = store.copilot_user({"host": "northstar.ghe.com", "login": "same-reader"})
        self.assertNotEqual(first["id"], other["id"])
        self.assertFalse(store.matches_identity(first["id"], {"host": "northstar.ghe.com", "login": "same-reader"}))
        with self.assertRaises(AccessDenied):
            store.copilot_user({"host": "github.com", "login": "same-reader"})

    def test_changing_host_preserves_explicit_ai_disabled_settings(self):
        with patch("builtins.input", return_value=""):
            launch.configure_account_host(self.root)
        self.host("northstar.ghe.com")
        self.config.write_text(self.config.read_text(encoding="utf-8").replace("enabled: true", "enabled: false")
                               .replace("service_approved: true", "service_approved: false"), encoding="utf-8")
        with patch("builtins.input", return_value=""):
            launch.configure_account_host(self.root)
        cfg = W.load_yaml_file(self.config)["copilot"]
        self.assertEqual(cfg["github_host"], "northstar.ghe.com")
        self.assertFalse(cfg["enabled"])
        self.assertFalse(cfg["service_approved"])


class PreviewTests(unittest.TestCase):
    def test_auto_port_recovers_from_an_occupied_port_without_changing_explicit_port_behavior(self):
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            port = occupied.getsockname()[1]
            with self.assertRaises(OSError):
                preview.create_server(port)
            with preview.create_server(port, auto_port=True) as server:
                self.assertNotEqual(server.server_port, port)
                self.assertEqual(server.server_address[0], "127.0.0.1")

    def test_forbidden_ports_fall_back_but_unrelated_socket_errors_surface(self):
        server = MagicMock()
        with patch.object(preview, "ThreadingHTTPServer",
                          side_effect=[PermissionError(errno.EACCES, "Synthetic forbidden port"), server]) as factory:
            self.assertIs(preview.create_server(8787, auto_port=True), server)
            self.assertEqual(factory.call_args.args[0], ("127.0.0.1", 0))
        with patch.object(preview, "ThreadingHTTPServer",
                          side_effect=OSError(errno.EIO, "Synthetic unrelated failure")) as factory:
            with self.assertRaisesRegex(OSError, "unrelated failure"):
                preview.create_server(8787, auto_port=True)
            self.assertEqual(factory.call_count, 1)

    def test_one_click_options_build_before_opening_the_actual_bound_address(self):
        with tempfile.TemporaryDirectory() as temporary:
            site = Path(temporary)
            (site / "site-manifest.json").write_text("{}", encoding="utf-8")
            server = MagicMock()
            server.__enter__.return_value = server
            server.server_port = 50999
            server.serve_forever.side_effect = KeyboardInterrupt
            with patch.object(preview, "SITE", site), \
                    patch.object(sys, "argv", ["serve.py", "--rebuild", "--open", "--auto-port"]), \
                    patch.object(preview.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as build, \
                    patch.object(preview, "create_server", return_value=server) as bind, \
                    patch.object(preview.webbrowser, "open", return_value=True) as browser:
                def open_browser(url):
                    self.assertTrue(build.called)
                    return True
                browser.side_effect = open_browser
                preview.main()
            self.assertEqual(build.call_args.args[0],
                             [sys.executable, "-B", str(ROOT / "tools" / "build.py")])
            bind.assert_called_once_with(8787, True)
            browser.assert_called_once_with("http://127.0.0.1:50999/Constellation/")
            server.__exit__.assert_called_once()

    def test_failed_rebuild_does_not_open_or_serve_a_stale_demo(self):
        with patch.object(sys, "argv", ["serve.py", "--rebuild", "--open"]), \
                patch.object(preview.subprocess, "run",
                             return_value=SimpleNamespace(returncode=1, stdout="Synthetic build failure")), \
                patch.object(preview, "create_server") as bind, \
                patch.object(preview.webbrowser, "open") as browser, \
                patch.object(sys, "stderr", new_callable=io.StringIO) as errors:
            with self.assertRaises(SystemExit) as stopped:
                preview.main()
            self.assertEqual(stopped.exception.code, 1)
            self.assertIn("Synthetic build failure", errors.getvalue())
        bind.assert_not_called()
        browser.assert_not_called()


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="constellation-public-release-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for name in release.APP_FILES:
            self.copy("app/" + name)
        for name in ("wiki.yaml", "relations.yaml", "terminology.yaml"):
            self.copy("starter/" + name)
        for name in ("workspace.json", "portfolio.json", "showcase.js", "showcase.css", "paths.js",
                     "googlec58b502eff80df3a.html"):
            self.copy("showcase/" + name)

    def copy(self, name):
        target = self.root.joinpath(*name.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT.joinpath(*name.split("/")), target)

    def test_preview_search_metadata_and_sitemap(self):
        site = release.site_files(self.root, b"example archive")
        self.assertEqual(site["googlec58b502eff80df3a.html"].strip(),
                         b"google-site-verification: googlec58b502eff80df3a.html")
        home = site["index.html"].decode()
        url = "https://piyushwithpant.github.io/Constellation/"
        self.assertIn("<title>Constellation | Piyush Pant's Knowledge Graph Project</title>", home)
        self.assertIn('name="description" content="Explore Piyush Pant', home)
        self.assertIn('property="og:url" content="' + url + '"', home)
        self.assertIn("Piyush Pant's interactive knowledge graph and AI workspace.", home)
        self.assertIn('href="/Constellation/downloads/' + release.DOWNLOAD + '"', home)
        self.assertIn(('document.title = ' + json.dumps(release.SITE_TITLE) + ';').encode(), site["app.js"])
        structured = re.search(r'<script type="application/ld\+json">(.*?)</script>', home)
        self.assertIsNotNone(structured)
        data = json.loads(structured.group(1))
        self.assertEqual((data["@type"], data["url"], data["creator"]["name"]), ("WebSite", url, "Piyush Pant"))
        sitemap = ET.fromstring(site["sitemap.xml"])
        self.assertEqual([entry.text for entry in sitemap.findall(
            "{http://www.sitemaps.org/schemas/sitemap/0.9}url/{http://www.sitemaps.org/schemas/sitemap/0.9}loc")], [url])
        for path in ("index.html", "dashboard/index.html", "copilot/index.html", "teams/index.html"):
            self.assertEqual(site[path].decode().count('<link rel="canonical" href="' + url + '">'), 1)
        for path in ("team-hub/index.html", "graphs/personal.html", "graphs/team.html"):
            self.assertIn(b'<meta name="robots" content="noindex, follow">', site[path])
        self.assertNotIn(b'Piyush Pant\'s Knowledge Graph Project',
                         release.local_files(self.root)["tools/web/pages/index.html"])

    def test_preview_graph_credit_matches_landing_without_download(self):
        site = release.site_files(self.root, b"example archive")
        for path in ("graphs/personal.html", "graphs/team.html"):
            footer = re.search(rb'<footer class="side-foot">(.*?)</footer>', site[path])
            self.assertIsNotNone(footer)
            self.assertIn(b'Made by <strong>Piyush Pant</strong>', footer.group(1))
            self.assertIn(b'This is only a preview of the project I built at Audi.', footer.group(1))
            self.assertNotIn(b'Download', footer.group(1))
        self.assertIn(b'This is only a preview of the project I built at Audi.', site["index.html"])

    def test_used_app_state_and_current_policy_never_enter_either_build(self):
        canary = "PRIVATE_CANARY_NEVER_PUBLISH"
        for name in ("app/.local/session.json", "app/.venv/token", "app/wiki/people/private.md",
                     "app/evidence/private/text.md", "app/registry/sources.jsonl",
                     "app/raw/archive/private.txt", "app/config/wiki.yaml", "app/config/relations.yaml",
                     "app/config/terminology.yaml", "app/tools/unapproved.py", ".env"):
            path = self.root.joinpath(*name.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(canary, encoding="utf-8")
        result = release.build(self.root)
        self.assertGreater(result["site_files"], 20)
        self.assertEqual(result, release.build(self.root, verify=True))
        zip_data = (self.root / "dist" / release.DOWNLOAD).read_bytes()
        with zipfile.ZipFile(io.BytesIO(zip_data)) as archive:
            contents = b"\n".join(archive.read(name) for name in archive.namelist())
            config = W.yaml_load(archive.read(release.PREFIX + "config/wiki.yaml").decode())["copilot"]
            self.assertEqual(json.loads(archive.read(release.PREFIX + "AUTHORS.json")), release.AUTHORSHIP)
            self.assertEqual(json.loads(archive.read(release.PREFIX + "release-manifest.json"))["original_author"],
                             release.AUTHORSHIP["original_author"])
        self.assertEqual(json.loads((self.root / "site/AUTHORS.json").read_text()), release.AUTHORSHIP)
        self.assertEqual(json.loads((self.root / "site/site-manifest.json").read_text())["original_author"],
                         release.AUTHORSHIP["original_author"])
        self.assertNotIn(canary.encode(), contents)
        self.assertEqual(config, {"github_host": "github.com", "enabled": True, "service_approved": True})
        for path in (self.root / "site").rglob("*"):
            if path.is_file():
                self.assertNotIn(canary.encode(), path.read_bytes())
        self.assertEqual((self.root / "app/config/wiki.yaml").read_text(), canary)

    def test_release_checks_copilot_flags_not_an_unrelated_enabled_section(self):
        policy = self.root / "starter/wiki.yaml"
        policy.write_text(policy.read_text().replace(
            "  github_host: github.com\n  enabled: true",
            "  github_host: github.com\n  enabled: false"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Public-content"):
            release.local_files(self.root)

    def test_private_source_and_stale_or_extra_outputs_block_release(self):
        release.build(self.root)
        extra = self.root / "site" / "private.txt"
        extra.write_text("NOT_FOR_PUBLISHING", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unexpected files"):
            release.build(self.root, verify=True)
        extra.unlink()
        (self.root / "site" / "index.html").write_text("modified", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "stale or modified"):
            release.build(self.root, verify=True)
        source = self.root / "app" / "tools" / "web" / "scripts" / "theme.js"
        source.write_text("ghp_" + "X" * 36, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "credential"):
            release.build(self.root)

    def test_portfolio_has_no_resume_sources_and_bad_edges_or_citations_fail(self):
        portfolio = release.dataset(self.root, "portfolio")
        self.assertTrue(portfolio["pages"])
        self.assertEqual(portfolio["sources"], [])
        self.assertTrue(all(page.get("provenance") == "self_reported" for page in portfolio["pages"]))
        path = self.root / "showcase" / "workspace.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        bad = json.loads(json.dumps(original))
        bad["relations"][0]["target"] = "projects/missing"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Broken graph"):
            release.build(self.root)
        original["pages"][0]["source"] = "missing-source"
        path.write_text(json.dumps(original), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "uncited"):
            release.build(self.root)

    def test_dated_portfolio_relations_have_valid_past_kinds(self):
        portfolio = release.dataset(self.root, "portfolio")
        graph = release.graph_html(self.root, portfolio).decode("utf-8")
        self.assertIn('"past_kind": "worked_at"', graph)
        self.assertIn('"valid_through": "2027-02"', graph)
        self.assertIn('"basis": "self_reported"', graph)
        audi = next(edge for edge in portfolio["relations"] if edge["target"] == "organizations/audi"
                    and edge["source"] == "people/piyush-pant")
        audi["past_kind"] = "missing_kind"
        with self.assertRaisesRegex(ValueError, "past relation"):
            release.graph_html(self.root, portfolio)

    def test_portfolio_is_connected_and_not_in_download(self):
        portfolio = release.dataset(self.root, "portfolio")
        reached = {"people/piyush-pant"}
        while True:
            connected = {edge["target"] for edge in portfolio["relations"] if edge["source"] in reached}
            connected.update(edge["source"] for edge in portfolio["relations"] if edge["target"] in reached)
            if connected <= reached:
                break
            reached.update(connected)
        self.assertEqual(reached, {page["id"] for page in portfolio["pages"]})
        release.build(self.root)
        marker = b'<body data-portfolio-preview="true">'
        self.assertEqual((self.root / "site" / "graphs" / "personal.html").read_bytes().count(marker), 1)
        self.assertEqual((self.root / "site" / "graphs" / "team.html").read_bytes().count(marker), 0)
        with zipfile.ZipFile(self.root / "dist" / release.DOWNLOAD) as archive:
            self.assertEqual(archive.read(release.PREFIX + "tools/web/templates/graph.html").count(marker), 0)
            self.assertFalse(any(name.lower().endswith(".pdf") or "portfolio" in name.lower()
                                 for name in archive.namelist()))
            self.assertNotIn(b"Stealthy Emotion-Targeted", b"\n".join(
                archive.read(name) for name in archive.namelist()))

    def test_preview_routes_do_not_expose_app_or_parent_files(self):
        release.build(self.root)
        site = self.root / "site"
        self.assertEqual(preview.route("/dashboard", site), "/dashboard/index.html")
        self.assertEqual(preview.route("/team-hub/", site), "/team-hub/index.html")
        self.assertEqual(preview.route("/team-hub/api/teams/" + "a" * 32 + "/wiki/build/graph/graph.html", site), "/graphs/team.html")
        with self.assertRaises(ValueError):
            preview.route("/../../app/config/wiki.yaml", site)
        self.assertFalse((site / "app").exists())

    def test_github_pages_has_static_routes_and_project_relative_assets(self):
        release.build(self.root)
        site = self.root / "site"
        self.assertTrue((site / ".nojekyll").is_file())
        for route in ("dashboard", "pages", "settings/usage", "copilot/update", "teams"):
            page = (site / route / "index.html").read_text(encoding="utf-8")
            self.assertIn('src="/Constellation/showcase-paths.js"', page)
            self.assertIn('src="/Constellation/app.js"', page)
        self.assertIn(b"MIT License", (site / "LICENSE").read_bytes())

    def test_linked_source_directories_are_rejected_before_packaging(self):
        original = Path.lstat

        def linked(path, *args, **kwargs):
            if path == self.root / "app" / "tools":
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_reparse_tag=0xA0000003)
            return original(path, *args, **kwargs)

        with patch.object(Path, "lstat", linked), self.assertRaisesRegex(ValueError, "Linked build"):
            release.build(self.root)
        self.assertFalse((self.root / "dist").exists())

    def test_extracted_local_release_starts_empty_with_guide_and_available_port(self):
        files = release.local_files(self.root)
        with zipfile.ZipFile(io.BytesIO(release.archive_bytes(files))) as archive:
            archive.extractall(self.root / "recipient")
        home = self.root / "recipient" / "Constellation"
        code = r'''
import http.client,json,os,socket,sys,threading
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"tools"))
import launch
os.environ.update(launch.local_environment(launch.ROOT))
import webapp,wikilib as W
from services.auth_hosts import configured_host
from services.copilot_ingestion import check_policy
assert W.ROOT == Path.cwd()
assert configured_host() == "github.com"
def inspect(server):
    assert server.server_port != occupied.getsockname()[1]
    record = json.loads((W.ROOT/".local"/"ui-instance.json").read_text())
    assert record["port"] == server.server_port
    thread=threading.Thread(target=ThreadingHTTPServer.serve_forever,args=(server,),daemon=True)
    thread.start()
    try:
        for path in ("/","/graph","/guide.html","/api/pages","/app.js"):
            connection=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=10)
            connection.request("GET",path)
            response=connection.getresponse()
            body=response.read()
            connection.close()
            assert response.status == 200,(path,response.status)
            if path == "/api/pages": assert json.loads(body)["pages"] == []
    finally:
        server.shutdown();thread.join(timeout=10)
webapp.Server.serve_forever=inspect
with socket.socket() as occupied:
    occupied.bind(("127.0.0.1",0));occupied.listen()
    sys.argv=["webapp.py","--port",str(occupied.getsockname()[1]),"--auto-port"]
    webapp.main()
check_policy()
assert not (W.ROOT/".local"/"ui-instance.json").exists()
assert json.loads((W.BUILD/"graph"/"graph.json").read_text())["nodes"] == []
print("PUBLIC_LOCAL_OK")
'''
        result = subprocess.run([sys.executable, "-c", code], cwd=home, capture_output=True,
            text=True, encoding="utf-8", timeout=60, env=dict(os.environ, WIKI_ROOT=str(self.root / "do-not-use"), PYTHONIOENCODING="utf-8"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PUBLIC_LOCAL_OK", result.stdout)
        self.assertFalse((self.root / "do-not-use").exists())


if __name__ == "__main__":
    unittest.main()
