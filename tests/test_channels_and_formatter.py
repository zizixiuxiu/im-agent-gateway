from __future__ import annotations

from imgw.channels.feishu import FeishuChannelAdapter
from imgw.channels.wecom import WeComChannelAdapter
from imgw.models import MediaAttachment, OutboundReply
from imgw.routing.formatter import format_mobile_answer


def test_feishu_and_wecom_adapters_normalize_and_render() -> None:
    fs = FeishuChannelAdapter()
    msg = fs.parse_event(
        {
            "header": {
                "event_id": "ev_1",
                "event_type": "im.message.receive_v1",
                "create_time": "1700000000000",
            },
            "event": {
                "sender": {"sender_id": {"user_id": "u_exec"}},
                "message": {
                    "message_id": "om_123",
                    "chat_id": "oc_99",
                    "chat_type": "group",
                    "content": '{"text": "@_user_1 云雾灰"}',
                },
            },
        }
    )
    assert msg.channel == "feishu"
    assert msg.text == "云雾灰"
    assert msg.sender_id == "u_exec"
    assert msg.chat_type == "group"

    reply = OutboundReply(
        message_id="om_123",
        channel="feishu",
        route_tier="FAST_CATALOG",
        title="色卡直查",
        body="SW-01 云雾灰",
        sources=["catalog.csv"],
        attachments=[
            MediaAttachment(kind="image", title="SW-01", url="https://cdn.example.invalid/a.jpg")
        ],
        latency_ms=0.4,
    )
    card = fs.render_reply(reply)
    assert card["msg_type"] == "interactive"
    assert card["card"]["header"]["template"] == "green"

    wc = WeComChannelAdapter()
    wmsg = wc.parse_event(
        {
            "FromUserName": "u_ops",
            "Content": "@AuroraBot 查订单",
            "MsgId": "wc_1",
            "CreateTime": 1700000000,
        }
    )
    assert wmsg.text == "查订单"
    w_rendered = wc.render_reply(reply)
    assert len(w_rendered["messages"]) == 2
    assert w_rendered["messages"][0]["msgtype"] == "markdown"
    assert w_rendered["messages"][1]["msgtype"] == "news"


def test_mobile_formatter_collapses_single_row_appendix_and_caps_long_tables() -> None:
    raw = """【结论】今日新增 5 单。[trace=abc123]

### 标量明细
| count |
| --- |
| 5 |

### TOP 渠道商
| 渠道商 | 订单数 |
| --- | --- |
| D1 | 10 |
| D2 | 9 |
| D3 | 8 |
| D4 | 7 |
| D5 | 6 |
| D6 | 5 |
| D7 | 4 |
"""
    formatted = format_mobile_answer(raw, max_secondary_rows=5)
    assert "[trace=" not in formatted
    assert "### 标量明细" not in formatted  # 1-row redundant SQL table collapsed!
    assert "| D5 | 6 |" in formatted
    assert "| D6 | 5 |" not in formatted  # capped cleanly at 5 rows!
    assert "其余 2 行已折叠" in formatted
