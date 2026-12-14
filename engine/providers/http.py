"""HTTP for the model providers (Civitai, Hugging Face): JSON GETs with a user agent, optional bearer key,
friendly errors, and nothing secret in messages. Responses are untrusted input: callers validate every field."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from engine import __version__
from engine.errors import ProviderError
from engine.util import credentials

UA = f"Wumin/{__version__} (+local desktop app)"
NAMES = {"civitai": "Civitai", "huggingface": "Hugging Face"}
MAX_JSON = 16 * 1024 * 1024


def auth_headers(provider: str) -> dict:
    try:
        key = credentials.get(provider)
    except credentials.CredentialError:
        key = None
    return {"Authorization": f"Bearer {key}"} if key else {}


def get_json(provider: str, url: str, *, params: dict | None = None, timeout: float = 20.0, auth: bool = True,
             opener=None):
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(
            {k: v for k, v in params.items() if v not in (None, "", [])}, doseq=True)
    headers = {"User-Agent": UA, "Accept": "application/json", **(auth_headers(provider) if auth else {})}
    req = urllib.request.Request(url, headers=headers)
    name = NAMES.get(provider, provider)
    try:
        with (opener or urllib.request.build_opener()).open(req, timeout=timeout) as r:
            raw = r.read(MAX_JSON + 1)
    except urllib.error.HTTPError as e:
        body = e.read(4000).decode("utf-8", "replace")
        raise http_error(provider, e.code, body, dict(e.headers or {}), has_key=bool(headers.get("Authorization"))) from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
        raise ProviderError(f"Couldn't reach {name}. Check your internet connection and try again.",
                            details={"provider": provider, "reason": "unavailable",
                                     "error": credentials.scrub(str(getattr(e, "reason", e)))}) from None
    if len(raw) > MAX_JSON:
        raise ProviderError(f"{name} sent an unexpectedly large answer.", details={"provider": provider, "reason": "bad_response"})
    try:
        return json.loads(raw or b"null")
    except ValueError:
        raise ProviderError(f"{name} sent an answer Wumin couldn't read.", details={"provider": provider, "reason": "bad_response"}) from None


def http_error(provider: str, status: int, body: str, headers: dict, *, has_key: bool, what: str = "") -> ProviderError:
    name = NAMES.get(provider, provider)
    h = {k.lower(): v for k, v in headers.items()}
    msg_body = body[:300]
    try:
        j = json.loads(body)
        msg_body = str(j.get("message") or j.get("error") or msg_body)[:300]
    except (ValueError, AttributeError):
        pass
    det = {"provider": provider, "status": status, "provider_message": credentials.scrub(msg_body)}
    if h.get("x-error-code") == "GatedRepo":
        return ProviderError(f"This Hugging Face model is gated: its authors require you to accept their terms on the "
                             f"model's page{' with the account that owns your token' if has_key else ' and add a Hugging Face token in Settings'}.",
                             details={**det, "reason": "gated"})
    if status == 429:
        wait = h.get("retry-after")
        return ProviderError(f"{name} is limiting requests right now. Wait {wait + ' seconds' if wait and wait.isdigit() else 'a minute'} and try again.",
                             details={**det, "reason": "rate_limited", "retry_after": wait})
    if status in (401, 403):
        if provider == "civitai" and "logged in" in msg_body.lower():
            return ProviderError("The creator of this model only allows downloads by signed-in Civitai users. "
                                 + ("Your Civitai key was refused; check it in Settings." if has_key else
                                    "Add your Civitai API key in Settings to download it."),
                                 details={**det, "reason": "auth_failed" if has_key else "auth_required"})
        if provider == "huggingface" and not has_key and status == 401:
            return ProviderError(f"Hugging Face didn't find {what or 'that model'}. It may not exist, or it may be "
                                 "private (a private model needs a token in Settings).",
                                 details={**det, "reason": "not_found"})
        return ProviderError(f"{name} refused the request{' with your key; check it in Settings' if has_key else ''}.",
                             details={**det, "reason": "auth_failed" if has_key else "auth_required"})
    if status == 404:
        return ProviderError(f"{name} doesn't have {what or 'that item'} (it may have been removed).",
                             details={**det, "reason": "not_found"})
    if status >= 500:
        return ProviderError(f"{name} is having problems right now (error {status}). Try again later.",
                             details={**det, "reason": "unavailable"})
    return ProviderError(f"{name} answered with error {status}.", details={**det, "reason": "bad_response"})
