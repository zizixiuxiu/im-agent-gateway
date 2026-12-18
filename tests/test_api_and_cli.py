from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from imgw.cli import main as cli_main
from imgw.routing.pipeline import GatewayPipeline
from imgw.security.signature import sign_feishu_webhook, sign_wecom_callback
from imgw.server.app import create_app

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


def test_fastapi_webhooks_signature_dedup_simulator_and_acl_api() -> None:
    pipeline = GatewayPipeline.from_config_dir(CONFIG_DIR)
    app = create_app(pipeline, feishu_secret="sec-fs", wecom_token="tok-wc")
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/healthz").json()["status"] == "ok"

    # 1. Signed Feishu webhook + retry dedup
    now = int(time.time())
    fs_payload = {
        "header": {"event_id": "e_1", "create_time": str(now * 1000)},
        "event": {
            "sender": {"sender_id": {"user_id": "u_sales"}},
            "message": {"message_id": "om_dup_1", "chat_id": "c1", "content": '{"text":"云雾灰"}'},
        },
    }
    raw_fs = json.dumps(fs_payload).encode("utf-8")
    sig_fs = sign_feishu_webhook(now, "n_fs", raw_fs, "sec-fs")
    headers = {
        "x-lark-request-timestamp": str(now),
        "x-lark-request-nonce": "n_fs",
        "x-lark-signature": sig_fs,
        "content-type": "application/json",
    }
    r1 = client.post("/webhooks/feishu", content=raw_fs, headers=headers)
    assert r1.status_code == 200
    assert r1.json()["route_tier"] == "FAST_CATALOG"
    assert r1.json()["suppressed"] is False

    # Replay exact same message_id -> suppressed cleanly by idempotency guard!
    r2 = client.post("/webhooks/feishu", content=raw_fs, headers=headers)
    assert r2.status_code == 200
    assert r2.json()["route_tier"] == "DEDUP_DROPPED"
    assert r2.json()["suppressed"] is True

    # Tampered signature -> 401
    bad_headers = {**headers, "x-lark-signature": "invalid"}
    assert client.post("/webhooks/feishu", content=raw_fs, headers=bad_headers).status_code == 401

    # 2. Signed WeCom webhook
    wc_body = json.dumps(
        {
            "FromUserName": "u_exec",
            "Content": "2026年哪个月回款最高？",
            "MsgId": "wc_99",
            "CreateTime": now,
        }
    )
    wc_sig = sign_wecom_callback("tok-wc", now, "n_wc", wc_body)
    r_wc = client.post(
        f"/webhooks/wecom?msg_signature={wc_sig}&timestamp={now}&nonce=n_wc",
        content=wc_body,
    )
    assert r_wc.status_code == 200
    assert r_wc.json()["route_tier"] == "UPSTREAM_AGENT"

    # 3. Live ACL toggle API + simulator endpoint
    r_acl = client.put(
        "/v1/acl/u_temp",
        json={"allow_catalog": True, "allow_kb": True, "allow_sql_agent": False},
    )
    assert r_acl.status_code == 200
    sim = client.post(
        "/v1/simulate",
        json={"channel": "wecom", "sender_id": "u_temp", "text": "现在车间卡在哪个工序？"},
    )
    assert sim.status_code == 200
    assert sim.json()["reply"]["route_tier"] == "ACL_BLOCKED"
    assert client.get("/v1/metrics").json()["dedup"]["duplicates"] == 1


def test_cli_simulate_and_benchmark() -> None:
    assert cli_main(["benchmark", "--config", str(CONFIG_DIR), "--strict"]) == 0
    assert cli_main(["simulate", "云雾灰", "--config", str(CONFIG_DIR), "--json"]) == 0
