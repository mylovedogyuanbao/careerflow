"""密码哈希、登录令牌、授权码加密（02 §2.3.9）。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, s, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(s), n=2 ** 14, r=8, p=1)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:
        return False


def new_token() -> tuple[str, str]:
    """返回 (发给 App 的令牌, 存库的摘要)。"""
    t = secrets.token_urlsafe(32)
    return t, token_digest(t)


def token_digest(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def _key() -> bytes:
    f = config.KEY_FILE
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(AESGCM.generate_key(bit_length=256))
        os.chmod(f, 0o600)
    return f.read_bytes()


def encrypt(plain: str) -> str:
    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, plain.encode(), None)
    return base64.b64encode(nonce + ct).decode()


def decrypt(blob: str) -> str:
    raw = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], None).decode()
