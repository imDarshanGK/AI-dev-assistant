"""Public GitHub contributor data with server-side caching."""

from __future__ import annotations

import os
import shutil
import subprocess
import time

import requests
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/github", tags=["GitHub"])

REPOSITORY = "imDarshanGK/AI-dev-assistant"
API_ROOT = "https://api.github.com"
CACHE_TTL_SECONDS = 300
_cache: dict[str, object] = {}


def _github_token() -> str:
    token = (
        os.getenv("GITHUB_TOKEN")
        or os.getenv("GH_TOKEN")
        or os.getenv("GITHUB_PAT")
        or ""
    ).strip()
    if token:
        return token

    gh = shutil.which("gh")
    if not gh:
        return ""
    try:
        result = subprocess.run(
            [gh, "auth", "token"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _fetch_contributors() -> list[dict[str, object]]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "QyverixAI",
    }
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    contributors: list[dict[str, object]] = []
    seen: set[str] = set()
    for page in range(1, 101):
        response = requests.get(
            f"{API_ROOT}/repos/{REPOSITORY}/contributors",
            params={"per_page": 100, "page": page, "anon": "false"},
            headers=headers,
            timeout=15,
        )
        if response.status_code == 403:
            raise HTTPException(
                status_code=503,
                detail="GitHub contributor data is temporarily rate-limited.",
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"GitHub returned HTTP {response.status_code}.",
            )
        payload = response.json()
        if not isinstance(payload, list):
            raise HTTPException(
                status_code=502,
                detail="GitHub returned an invalid contributor response.",
            )

        for person in payload:
            if not isinstance(person, dict):
                continue
            login = person.get("login")
            if isinstance(login, str) and login and login not in seen:
                seen.add(login)
                contributors.append(
                    {
                        "login": login,
                        "avatar_url": person.get("avatar_url"),
                    }
                )

        if len(payload) < 100:
            break

    return contributors


@router.get("/contributors")
def get_contributors() -> list[dict[str, object]]:
    now = time.monotonic()
    saved_at = _cache.get("saved_at")
    cached = _cache.get("contributors")
    if (
        isinstance(saved_at, (int, float))
        and now - saved_at < CACHE_TTL_SECONDS
        and isinstance(cached, list)
    ):
        return cached

    contributors = _fetch_contributors()
    _cache["saved_at"] = now
    _cache["contributors"] = contributors
    return contributors
