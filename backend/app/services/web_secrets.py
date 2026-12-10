"""Enkripsi rahasia Web Saya (token Cloudflare Tunnel, variabel lingkungan).

Kunci Fernet tersendiri (bukan SECRET_KEY login) di WEB_SECRETS_KEY_FILE, dibuat
otomatis sekali (izin 600). Kunci hilang = rahasia lama tak terbaca; pemilik cukup
menempel ulang token/env (web tidak rusak, hanya perlu diisi lagi).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

_fernet: Fernet | None = None


def _key_path() -> Path:
    return Path(os.path.expanduser(settings.WEB_SECRETS_KEY_FILE))


def _get() -> Fernet:
    global _fernet
    if _fernet is not None:
        return _fernet
    path = _key_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, Fernet.generate_key())
        finally:
            os.close(fd)
    _fernet = Fernet(path.read_bytes().strip())
    return _fernet


def reset_cache() -> None:
    global _fernet
    _fernet = None


def encrypt(text: str) -> str:
    if not text:
        return ""
    return _get().encrypt(text.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    """'' bila kosong ATAU tak bisa dibaca (kunci berganti) — pemanggil anggap belum diisi."""
    if not token:
        return ""
    try:
        return _get().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def encrypt_env(env: dict[str, str]) -> str:
    return encrypt(json.dumps(env, ensure_ascii=False, sort_keys=True)) if env else ""


def decrypt_env(token: str) -> dict[str, str]:
    raw = decrypt(token)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
