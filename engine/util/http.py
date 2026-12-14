"""Tiny JSON-over-HTTP client on urllib. Local services only; no proxies for 127.0.0.1."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from typing import Any

from engine.errors import HttpError, ServiceUnavailable

# Local services must never go through a system proxy.
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _is_local(url: str) -> bool:
    host = urllib.request.urlparse(url).hostname or ""
    return host in ("127.0.0.1", "localhost", "::1")


def request_json(
    method: str,
    url: str,
    body: Any | None = None,
    *,
    timeout: float = 10.0,
    headers: dict | None = None,
) -> Any:
    """Send a request and decode a JSON response. Raises ServiceUnavailable / HttpError."""
    data = None
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=hdrs)
    opener = _NO_PROXY_OPENER if _is_local(url) else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:2000]
        try:
            payload = json.loads(text)
        except ValueError:
            payload = text
        raise HttpError(f"{method} {url} -> HTTP {e.code}", details={"status": e.code, "body": payload}) from None
    except (urllib.error.URLError, ConnectionError, socket.timeout, TimeoutError) as e:
        reason = getattr(e, "reason", e)
        raise ServiceUnavailable(f"{method} {url} failed: {reason}", details={"url": url}) from None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise HttpError(f"{method} {url} returned non-JSON", details={"body": raw[:500].decode("utf-8", "replace")}) from None


def get_json(url: str, **kw) -> Any:
    return request_json("GET", url, **kw)


def post_json(url: str, body: Any | None = None, **kw) -> Any:
    return request_json("POST", url, body if body is not None else {}, **kw)


def port_open(host: str, port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def free_port(start: int, end: int, host: str = "127.0.0.1") -> int | None:
    for p in range(start, end + 1):
        if not port_open(host, p, 0.15):
            return p
    return None
