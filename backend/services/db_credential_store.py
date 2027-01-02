"""Local encrypted database connection profile store inside Lytrize's app data dir.

Design constraints:
- ZERO OS keyring / KDE KWallet / GNOME Keyring / Windows Credential Manager dependency.
- Profiles live in ``<lytrize_system_dir>/db/credentials.enc`` alongside ``.key`` (mode 0600 on POSIX).
- Uses AES-256-GCM when ``cryptography`` is available, with an authenticated
  SHA-256-CTR + HMAC-SHA256 fallback so minimal Python 3.11+ installs work cleanly.
- Never included in ``.lybackup`` session exports.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import pathlib
import secrets
import tempfile
import threading
from typing import Any, Optional

from services.cloud_connectors.auth_store import get_lytrize_system_dir

log = logging.getLogger(__name__)

_DB_CRED_LOCK = threading.RLock()
_SENSITIVE_FIELD_KEYS = frozenset({
    "password", "token", "access_token", "secret", "private_key", "passphrase", "uri",
    "credentials_path", "keyfile", "api_key", "pat", "client_secret",
})


def _db_dir() -> pathlib.Path:
    """Return ``<lytrize_system_dir>/db`` with owner-only permissions on POSIX."""
    d = get_lytrize_system_dir() / "db"
    d.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
    return d


def credentials_path() -> pathlib.Path:
    """Return the path to the local encrypted database credentials file."""
    return _db_dir() / "credentials.enc"


def _key_path() -> pathlib.Path:
    return _db_dir() / ".key"


def _dpapi_protect(data: bytes) -> Optional[bytes]:
    """Wrap *data* with Windows DPAPI CryptProtectData when running on Windows."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        in_buf = ctypes.create_string_buffer(data, len(data))
        in_blob = DATA_BLOB(len(data), in_buf)
        out_blob = DATA_BLOB()
        if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        ):
            return None
        try:
            return b"DPAPI:" + ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _dpapi_unprotect(blob: bytes) -> Optional[bytes]:
    if os.name != "nt" or not blob.startswith(b"DPAPI:"):
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        raw = blob[6:]
        in_buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = DATA_BLOB(len(raw), in_buf)
        out_blob = DATA_BLOB()
        if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        ):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _load_or_create_key() -> bytes:
    kp = _key_path()
    if kp.is_file():
        raw = kp.read_bytes()
        if raw.startswith(b"DPAPI:"):
            unwrapped = _dpapi_unprotect(raw)
            if unwrapped and len(unwrapped) == 32:
                return unwrapped
        if len(raw) == 32:
            return raw
    key = secrets.token_bytes(32)
    stored = _dpapi_protect(key) or key
    tmp_fd, tmp_name = tempfile.mkstemp(dir=str(kp.parent), prefix=".key.")
    try:
        with os.fdopen(tmp_fd, "wb") as fh:
            fh.write(stored)
        if os.name == "posix":
            try:
                os.chmod(tmp_name, 0o600)
            except OSError:
                pass
        os.replace(tmp_name, kp)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return key


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def _encrypt(plaintext: bytes, key: bytes) -> bytes:
    nonce = secrets.token_bytes(12)
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        ct = AESGCM(key).encrypt(nonce, plaintext, b"lytrize-db-creds-v1")
        payload = {"v": 1, "alg": "aes256gcm", "n": base64.b64encode(nonce).decode("ascii"),
                   "c": base64.b64encode(ct).decode("ascii")}
        return json.dumps(payload, separators=(",", ":")).encode("utf-8")
    except Exception:
        enc_key = hmac.new(key, b"lytrize-db-creds-enc-v2", hashlib.sha256).digest()
        mac_key = hmac.new(key, b"lytrize-db-creds-mac-v2", hashlib.sha256).digest()
        stream = _keystream(enc_key, nonce, len(plaintext))
        ct = bytes(a ^ b for a, b in zip(plaintext, stream))
        mac = hmac.new(mac_key, b"lytrize-db-creds-v2" + nonce + ct, hashlib.sha256).digest()
        payload = {"v": 2, "alg": "sha256ctr-hmac-v2", "n": base64.b64encode(nonce).decode("ascii"),
                   "c": base64.b64encode(ct).decode("ascii"), "m": base64.b64encode(mac).decode("ascii")}
        return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _decrypt(blob: bytes, key: bytes) -> bytes:
    payload = json.loads(blob.decode("utf-8"))
    alg = str(payload.get("alg", ""))
    nonce = base64.b64decode(payload["n"])
    ct = base64.b64decode(payload["c"])
    if alg == "aes256gcm":
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        return AESGCM(key).decrypt(nonce, ct, b"lytrize-db-creds-v1")
    if alg == "sha256ctr-hmac-v2":
        enc_key = hmac.new(key, b"lytrize-db-creds-enc-v2", hashlib.sha256).digest()
        mac_key = hmac.new(key, b"lytrize-db-creds-mac-v2", hashlib.sha256).digest()
        expected = hmac.new(mac_key, b"lytrize-db-creds-v2" + nonce + ct, hashlib.sha256).digest()
        got = base64.b64decode(payload["m"])
        if not hmac.compare_digest(expected, got):
            raise ValueError("Database credential store integrity check failed.")
        stream = _keystream(enc_key, nonce, len(ct))
        return bytes(a ^ b for a, b in zip(ct, stream))
    if alg == "sha256ctr-hmac":
        expected = hmac.new(key, b"lytrize-db-creds-v1" + nonce + ct, hashlib.sha256).digest()
        got = base64.b64decode(payload["m"])
        if not hmac.compare_digest(expected, got):
            raise ValueError("Database credential store integrity check failed.")
        stream = _keystream(key, nonce, len(ct))
        return bytes(a ^ b for a, b in zip(ct, stream))
    raise ValueError(f"Unsupported credential encryption algorithm: {alg!r}")


