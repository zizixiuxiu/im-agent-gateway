from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

ChannelType = Literal["feishu", "wecom", "simulator"]
RouteTier = Literal[
    "DEDUP_DROPPED",
    "RATE_LIMITED",
    "FAST_CATALOG",
    "HYBRID_KB",
    "UPSTREAM_AGENT",
    "ACL_BLOCKED",
    "CIRCUIT_FALLBACK",
]


@dataclass(frozen=True)
class InboundMessage:
    """Normalized channel-agnostic incoming IM message envelope."""

    channel: ChannelType
    message_id: str
    chat_id: str
    thread_id: str
    sender_id: str
    text: str
    timestamp: int
    chat_type: Literal["p2p", "group"] = "p2p"
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MediaAttachment:
    """Rich visual asset (e.g., swatch preview card or product diagram)."""

    kind: Literal["image", "card"]
    title: str
    url: str
    subtitle: str = ""


@dataclass(frozen=True)
class OutboundReply:
    """Channel-agnostic structured reply before platform card/markdown rendering."""

    message_id: str
    channel: ChannelType
    route_tier: RouteTier
    title: str
    body: str
    sources: list[str] = field(default_factory=list)
    attachments: list[MediaAttachment] = field(default_factory=list)
    suppressed: bool = False
    blocked: bool = False
    latency_ms: float = 0.0
    data_updated_at: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
