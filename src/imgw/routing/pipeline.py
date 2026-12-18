from __future__ import annotations

import json
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from imgw.acl.switches import ACLPolicyStore
from imgw.catalog.fast_path import FastPathCatalog
from imgw.catalog.kb import HybridKBRetriever, load_kb_chunks
from imgw.models import InboundMessage, MediaAttachment, OutboundReply
from imgw.routing.formatter import format_mobile_answer
from imgw.routing.memory import ThreadMemoryStore
from imgw.routing.upstream import (
    CircuitBreakerOpenError,
    HTTPUpstreamAgent,
    OfflineMockUpstreamAgent,
    UpstreamAgentClient,
)
from imgw.security.dedup import DeduplicationStore
from imgw.security.ratelimit import SlidingWindowRateLimiter

_AGENT_QUERY_HINTS_RE = re.compile(
    r"(订单|ORD-\d+|车间|工序|卡在|回款|财务|金额|统计|占比|多少单|进度|状态)",
    re.IGNORECASE,
)


class GatewayPipeline:
    """Unified 3-tier IM Bot message pipeline: Dedup -> RateLimit -> ACL -> FastPath/KB/Agent -> Format -> Audit."""

    def __init__(
        self,
        *,
        acl_store: ACLPolicyStore,
        catalog: FastPathCatalog,
        kb: HybridKBRetriever,
        upstream: UpstreamAgentClient | None = None,
        dedup: DeduplicationStore | None = None,
        rate_limiter: SlidingWindowRateLimiter | None = None,
        memory: ThreadMemoryStore | None = None,
        audit_log_path: Path | str | None = None,
    ) -> None:
        self.acl_store = acl_store
        self.catalog = catalog
        self.kb = kb
        self.upstream: UpstreamAgentClient = (
            upstream if upstream is not None else OfflineMockUpstreamAgent()
        )
        self.dedup = dedup if dedup is not None else DeduplicationStore()
        self.rate_limiter = rate_limiter if rate_limiter is not None else SlidingWindowRateLimiter()
        self.memory = memory if memory is not None else ThreadMemoryStore()
        self.audit_log_path = Path(audit_log_path) if audit_log_path is not None else None
        self._audit_lock = threading.Lock()
        self._metrics_lock = threading.Lock()
        self._route_counts: dict[str, int] = {}

    @classmethod
    def from_config_dir(
        cls,
        config_dir: Path | str,
        *,
        upstream_url: str = "",
        audit_log_path: Path | str | None = None,
    ) -> GatewayPipeline:
        root = Path(config_dir)
        acl_path = root / "acl_switches.yaml"
        acl_store = ACLPolicyStore.from_yaml(acl_path) if acl_path.exists() else ACLPolicyStore()
        catalog = FastPathCatalog.from_csv(root / "catalog.csv")
        kb = HybridKBRetriever(load_kb_chunks(root / "knowledge"))
        upstream: UpstreamAgentClient = (
            HTTPUpstreamAgent(upstream_url) if upstream_url.strip() else OfflineMockUpstreamAgent()
        )
        return cls(
            acl_store=acl_store,
            catalog=catalog,
            kb=kb,
            upstream=upstream,
            audit_log_path=audit_log_path,
        )

    def _record_metric(self, reply: OutboundReply, msg: InboundMessage) -> None:
        with self._metrics_lock:
            self._route_counts[reply.route_tier] = self._route_counts.get(reply.route_tier, 0) + 1
        if self.audit_log_path is not None:
            record = {
                "ts": datetime.now(UTC).isoformat(),
                "channel": msg.channel,
                "message_id": msg.message_id,
                "sender_id": msg.sender_id,
                "thread_id": msg.thread_id,
                "text": msg.text[:200],
                "route_tier": reply.route_tier,
                "blocked": reply.blocked,
                "suppressed": reply.suppressed,
                "latency_ms": reply.latency_ms,
                "sources": reply.sources,
            }
            with self._audit_lock:
                self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.audit_log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def process(self, msg: InboundMessage) -> OutboundReply:
        started = time.perf_counter()

        # 1. Idempotency deduplication (blocks IM webhook retry storms)
        dedup_key = f"{msg.channel}:{msg.message_id}"
        if not self.dedup.check_and_mark(dedup_key):
            reply = OutboundReply(
                message_id=msg.message_id,
                channel=msg.channel,
                route_tier="DEDUP_DROPPED",
                title="Duplicate Event Suppressed",
                body="Duplicate webhook delivery suppressed by idempotency guard.",
                suppressed=True,
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
            )
            self._record_metric(reply, msg)
            return reply

        # 2. Per-user sliding-window rate limit
        allowed, retry_after = self.rate_limiter.allow(f"{msg.channel}:{msg.sender_id}")
        if not allowed:
            reply = OutboundReply(
                message_id=msg.message_id,
                channel=msg.channel,
                route_tier="RATE_LIMITED",
                title="请求频率限制",
                body=f"提问过于频繁，请在 {retry_after} 秒后重试。",
                blocked=True,
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
            )
            self._record_metric(reply, msg)
            return reply

        switches = self.acl_store.resolve(msg.sender_id)
        history = self.memory.get_history(msg.thread_id)

        # 3. Tier 0 (<1ms): Exact swatch / catalog fast-path + thread memory bridge!
        if switches.allow_catalog:
            matched_item = self.catalog.match_exact(msg.text)
            if matched_item is not None:
                body = (
                    f"- **编号**：`{matched_item.code}`（{matched_item.category}）\n"
                    f"- **单价**：**{matched_item.unit_price_cny:.0f} 元/㎡** | **环保等级**：`{matched_item.eco_grade}`\n"
                    f"- **标准交期**：{matched_item.lead_days} 天\n"
                    f"- **工艺备注**：{matched_item.notes}"
                )
                attachments: list[MediaAttachment] = []
                if matched_item.image_url:
                    attachments.append(
                        MediaAttachment(
                            kind="image",
                            title=f"{matched_item.code} {matched_item.name}",
                            subtitle=f"{matched_item.category} · {matched_item.eco_grade} · {matched_item.unit_price_cny:.0f}元",
                            url=matched_item.image_url,
                        )
                    )
                # Bridge fast-path hit into thread memory so follow-up questions keep context!
                self.memory.append(msg.thread_id, "user", msg.text, route_tier="FAST_CATALOG")
                self.memory.append(
                    msg.thread_id,
                    "assistant",
                    f"[Fast-Path 色卡直通] 已展示 {matched_item.code} {matched_item.name}（{matched_item.unit_price_cny:.0f}元, {matched_item.eco_grade}）",
                    route_tier="FAST_CATALOG",
                )
                reply = OutboundReply(
                    message_id=msg.message_id,
                    channel=msg.channel,
                    route_tier="FAST_CATALOG",
                    title=f"色卡与物料直查 · {matched_item.name}",
                    body=body,
                    sources=["catalog.csv"],
                    attachments=attachments,
                    latency_ms=round((time.perf_counter() - started) * 1000, 3),
                )
                self._record_metric(reply, msg)
                return reply

        # 4. Tier 1 (<10ms): Hybrid Knowledge Base for handbook/policy questions
        looks_like_agent_query = bool(_AGENT_QUERY_HINTS_RE.search(msg.text))
        if switches.allow_kb and not looks_like_agent_query:
            kb_hits = self.kb.search(msg.text, top_k=2)
            if kb_hits:
                lines: list[str] = []
                sources: list[str] = []
                for h in kb_hits:
                    sources.append(h.chunk.citation)
                    lines.append(f"**{h.chunk.heading}**\n{h.chunk.content}")
                formatted = format_mobile_answer("\n\n".join(lines))
                self.memory.append(msg.thread_id, "user", msg.text, route_tier="HYBRID_KB")
                self.memory.append(
                    msg.thread_id, "assistant", formatted[:240], route_tier="HYBRID_KB"
                )
                reply = OutboundReply(
                    message_id=msg.message_id,
                    channel=msg.channel,
                    route_tier="HYBRID_KB",
                    title="产品手册与政策解答",
                    body=formatted,
                    sources=sources,
                    latency_ms=round((time.perf_counter() - started) * 1000, 3),
                )
                self._record_metric(reply, msg)
                return reply

        # 5. Tier 2: Upstream Enterprise SQL/Data Agent (requires allow_sql_agent switch)
        if not switches.allow_sql_agent:
            reply = OutboundReply(
                message_id=msg.message_id,
                channel=msg.channel,
                route_tier="ACL_BLOCKED",
                title="权限未开通",
                body=(
                    f"当前账号 `{msg.sender_id}` 仅开通了色卡与产品手册问答权限，"
                    "暂未开启企业业务问数开关 (`allow_sql_agent=False`)。"
                ),
                blocked=True,
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
            )
            self._record_metric(reply, msg)
            return reply

        try:
            up_res = self.upstream.query(
                text=msg.text,
                sender_id=msg.sender_id,
                switches=switches,
                history=history,
            )
        except (CircuitBreakerOpenError, Exception) as exc:
            reply = OutboundReply(
                message_id=msg.message_id,
                channel=msg.channel,
                route_tier="CIRCUIT_FALLBACK",
                title="上游智能体降级提示",
                body=f"上游问数服务暂时不可用（{type(exc).__name__}），色卡与产品手册直通查询仍正常可用，请稍后重试。",
                blocked=False,
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                metadata={"error": str(exc)},
            )
            self._record_metric(reply, msg)
            return reply

        formatted_body = format_mobile_answer(up_res.answer)
        self.memory.append(msg.thread_id, "user", msg.text, route_tier="UPSTREAM_AGENT")
        self.memory.append(
            msg.thread_id, "assistant", formatted_body[:240], route_tier="UPSTREAM_AGENT"
        )

        reply = OutboundReply(
            message_id=msg.message_id,
            channel=msg.channel,
            route_tier="ACL_BLOCKED" if up_res.blocked else "UPSTREAM_AGENT",
            title="权限拦截" if up_res.blocked else "企业智能问数回复",
            body=formatted_body,
            sources=up_res.sources,
            blocked=up_res.blocked,
            data_updated_at=up_res.data_updated_at,
            latency_ms=round((time.perf_counter() - started) * 1000, 3),
            metadata=up_res.metadata,
        )
        self._record_metric(reply, msg)
        return reply

    def metrics(self) -> dict[str, Any]:
        with self._metrics_lock:
            routes = dict(self._route_counts)
        return {
            "routes": routes,
            "dedup": self.dedup.stats(),
            "rate_limiter": self.rate_limiter.stats(),
            "catalog_items": len(self.catalog.items),
            "kb_chunks": len(self.kb.chunks),
        }