def _read_all() -> dict[str, dict[str, Any]]:
    path = credentials_path()
    if not path.is_file():
        return {}
    key = _load_or_create_key()
    try:
        raw = _decrypt(path.read_bytes(), key)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        log.warning("Could not read local DB credential store (%s); starting empty.", exc)
        return {}


def _write_all(data: dict[str, dict[str, Any]]) -> None:
    path = credentials_path()
    key = _load_or_create_key()
    blob = _encrypt(json.dumps(data, sort_keys=True).encode("utf-8"), key)
    tmp_fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".creds.")
    try:
        with os.fdopen(tmp_fd, "wb") as fh:
            fh.write(blob)
        if os.name == "posix":
            try:
                os.chmod(tmp_name, 0o600)
            except OSError:
                pass
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save_profile(name: str, kind: str, fields: dict[str, Any]) -> dict[str, Any]:
    """Save or overwrite a named encrypted database connection profile."""
    clean_name = str(name or "").strip()
    clean_kind = str(kind or "").strip().lower()
    if not clean_name:
        raise ValueError("Profile name cannot be empty.")
    if not clean_kind:
        raise ValueError("Connector kind cannot be empty.")
    record = {
        "name": clean_name,
        "kind": clean_kind,
        "fields": dict(fields or {}),
    }
    with _DB_CRED_LOCK:
        all_profiles = _read_all()
        all_profiles[clean_name] = record
        _write_all(all_profiles)
    return record


def load_profile(name: str) -> Optional[dict[str, Any]]:
    """Return a saved connection profile by name, or None if not found."""
    clean_name = str(name or "").strip()
    if not clean_name:
        return None
    with _DB_CRED_LOCK:
        rec = _read_all().get(clean_name)
        return dict(rec) if isinstance(rec, dict) else None


def list_profiles(kind: Optional[str] = None) -> list[dict[str, Any]]:
    """List saved profiles (redacted summaries safe for UI dropdowns/logs)."""
    want_kind = str(kind or "").strip().lower()
    with _DB_CRED_LOCK:
        all_profiles = _read_all()
    out: list[dict[str, Any]] = []
    for name in sorted(all_profiles.keys(), key=str.lower):
        rec = all_profiles[name]
        if not isinstance(rec, dict):
            continue
        rec_kind = str(rec.get("kind", "")).lower()
        if want_kind and rec_kind != want_kind:
            continue
        def _redact_obj(obj: Any) -> Any:
            if isinstance(obj, dict):
                return {
                    k: ("***" if str(k).lower() in _SENSITIVE_FIELD_KEYS and v else _redact_obj(v))
                    for k, v in obj.items()
                }
            if isinstance(obj, list):
                return [_redact_obj(v) for v in obj]
            return obj

        fields = rec.get("fields") or {}
        safe_fields = _redact_obj(fields)
        out.append({"name": name, "kind": rec_kind, "fields": safe_fields})
    return out


def delete_profile(name: str) -> bool:
    """Delete a saved connection profile by name. Returns True if removed."""
    clean_name = str(name or "").strip()
    if not clean_name:
        return False
    with _DB_CRED_LOCK:
        all_profiles = _read_all()
        if clean_name not in all_profiles:
            return False
        del all_profiles[clean_name]
        _write_all(all_profiles)
    return True
