"""Stdlib-only password hashing, reversible password reveal, and signed tokens.

Waiter passwords are verified against a PBKDF2 hash. Because the cashier must be
able to *view* a waiter's password in Réglages (gated by the cashier code), a
copy is also stored encrypted with a key derived from CAFE_SECRET_KEY
(HMAC-SHA256 keystream + authentication tag). It is never stored in plaintext.
"""
import base64
import hashlib
import hmac
import json
import os
import time

from .config import SECRET_KEY, TOKEN_TTL_SECONDS

_ITERATIONS = 200_000


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${_b64e(salt)}${_b64e(dk)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, iterations, salt, expected = stored.split("$")
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), _b64d(salt), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(_b64e(dk), expected)


def _keystream(nonce: bytes, length: int) -> bytes:
    out, counter = b"", 0
    while len(out) < length:
        out += hmac.new(
            SECRET_KEY.encode(), nonce + counter.to_bytes(4, "big"), hashlib.sha256
        ).digest()
        counter += 1
    return out[:length]


def encrypt_secret(plaintext: str) -> str:
    nonce = os.urandom(16)
    data = plaintext.encode()
    cipher = bytes(a ^ b for a, b in zip(data, _keystream(nonce, len(data))))
    tag = hmac.new(SECRET_KEY.encode(), nonce + cipher, hashlib.sha256).digest()
    return ".".join(_b64e(part) for part in (nonce, tag, cipher))


def decrypt_secret(stored: str | None) -> str | None:
    if not stored:
        return None
    try:
        nonce, tag, cipher = (_b64d(part) for part in stored.split("."))
    except (ValueError, TypeError):
        return None
    expected = hmac.new(SECRET_KEY.encode(), nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        return None
    plain = bytes(a ^ b for a, b in zip(cipher, _keystream(nonce, len(cipher))))
    return plain.decode()


def create_token(subject: str, role: str, extra: dict | None = None) -> str:
    payload = {"sub": subject, "role": role, "exp": int(time.time()) + TOKEN_TTL_SECONDS}
    if extra:
        payload.update(extra)
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64e(sig)}"


def decode_token(token: str) -> dict | None:
    try:
        body, sig = token.split(".")
    except ValueError:
        return None
    expected = hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(_b64e(expected), sig):
        return None
    try:
        payload = json.loads(_b64d(body))
    except (ValueError, TypeError):
        return None
    if payload.get("exp", 0) < time.time():
        return None
    return payload
