from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from imgw.models import InboundMessage, OutboundReply


@runtime_checkable
class ChannelAdapter(Protocol):
    """Port interface isolating business routing from IM platform wire formats."""

    channel_name: str

    def parse_event(self, payload: dict[str, Any]) -> InboundMessage:
        """Normalize platform-specific webhook JSON into an InboundMessage envelope."""
        ...

    def render_reply(self, reply: OutboundReply) -> dict[str, Any]:
        """Render OutboundReply into platform-native message/card JSON."""
        ...
