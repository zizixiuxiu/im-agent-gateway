from __future__ import annotations

import pytest

from imgw.security.dedup import DeduplicationStore
from imgw.security.ratelimit import SlidingWindowRateLimiter
from imgw.security.signature import (
    SignatureError,
    sign_feishu_webhook,
    sign_wecom_callback,
    verify_feishu_webhook,
    verify_wecom_callback,
)


def test_feishu_and_wecom_signatures_and_replay_guard() -> None:
    now = 1_700_000_000
    body = b'{"event":{"message":{"text":"hello"}}}'
    sig = sign_feishu_webhook(now, "nonce123", body, "secret-key")
    verify_feishu_webhook(
        timestamp=now,
        nonce="nonce123",
        raw_body=body,
        signature=sig,
        secret="secret-key",
        now=now + 10,
    )

    with pytest.raises(SignatureError):
        verify_feishu_webhook(
            timestamp=now - 600,
            nonce="nonce123",
            raw_body=body,
            signature=sig,
            secret="secret-key",
            now=now,
        )

    with pytest.raises(SignatureError):
        verify_feishu_webhook(
            timestamp=now,
            nonce="nonce123",
            raw_body=body,
            signature="deadbeef",
            secret="secret-key",
            now=now,
        )

    wc_sig = sign_wecom_callback("tok123", now, "n1", '{"Content":"hi"}')
    verify_wecom_callback(
        token="tok123",
        timestamp=now,
        nonce="n1",
        signature=wc_sig,
        payload='{"Content":"hi"}',
        now=now + 5,
    )
    with pytest.raises(SignatureError):
        verify_wecom_callback(
            token="tok123",
            timestamp=now,
            nonce="n1",
            signature="bad",
            payload='{"Content":"hi"}',
            now=now,
        )


def test_dedup_store_ttl_and_capacity() -> None:
    t = [100.0]
    store = DeduplicationStore(ttl_seconds=10.0, max_entries=2, clock=lambda: t[0])
    assert store.check_and_mark("m1") is True
    assert store.check_and_mark("m1") is False  # duplicate dropped
    assert store.check_and_mark("m2") is True
    assert store.check_and_mark("m3") is True  # evicts m1
    assert store.stats()["duplicates"] == 1

    t[0] += 11.0
    assert store.check_and_mark("m2") is True  # expired -> accepted again


def test_sliding_window_rate_limiter() -> None:
    t = [50.0]
    rl = SlidingWindowRateLimiter(max_requests=2, window_seconds=10.0, clock=lambda: t[0])
    assert rl.allow("u1")[0] is True
    assert rl.allow("u1")[0] is True
    ok, retry_after = rl.allow("u1")
    assert ok is False
    assert retry_after > 0

    t[0] += 10.5
    assert rl.allow("u1")[0] is True
