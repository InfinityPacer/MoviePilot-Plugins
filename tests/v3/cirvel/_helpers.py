"""
Cirvel 刷新与订阅补集单测共用的轻量 HTTP 替身与时钟。
"""

from __future__ import annotations

import json
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import requests
from requests.adapters import BaseAdapter

from app.plugins.cirvel.client import CirvelHttpClient


class FakePlexAdapter(BaseAdapter):
    def __init__(self, handler: Callable[..., tuple[int, Any]], *, include_headers: bool = False) -> None:
        super().__init__()
        self._handler = handler
        self._include_headers = include_headers
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        parts = urlsplit(request.url or "")
        query = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(parts.query).items()}
        self.calls.append((parts.hostname or "", parts.path, query))
        if self._include_headers:
            status, body = self._handler(parts.hostname or "", parts.path, dict(request.headers), query)
        else:
            status, body = self._handler(parts.hostname or "", parts.path, query)
        resp = requests.Response()
        resp.status_code = status
        resp.url = request.url or ""
        resp._content = (
            json.dumps(body, ensure_ascii=False).encode("utf-8")
            if isinstance(body, (dict, list))
            else str(body).encode("utf-8")
        )
        return resp

    def close(self) -> None:
        pass


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_test_client(
    handler: Callable[..., tuple[int, Any]],
    *,
    include_headers: bool = False,
) -> tuple[CirvelHttpClient, FakePlexAdapter]:
    adapter = FakePlexAdapter(handler, include_headers=include_headers)

    def factory() -> requests.Session:
        session = requests.Session()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    return CirvelHttpClient(session_factory=factory), adapter
