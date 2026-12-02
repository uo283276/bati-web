"""
Useful links service.

Purpose
-------
Store the external links shown on the home page (Ensembl, BLAST, ...) and
the ones users add, in ``PROJECTS_DIR/useful_links.json``.

Why this file exists
--------------------
It is small app-level configuration that must survive restarts and live
with the project files (so it is in the same Docker volume).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from ..settings import get_settings


@dataclass(frozen=True)
class UsefulLink:
    """A nickname and URL shown on the home page."""
    nickname: str
    url: str


def _links_path() -> str:
    """Links are app data, so they live in the fixed projects-info folder."""
    return os.path.join(get_settings().projects_dir, "useful_links.json")


def _legacy_links_path() -> str:
    """Older versions wrote links into WORKSPACE_DIR (the user's browse root)."""
    return os.path.join(get_settings().workspace_dir, "useful_links.json")


def list_useful_links() -> list[UsefulLink]:
    """Default links followed by the user's, from ``useful_links.json``."""
    path = _links_path()
    if not os.path.exists(path):
        path = _legacy_links_path()
    if not os.path.exists(path):
        return []

    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    if not isinstance(raw, list):
        return []

    links: list[UsefulLink] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        nickname = str(item.get("nickname", "")).strip()
        url = str(item.get("url", "")).strip()
        if nickname and url:
            links.append(UsefulLink(nickname=nickname, url=url))
    return links


def add_useful_link(nickname: str, url: str) -> UsefulLink:
    """Validate and store a new link (ValueError for bad or duplicate input)."""
    link = UsefulLink(nickname=_clean_nickname(nickname), url=_clean_url(url))
    links = list_useful_links()

    if any(existing.nickname.lower() == link.nickname.lower() for existing in links):
        raise ValueError("A useful link with that nickname already exists.")

    links.append(link)
    _write_links(links)
    return link


def _clean_nickname(nickname: str) -> str:
    value = (nickname or "").strip()
    if not value:
        raise ValueError("Link nickname is required.")
    if len(value) > 60:
        raise ValueError("Link nickname must be 60 characters or fewer.")
    return value


def _clean_url(url: str) -> str:
    value = (url or "").strip()
    if not value:
        raise ValueError("Link URL is required.")

    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Link URL must start with http:// or https://.")

    return value


def _write_links(links: list[UsefulLink]) -> None:
    path = _links_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload: list[dict[str, Any]] = [{"nickname": link.nickname, "url": link.url} for link in links]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
        fh.write("\n")
