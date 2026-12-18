from __future__ import annotations

import hashlib
import hmac
import time


class SignatureError(ValueError):
    """Raised when webhook cryptographic signature or replay window check fails."""


def _check_replay_window(timestamp: int, *, max_skew_sec: int, now: int | None = None) -> None:
    current = int(time.time()) if now is None else now
    if abs(current - timestamp) > max_skew_sec:
        raise SignatureError(
            f"Webhook timestamp outside replay window ({abs(current - timestamp)}s > {max_skew_sec}s)."
        )


def sign_feishu_webhook(timestamp: int, nonce: str, raw_body: bytes, secret: str) -> str:
    """Compute Feishu/Lark HMAC-SHA256 webhook signature over timestamp + nonce + body."""
    prefix = f"{timestamp}{nonce}".encode() + raw_body
    return hmac.new(secret.encode("utf-8"), prefix, hashlib.sha256).hexdigest()


def verify_feishu_webhook(
    *,
    timestamp: int,
    nonce: str,
    raw_body: bytes,
    signature: str,
    secret: str,
    max_skew_sec: int = 300,
    now: int | None = None,
) -> None:
    """Verify Feishu webhook replay timestamp and constant-time HMAC-SHA256 signature."""
    if not secret:
        raise SignatureError("Feishu signing secret is not configured.")
    _check_replay_window(timestamp, max_skew_sec=max_skew_sec, now=now)
    expected = sign_feishu_webhook(timestamp, nonce, raw_body, secret)
    if not hmac.compare_digest(expected, signature.strip().lower()):
        raise SignatureError("Invalid Feishu HMAC-SHA256 webhook signature.")


def sign_wecom_callback(token: str, timestamp: int, nonce: str, payload: str = "") -> str:
    """Compute WeCom callback SHA1 signature over lexicographically sorted parameters."""
    parts = sorted([token, str(timestamp), nonce, payload])
    joined = "".join(parts).encode("utf-8")
    return hashlib.sha1(joined).hexdigest()


def verify_wecom_callback(
    *,
    token: str,
    timestamp: int,
    nonce: str,
    signature: str,
    payload: str = "",
    max_skew_sec: int = 300,
    now: int | None = None,
) -> None:
    """Verify WeCom callback replay window and constant-time SHA1 signature."""
    if not token:
        raise SignatureError("WeCom callback token is not configured.")
    _check_replay_window(timestamp, max_skew_sec=max_skew_sec, now=now)
    expected = sign_wecom_callback(token, timestamp, nonce, payload)
    if not hmac.compare_digest(expected, signature.strip().lower()):
        raise SignatureError("Invalid WeCom SHA1 callback signature.")
