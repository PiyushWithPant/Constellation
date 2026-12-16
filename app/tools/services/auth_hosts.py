"""Supported Copilot cloud providers; no arbitrary authentication destinations."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

import wikilib as W


def validate_host(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Use github.com or your organization's enterprise-cloud hostname ending in .ghe.com.")
    host = value.strip().lower()
    if host != "github.com" and not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.ghe\.com", host):
        raise ValueError("Use github.com or a bare enterprise-cloud hostname such as organization.ghe.com; no URL, port or path.")
    return host


def configured_host(root: Path | None = None) -> str:
    config = W.load_yaml_file((root / "config" if root else W.CONFIG) / "wiki.yaml")
    if not isinstance(config, dict) or not isinstance(config.get("copilot", {}), dict):
        raise ValueError("config/wiki.yaml must contain a Copilot settings mapping.")
    return validate_host((config.get("copilot") or {}).get("github_host", "github.com"))


def valid_auth_url(value: str, host: str) -> bool:
    url = urlparse(value)
    return (url.scheme == "https" and url.hostname == host and url.port in (None, 443)
            and url.username is None and url.password is None)
