"""API keys for Civitai and Hugging Face, kept out of every file Wumin writes.

On Windows the keys live in the Windows Credential Manager (the same store browsers and Git use), as generic
credentials named "Wumin/<provider>", readable only by the signed-in Windows user. This uses advapi32 through
ctypes, so no extra package is needed.

Elsewhere (the cloud test machine) a file in the user's config directory with owner-only permissions stands in.
It is never used on Windows.

Keys are never logged, never returned by the API (only whether one is set and its last 4 characters), and are
removed from any error text that could contain them (scrub()).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROVIDERS = ("civitai", "huggingface")
TARGET = "Wumin/{}"


class CredentialError(Exception):
    pass


# ---- Windows Credential Manager ----------------------------------------------------------------------------
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2
    ERROR_NOT_FOUND = 1168

    class _CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _adv.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
    _adv.CredWriteW.restype = wintypes.BOOL
    _adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
    _adv.CredReadW.restype = wintypes.BOOL
    _adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _adv.CredDeleteW.restype = wintypes.BOOL
    _adv.CredFree.argtypes = [ctypes.c_void_p]

    def _win_set(target: str, secret: str) -> None:
        blob = secret.encode("utf-16-le")
        buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        c = _CREDENTIAL(Type=CRED_TYPE_GENERIC, TargetName=target, CredentialBlobSize=len(blob),
                        CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)),
                        Persist=CRED_PERSIST_LOCAL_MACHINE, UserName="wumin", Comment="Wumin API key")
        if not _adv.CredWriteW(ctypes.byref(c), 0):
            raise CredentialError(f"Windows refused to store the key (error {ctypes.get_last_error()}).")

    def _win_get(target: str) -> str | None:
        p = ctypes.POINTER(_CREDENTIAL)()
        if not _adv.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
            if ctypes.get_last_error() == ERROR_NOT_FOUND:
                return None
            raise CredentialError(f"Windows couldn't read the stored key (error {ctypes.get_last_error()}).")
        try:
            n = p.contents.CredentialBlobSize
            return bytes(p.contents.CredentialBlob[:n]).decode("utf-16-le") if n else ""
        finally:
            _adv.CredFree(p)

    def _win_delete(target: str) -> None:
        if not _adv.CredDeleteW(target, CRED_TYPE_GENERIC, 0) and ctypes.get_last_error() != ERROR_NOT_FOUND:
            raise CredentialError(f"Windows couldn't remove the key (error {ctypes.get_last_error()}).")


# ---- file stand-in (non-Windows only) ------------------------------------------------------------------------
def _file_path() -> Path:
    from engine.paths import config_dir  # noqa: PLC0415
    return Path(os.environ.get("WUMIN_CREDENTIALS_FILE") or (config_dir() / ".credentials.json"))


def _file_load() -> dict:
    try:
        return json.loads(_file_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _file_save(d: dict) -> None:
    p = _file_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, p)


# ---- public ----------------------------------------------------------------------------------------------
def _check(provider: str) -> str:
    if provider not in PROVIDERS:
        raise CredentialError(f"Unknown provider '{provider}'.")
    return TARGET.format(provider)


def _use_windows() -> bool:
    # WUMIN_CREDENTIALS_FILE forces the file store (tests): a test must never touch the real Credential Manager.
    return sys.platform == "win32" and not os.environ.get("WUMIN_CREDENTIALS_FILE") and not os.environ.get("LIS_TESTING")


def backend() -> str:
    return "windows_credential_manager" if _use_windows() else "file_owner_only"


def get(provider: str) -> str | None:
    target = _check(provider)
    if _use_windows():
        v = _win_get(target)
    else:
        v = _file_load().get(target)
    return v or None


def set(provider: str, secret: str) -> None:  # noqa: A001 - mirrors get/delete
    target = _check(provider)
    secret = (secret or "").strip()
    if not secret:
        return delete(provider)
    if len(secret) > 512 or any(c.isspace() for c in secret):
        raise CredentialError("That doesn't look like an API key.")
    if _use_windows():
        _win_set(target, secret)
    else:
        d = _file_load()
        d[target] = secret
        _file_save(d)


def delete(provider: str) -> None:
    target = _check(provider)
    if _use_windows():
        _win_delete(target)
    else:
        d = _file_load()
        if d.pop(target, None) is not None:
            _file_save(d)


def status() -> dict:
    """What the UI may know: whether a key is stored and its last 4 characters. Never the key."""
    out = {"backend": backend()}
    for p in PROVIDERS:
        try:
            v = get(p)
            out[p] = {"set": bool(v), "hint": ("…" + v[-4:]) if v and len(v) >= 8 else None}
        except CredentialError as e:
            out[p] = {"set": False, "hint": None, "error": str(e)}
    return out


def scrub(text: str) -> str:
    """Remove stored keys (and ?token=… query values) from text before it is logged or shown."""
    import re  # noqa: PLC0415
    if not text:
        return text
    text = re.sub(r"([?&](token|api_key|key)=)[^&\s\"']+", r"\1•••", text)
    for p in PROVIDERS:
        try:
            v = get(p)
        except CredentialError:
            v = None
        if v and len(v) >= 6:
            text = text.replace(v, "•••")
    return text
