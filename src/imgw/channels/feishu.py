from __future__ import annotations

import json
import re
import time
from typing import Any, Literal

from imgw.models import InboundMessage, OutboundReply

_MENTION_TAG_RE = re.compile(r"@_user_\d+\s*")


class FeishuChannelAdapter:
    """Feishu / Lark `im.message.receive_v1` normalizer and Interactive Card renderer."""

    channel_name = "feishu"

    def parse_event(self, payload: dict[str, Any]) -> InboundMessage:
        header = payload.get("header") or {}
        event = payload.get("event") or {}
        msg = event.get("message") or {}
        sender = event.get("sender") or {}
        sender_id_obj = sender.get("sender_id") or {}

        raw_content = msg.get("content") or "{}"
        text = ""
        if isinstance(raw_content, str):
            try:
                parsed = json.loads(raw_content)
                text = str(parsed.get("text") or "")
            except json.JSONDecodeError:
                text = raw_content
        elif isinstance(raw_content, dict):
            text = str(raw_content.get("text") or "")

        clean_text = _MENTION_TAG_RE.sub("", text).strip()
        chat_id = str(msg.get("chat_id") or "feishu_chat")
        thread_id = str(msg.get("root_id") or msg.get("thread_id") or chat_id)
        chat_type_raw = str(msg.get("chat_type") or "p2p").lower()
        chat_type: Literal["p2p", "group"] = "group" if chat_type_raw == "group" else "p2p"

        raw_ts = msg.get("create_time") or header.get("create_time") or int(time.time())
        ts_int = int(raw_ts)
        if ts_int > 10_000_000_000:
            ts_int //= 1000

        return InboundMessage(
            channel="feishu",
            message_id=str(msg.get("message_id") or header.get("event_id") or f"fs_{ts_int}"),
            chat_id=chat_id,
            thread_id=thread_id,
            sender_id=str(
                sender_id_obj.get("user_id") or sender_id_obj.get("open_id") or "anonymous_feishu"
            ),
            text=clean_text,
            timestamp=ts_int,
            chat_type=chat_type,
            raw_metadata={"event_type": header.get("event_type", "im.message.receive_v1")},
        )

    def render_reply(self, reply: OutboundReply) -> dict[str, Any]:
        template_color = (
            "red" if reply.blocked else ("green" if reply.route_tier == "FAST_CATALOG" else "blue")
        )
        elements: list[dict[str, Any]] = [
            {"tag": "markdown", "content": reply.body},
        ]
        for att in reply.attachments:
            elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"**[{att.kind.upper()}] {att.title}**\n{att.subtitle}\n{att.url}",
                    },
                }
            )
        footer_parts = [f"route={reply.route_tier}", f"{reply.latency_ms:.1f}ms"]
        if reply.sources:
            footer_parts.append("来源: " + " / ".join(reply.sources[:3]))
        if reply.data_updated_at:
            footer_parts.append(f"同步于 {reply.data_updated_at}")

        elements.append(
            {
                "tag": "note",
                "elements": [{"tag": "plain_text", "content": " | ".join(footer_parts)}],
            }
        )
        return {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True},
                "header": {
                    "title": {"tag": "plain_text", "content": reply.title},
                    "template": template_color,
                },
                "elements": elements,
            },
        }
