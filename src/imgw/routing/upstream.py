from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

import httpx

from imgw.acl.switches import CapabilitySwitches
from imgw.routing.memory import MemoryTurn


@dataclass(frozen=True)
class UpstreamResult:
    """Normalized answer returned by an upstream AI Agent (e.g., ontosql-harness)."""

    answer: str
    sources: list[str] = field(default_factory=list)
    blocked: bool = False
    data_updated_at: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class UpstreamAgentClient(Protocol):
    """Port interface for any downstream AI Agent service (OntoSQL, LangGraph, Dify, etc.)."""

    def query(
        self,
        *,
        text: str,
        sender_id: str,
        switches: CapabilitySwitches,
        history: list[MemoryTurn],
    ) -> UpstreamResult: ...


class CircuitBreakerOpenError(RuntimeError):
    """Raised when upstream circuit breaker is OPEN to protect gateway responsiveness."""


class CircuitBreaker:
    """Three-state (CLOSED / OPEN / HALF_OPEN) circuit breaker protecting IM webhook latency."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        recovery_timeout_sec: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout_sec = recovery_timeout_sec
        self._clock = clock
        self._lock = threading.Lock()
        self._state: Literal["CLOSED", "OPEN", "HALF_OPEN"] = "CLOSED"
        self._failures = 0
        self._opened_at = 0.0

    @property
    def state(self) -> Literal["CLOSED", "OPEN", "HALF_OPEN"]:
        with self._lock:
            if (
                self._state == "OPEN"
                and (self._clock() - self._opened_at) >= self.recovery_timeout_sec
            ):
                return "HALF_OPEN"
            return self._state

    def before_call(self) -> None:
        with self._lock:
            if self._state == "OPEN":
                if (self._clock() - self._opened_at) >= self.recovery_timeout_sec:
                    self._state = "HALF_OPEN"
                else:
                    raise CircuitBreakerOpenError("Upstream agent circuit breaker is OPEN.")

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "CLOSED"

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold or self._state == "HALF_OPEN":
                self._state = "OPEN"
                self._opened_at = self._clock()


class HTTPUpstreamAgent:
    """HTTP adapter connecting im-agent-gateway to ontosql-harness `/v1/query` with CircuitBreaker."""

    def __init__(
        self,
        endpoint_url: str,
        *,
        timeout_sec: float = 12.0,
        breaker: CircuitBreaker | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.breaker = breaker if breaker is not None else CircuitBreaker()
        self._client = client if client is not None else httpx.Client(timeout=timeout_sec)

    def query(
        self,
        *,
        text: str,
        sender_id: str,
        switches: CapabilitySwitches,
        history: list[MemoryTurn],
    ) -> UpstreamResult:
        self.breaker.before_call()
        payload = {
            "query": text,
            "user_id": sender_id,
            "allow_sql": switches.allow_sql_agent,
            "allow_kb": switches.allow_kb,
            "allowed_domains": switches.allowed_agent_domains(),
        }
        try:
            resp = self._client.post(self.endpoint_url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            self.breaker.record_failure()
            raise

        self.breaker.record_success()
        sources = [f"table:{t}" for t in (data.get("referenced_tables") or [])]
        sources.extend(data.get("citations") or [])
        return UpstreamResult(
            answer=str(data.get("answer") or ""),
            sources=sources,
            blocked=bool(data.get("blocked", False)),
            data_updated_at=str(data.get("data_version") or ""),
            metadata={"trace_id": data.get("trace_id", ""), "intent": data.get("intent", "")},
        )


class OfflineMockUpstreamAgent:
    """Zero-dependency deterministic upstream agent for standalone demos, simulator UI, and CI."""

    def query(
        self,
        *,
        text: str,
        sender_id: str,
        switches: CapabilitySwitches,
        history: list[MemoryTurn],
    ) -> UpstreamResult:
        lower = text.lower()
        if any(k in lower for k in ("回款", "收款", "财务", "revenue", "finance", "金额")):
            if not switches.allow_finance:
                return UpstreamResult(
                    answer="权限拦截（ACL）：当前账号未开启 `allow_finance` 财务数据开关，无法查询回款明细。",
                    blocked=True,
                    metadata={"block_code": "acl_finance_denied"},
                )
            return UpstreamResult(
                answer=(
                    "【结论】2026 年 3 月回款总额最高，累计 **152,500 元**（3 笔）。\n\n"
                    "### 月度回款汇总\n"
                    "| 月份 | 笔数 | 回款金额(元) |\n"
                    "| --- | --- | --- |\n"
                    "| 2026-03 | 3 | 152,500 |\n"
                    "| 2026-02 | 2 | 97,000 |\n"
                    "| 2026-01 | 1 | 91,500 |"
                ),
                sources=["table:finance_payments"],
                data_updated_at="demo-snapshot",
            )

        if any(k in lower for k in ("车间", "工序", "卡在", "bottleneck", "在制", "ord-")):
            if not switches.allow_ops:
                return UpstreamResult(
                    answer="权限拦截（ACL）：当前账号未开启 `allow_ops` 车间运营数据开关。",
                    blocked=True,
                    metadata={"block_code": "acl_ops_denied"},
                )
            return UpstreamResult(
                answer=(
                    "【结论】当前车间在制订单卡点集中在 **PAINTING（烤漆车间）**，共 3 单。\n\n"
                    "### 工序积压明细\n"
                    "| 工序 | 车间 | 在制单数 |\n"
                    "| --- | --- | --- |\n"
                    "| PAINTING | Finish-Workshop-2 | 3 |\n"
                    "| CNC_DRILLING | Panel-Workshop-1 | 1 |"
                ),
                sources=["table:erp_orders", "table:mes_workshop_scans"],
                data_updated_at="demo-snapshot",
            )

        prior_context = f"（已衔接上文：{history[-1].text[:60]}）" if history else ""
        return UpstreamResult(
            answer=f"已收到您的问题「{text}」{prior_context}。如需查订单进度或财务汇总，请附带订单号或指标关键词。",
            sources=["upstream:offline-demo"],
            data_updated_at="demo-snapshot",
        )
