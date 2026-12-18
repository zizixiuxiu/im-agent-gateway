from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from imgw import __version__
from imgw.acl.switches import CapabilitySwitches
from imgw.channels.feishu import FeishuChannelAdapter
from imgw.channels.wecom import WeComChannelAdapter
from imgw.models import InboundMessage
from imgw.routing.pipeline import GatewayPipeline
from imgw.security.signature import SignatureError, verify_feishu_webhook, verify_wecom_callback

_SIMULATOR_HTML = Path(__file__).parent / "static" / "simulator.html"


class SimulateRequest(BaseModel):
    channel: Literal["wecom", "feishu"] = "wecom"
    sender_id: str = Field(default="u_exec", min_length=1)
    thread_id: str = Field(default="demo_thread_1", min_length=1)
    message_id: str | None = None
    text: str = Field(..., min_length=1, max_length=2000)


def create_app(
    pipeline: GatewayPipeline,
    *,
    feishu_secret: str = "dev-feishu-secret",
    wecom_token: str = "dev-wecom-token",
) -> FastAPI:
    """Create FastAPI dual-channel Feishu/WeCom webhook gateway + local simulator app."""
    app = FastAPI(
        title="IM Agent Gateway (Feishu × WeCom)",
        version=__version__,
        description=(
            "Dual-channel enterprise IM Bot gateway with webhook replay/dedup protection, "
            "fast-path swatch routing, thread-memory bridge, and per-user capability switches."
        ),
    )
    feishu_adapter = FeishuChannelAdapter()
    wecom_adapter = WeComChannelAdapter()

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        if _SIMULATOR_HTML.exists():
            return HTMLResponse(_SIMULATOR_HTML.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>IM Agent Gateway</h1><p>Visit <a href='/docs'>/docs</a></p>")

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "catalog_items": len(pipeline.catalog.items),
            "kb_chunks": len(pipeline.kb.chunks),
        }

    @app.get("/v1/metrics")
    def metrics() -> dict[str, Any]:
        return pipeline.metrics()

    @app.get("/v1/acl")
    def get_acl() -> dict[str, Any]:
        return pipeline.acl_store.snapshot()

    @app.put("/v1/acl/{sender_id}")
    def update_acl(sender_id: str, switches: CapabilitySwitches) -> dict[str, Any]:
        updated = pipeline.acl_store.set_user_switches(sender_id, switches)
        return {"sender_id": sender_id, "switches": updated.model_dump()}

    @app.post("/webhooks/feishu")
    async def feishu_webhook(
        request: Request,
        x_lark_request_timestamp: str = Header(default=""),
        x_lark_request_nonce: str = Header(default=""),
        x_lark_signature: str = Header(default=""),
    ) -> dict[str, Any]:
        raw_body = await request.body()
        try:
            ts = int(x_lark_request_timestamp)
            verify_feishu_webhook(
                timestamp=ts,
                nonce=x_lark_request_nonce,
                raw_body=raw_body,
                signature=x_lark_signature,
                secret=feishu_secret,
            )
        except (ValueError, SignatureError) as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        payload = json.loads(raw_body.decode("utf-8"))
        if "challenge" in payload:
            return {"challenge": payload["challenge"]}

        msg = feishu_adapter.parse_event(payload)
        reply = pipeline.process(msg)
        return {
            "ok": True,
            "suppressed": reply.suppressed,
            "route_tier": reply.route_tier,
            "platform_payload": feishu_adapter.render_reply(reply),
        }

    @app.post("/webhooks/wecom")
    async def wecom_webhook(
        request: Request,
        msg_signature: str = Query(default=""),
        timestamp: str = Query(default=""),
        nonce: str = Query(default=""),
    ) -> dict[str, Any]:
        raw_body = await request.body()
        body_text = raw_body.decode("utf-8")
        try:
            ts = int(timestamp)
            verify_wecom_callback(
                token=wecom_token,
                timestamp=ts,
                nonce=nonce,
                signature=msg_signature,
                payload=body_text,
            )
        except (ValueError, SignatureError) as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        payload = json.loads(body_text)
        msg = wecom_adapter.parse_event(payload)
        reply = pipeline.process(msg)
        return {
            "ok": True,
            "suppressed": reply.suppressed,
            "route_tier": reply.route_tier,
            "platform_payload": wecom_adapter.render_reply(reply),
        }

    @app.post("/v1/simulate")
    def simulate(req: SimulateRequest) -> dict[str, Any]:
        msg_id = req.message_id or f"sim_{uuid.uuid4().hex[:10]}"
        msg = InboundMessage(
            channel=req.channel,
            message_id=msg_id,
            chat_id=f"sim_{req.channel}",
            thread_id=req.thread_id,
            sender_id=req.sender_id,
            text=req.text,
            timestamp=int(time.time()),
        )
        reply = pipeline.process(msg)
        adapter = feishu_adapter if req.channel == "feishu" else wecom_adapter
        return {
            "message_id": msg_id,
            "reply": reply.to_dict(),
            "platform_payload": adapter.render_reply(reply),
            "thread_history": [
                {"role": t.role, "text": t.text, "route_tier": t.route_tier}
                for t in pipeline.memory.get_history(req.thread_id)
            ],
        }

    return app
