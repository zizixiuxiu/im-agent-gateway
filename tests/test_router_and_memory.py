from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from imgw.acl.switches import ACLPolicyStore, CapabilitySwitches
from imgw.catalog.fast_path import FastPathCatalog
from imgw.catalog.kb import HybridKBRetriever, load_kb_chunks
from imgw.models import InboundMessage
from imgw.routing.pipeline import GatewayPipeline
from imgw.routing.upstream import CircuitBreaker, CircuitBreakerOpenError, HTTPUpstreamAgent

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


def test_fast_path_bridges_thread_memory_into_followup_agent_turn(tmp_path: Path) -> None:
    audit = tmp_path / "gw_audit.jsonl"
    pipeline = GatewayPipeline.from_config_dir(CONFIG_DIR, audit_log_path=audit)

    # Turn 1: exact swatch hits Tier 0 Fast-Path (<1ms) and bridges context into thread memory
    r1 = pipeline.process(
        InboundMessage(
            channel="wecom",
            message_id="m1",
            chat_id="c1",
            thread_id="th_42",
            sender_id="u_exec",
            text="发一下云雾灰色卡",
            timestamp=1700000001,
        )
    )
    assert r1.route_tier == "FAST_CATALOG"
    assert len(r1.attachments) == 1
    assert "SW-01" in r1.body
    assert len(pipeline.memory.get_history("th_42")) == 2

    # Turn 2: follow-up turn sees fast-path context in thread memory
    r2 = pipeline.process(
        InboundMessage(
            channel="wecom",
            message_id="m2",
            chat_id="c1",
            thread_id="th_42",
            sender_id="u_exec",
            text="那这个系列适合订单走加急吗？",
            timestamp=1700000002,
        )
    )
    assert r2.route_tier == "UPSTREAM_AGENT"
    assert "云雾灰" in r2.body
    assert audit.exists()


def test_circuit_breaker_opens_and_degrades_gracefully() -> None:
    t = [100.0]
    breaker = CircuitBreaker(failure_threshold=2, recovery_timeout_sec=30.0, clock=lambda: t[0])

    def failing_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="upstream down")

    upstream = HTTPUpstreamAgent(
        "http://upstream.local/v1/query",
        breaker=breaker,
        client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
    )
    pipeline = GatewayPipeline(
        acl_store=ACLPolicyStore(
            default_switches=CapabilitySwitches(allow_sql_agent=True, allow_ops=True)
        ),
        catalog=FastPathCatalog.from_csv(CONFIG_DIR / "catalog.csv"),
        kb=HybridKBRetriever(load_kb_chunks(CONFIG_DIR / "knowledge")),
        upstream=upstream,
    )

    for idx in range(1, 4):
        rep = pipeline.process(
            InboundMessage(
                channel="feishu",
                message_id=f"fail_{idx}",
                chat_id="c",
                thread_id="t",
                sender_id="u1",
                text="查一下车间卡在哪个工序",
                timestamp=1700000000 + idx,
            )
        )
        assert rep.route_tier == "CIRCUIT_FALLBACK"

    assert breaker.state == "OPEN"
    with pytest.raises(CircuitBreakerOpenError):
        breaker.before_call()

    # Fast-path catalog STILL works cleanly even when upstream circuit breaker is OPEN!
    swatch_rep = pipeline.process(
        InboundMessage(
            channel="feishu",
            message_id="swatch_ok",
            chat_id="c",
            thread_id="t",
            sender_id="u1",
            text="暖橡木",
            timestamp=1700000010,
        )
    )
    assert swatch_rep.route_tier == "FAST_CATALOG"
    assert "SW-02" in swatch_rep.body
