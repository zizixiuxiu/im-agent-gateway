from __future__ import annotations

import re
import time
from typing import Any, Literal

from imgw.models import InboundMessage, OutboundReply

_AT_BOT_RE = re.compile(r"^@\S+\s+")


class WeComChannelAdapter:
    """WeCom (企业微信) callback normalizer and mobile-optimized Markdown + Media renderer."""

    channel_name = "wecom"

    def parse_event(self, payload: dict[str, Any]) -> InboundMessage:
        raw_text = str(payload.get("Content") or payload.get("text") or "").strip()
        clean_text = _AT_BOT_RE.sub("", raw_text).strip()
        sender = str(payload.get("FromUserName") or payload.get("sender_id") or "anonymous_wecom")
        chat_id = str(payload.get("ChatId") or payload.get("chat_id") or f"dm:{sender}")
        chat_type: Literal["p2p", "group"] = "group" if payload.get("ChatId") else "p2p"
        ts = int(payload.get("CreateTime") or payload.get("timestamp") or int(time.time()))
        msg_id = str(payload.get("MsgId") or payload.get("message_id") or f"wc_{sender}_{ts}")

        return InboundMessage(
            channel="wecom",
            message_id=msg_id,
            chat_id=chat_id,
            thread_id=f"{chat_id}:{sender}",
            sender_id=sender,
            text=clean_text,
            timestamp=ts,
            chat_type=chat_type,
            raw_metadata={"msg_type": payload.get("MsgType", "text")},
        )

    def render_reply(self, reply: OutboundReply) -> dict[str, Any]:
        lines: list[str] = [f"**{reply.title}**", "", reply.body]
        if reply.sources:
            src = "；".join(reply.sources[:3])
            freshness = f"（同步于 {reply.data_updated_at}）" if reply.data_updated_at else ""
            lines.extend(["", f"> 数据来源：{src}{freshness}"])

        messages: list[dict[str, Any]] = [
            {"msgtype": "markdown", "markdown": {"content": "\n".join(lines)}}
        ]
        for att in reply.attachments:
            messages.append(
                {
                    "msgtype": "news",
                    "news": {
                        "articles": [
                            {
                                "title": att.title,
                                "description": att.subtitle,
                                "url": att.url,
                                "picurl": att.url,
                            }
                        ]
                    },
                }
            )
        return {
            "channel": "wecom",
            "suppressed": reply.suppressed,
            "route_tier": reply.route_tier,
            "messages": messages,
        }
