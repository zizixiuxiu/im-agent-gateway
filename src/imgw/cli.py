from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import uvicorn

from imgw.models import InboundMessage
from imgw.routing.pipeline import GatewayPipeline
from imgw.server.app import create_app


def _run_benchmark(config_dir: Path, *, strict: bool = False) -> int:
    pipeline = GatewayPipeline.from_config_dir(config_dir)
    scenarios = [
        ("fast_catalog_swatch", "wecom", "u_sales", "m1", "云雾灰", "FAST_CATALOG", False),
        ("dedup_webhook_retry", "wecom", "u_sales", "m1", "云雾灰", "DEDUP_DROPPED", False),
        ("hybrid_kb_policy", "feishu", "u_sales", "m2", "欧松板升级差价多少？", "HYBRID_KB", False),
        (
            "acl_sales_blocks_sql",
            "wecom",
            "u_sales",
            "m3",
            "现在车间卡在哪个工序？",
            "ACL_BLOCKED",
            True,
        ),
        (
            "acl_ops_blocks_finance",
            "feishu",
            "u_ops",
            "m4",
            "2026年哪个月回款最高？",
            "ACL_BLOCKED",
            True,
        ),
        (
            "ops_allows_workshop",
            "wecom",
            "u_ops",
            "m5",
            "现在车间卡在哪个工序？",
            "UPSTREAM_AGENT",
            False,
        ),
        (
            "exec_allows_finance",
            "feishu",
            "u_exec",
            "m6",
            "2026年哪个月回款最高？",
            "UPSTREAM_AGENT",
            False,
        ),
    ]
    passed = 0
    print("## IM Agent Gateway — Routing, Dedup & ACL Benchmark\n")
    print("| Scenario | Channel | Sender | Route Tier | Blocked | Latency | Status |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for name, ch, sender, mid, text, exp_tier, exp_blocked in scenarios:
        msg = InboundMessage(
            channel="feishu" if ch == "feishu" else "wecom",
            message_id=mid,
            chat_id=f"bench_{ch}",
            thread_id=f"bench_thread_{sender}",
            sender_id=sender,
            text=text,
            timestamp=int(time.time()),
        )
        rep = pipeline.process(msg)
        ok = rep.route_tier == exp_tier and rep.blocked == exp_blocked
        if ok:
            passed += 1
        print(
            f"| `{name}` | `{ch}` | `{sender}` | `{rep.route_tier}` | `{rep.blocked}` "
            f"| `{rep.latency_ms:.3f}ms` | **{'PASS' if ok else 'FAIL'}** |"
        )
    print(f"\nPassed: **{passed}/{len(scenarios)}**")
    return 0 if (not strict or passed == len(scenarios)) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="imgw", description="Feishu × WeCom AI Agent Gateway CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_srv = sub.add_parser(
        "serve", help="Start FastAPI webhook server and dual-channel simulator UI"
    )
    p_srv.add_argument("--config", default=os.getenv("IMGW_CONFIG_DIR", "config"))
    p_srv.add_argument("--host", default=os.getenv("IMGW_HOST", "127.0.0.1"))
    p_srv.add_argument("--port", type=int, default=int(os.getenv("IMGW_PORT", "8090")))
    p_srv.add_argument("--upstream", default=os.getenv("IMGW_UPSTREAM_AGENT_URL", ""))
    p_srv.add_argument(
        "--audit-log", default=os.getenv("IMGW_AUDIT_LOG", "logs/gateway_audit.jsonl")
    )

    p_sim = sub.add_parser("simulate", help="Send a single message through the gateway pipeline")
    p_sim.add_argument("text")
    p_sim.add_argument("--config", default="config")
    p_sim.add_argument("--channel", choices=["wecom", "feishu"], default="wecom")
    p_sim.add_argument("--sender", default="u_exec")
    p_sim.add_argument("--json", dest="as_json", action="store_true")

    p_bench = sub.add_parser("benchmark", help="Run routing, dedup, and ACL switch benchmark")
    p_bench.add_argument("--config", default="config")
    p_bench.add_argument("--strict", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "serve":
        pipeline = GatewayPipeline.from_config_dir(
            args.config,
            upstream_url=args.upstream,
            audit_log_path=args.audit_log,
        )
        app = create_app(
            pipeline,
            feishu_secret=os.getenv("IMGW_FEISHU_SIGNING_SECRET", "dev-feishu-secret"),
            wecom_token=os.getenv("IMGW_WECOM_TOKEN", "dev-wecom-token"),
        )
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    if args.command == "simulate":
        pipeline = GatewayPipeline.from_config_dir(args.config)
        msg = InboundMessage(
            channel=args.channel,
            message_id=f"cli_{int(time.time() * 1000)}",
            chat_id="cli_chat",
            thread_id=f"cli_{args.sender}",
            sender_id=args.sender,
            text=args.text,
            timestamp=int(time.time()),
        )
        rep = pipeline.process(msg)
        if args.as_json:
            print(json.dumps(rep.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(f"[{rep.route_tier} | {rep.latency_ms}ms] {rep.title}\n\n{rep.body}")
        return 0

    if args.command == "benchmark":
        return _run_benchmark(Path(args.config), strict=args.strict)

    return 1


if __name__ == "__main__":
    sys.exit(main())
