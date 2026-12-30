from unittest.mock import patch

import requests

from app.routers import github


class MockResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_github_contributor_proxy_paginates_and_caches(monkeypatch):
    github._cache.clear()
    page_one = [
        {"login": f"contributor-{index}", "avatar_url": f"https://avatars/{index}"}
        for index in range(100)
    ]
    page_two = [{"login": "future-contributor", "avatar_url": "https://avatars/101"}]

    responses = iter(
        [
            MockResponse(200, page_one),
            MockResponse(200, page_two),
        ]
    )

    with patch.object(
        requests, "get", side_effect=lambda *args, **kwargs: next(responses)
    ):
        first = github.get_contributors()
        second = github.get_contributors()

    assert len(first) == 101
    assert second == first
    assert first[-1]["login"] == "future-contributor"
