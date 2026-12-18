# IM Agent Gateway (Feishu × WeCom)

**Production-Grade Dual-Channel Enterprise IM Bot Gateway for AI Agents & Hybrid Catalogs**

> 企业级飞书 / 企业微信双端 AI Bot 网关场景包 — 解决真实 IM 生产落地中的 Webhook 重试风暴、签名防重放、高频色卡 1ms 直通与多轮上下文桥接、按人开关权限管理、上游 Agent 熔断降级与移动端一屏排版问题。

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](#3-command-quickstart)
[![Typing: mypy strict](https://img.shields.io/badge/typing-mypy%20strict-047857.svg)](#quality--verification)
[![Linter: Ruff](https://img.shields.io/badge/linter-ruff-0f4c81.svg)](#quality--verification)
[![License: MIT](https://img.shields.io/badge/license-MIT-gray.svg)](LICENSE)

---

## Why This Scenario Package Exists

Connecting an AI Agent to **WeCom (企业微信)** or **Feishu / Lark (飞书)** in production exposes operational problems that tutorials ignore:

| Real-World IM Failure Mode | How `im-agent-gateway` Solves It |
| --- | --- |
| **Webhook retry storms** when LLM replies exceed 3–5s | **TTL Idempotency Deduplication Store** (`channel:message_id`) suppresses duplicate deliveries while returning HTTP 200 cleanly. |
| **Forged callbacks & replay attacks** | Constant-time **Feishu HMAC-SHA256** and **WeCom SHA1** signature verification + strict replay-timestamp window guard (`±300s`). |
| **Wasting 8s LLM calls on swatch/SKU lookups** (and losing product images) | **Tier-0 O(1) Fast-Path Catalog Router (`<1 ms`)** serves exact swatch/SKU specs + image cards immediately and **bridges the turn into `thread_id` memory** so follow-up questions keep full context. |
| **Rigid RBAC role explosion** when teams share one Bot | **Declarative Per-User Boolean Capability Switches** (`acl_switches.yaml`: `allow_catalog`, `allow_kb`, `allow_sql_agent`, `allow_ops`, `allow_finance`) with live REST toggle API. |
| **Upstream LLM outage freezes the whole Bot** | **3-State Circuit Breaker (`CLOSED / OPEN / HALF_OPEN`)** isolates upstream HTTP failures while keeping Tier-0 Swatch & Tier-1 Hybrid KB 100% online. |
| **Mobile chat flooded by 40-row SQL tables & debug IDs** | **`format_mobile_answer()`** strips internal trace markers, collapses redundant 1-row scalar SQL blocks, caps secondary tables at 5 rows, and appends clean source/freshness footers. |

---

## Architecture

```mermaid
flowchart LR
    FS["Feishu Webhook<br/>HMAC-SHA256"] --> A1["FeishuChannelAdapter"]
    WC["WeCom Callback<br/>SHA1 Signature"] --> A2["WeComChannelAdapter"]
    A1 --> ENV["Unified InboundMessage"]
    A2 --> ENV
    ENV --> SEC["Idempotency Dedup (TTL)<br/>+ Sliding-Window Rate Limiter"]
    SEC --> ACL["Per-User Capability Switches<br/>(acl_switches.yaml)"]
    ACL --> T0["Tier 0: O(1) Fast-Path Catalog<br/>& Swatch Media Cards (<1ms)"]
    T0 -->|Bridge Context| MEM["ThreadMemoryStore"]
    ACL --> T1["Tier 1: Hybrid KB Retriever<br/>BM25 + TF-IDF Cosine + RRF"]
    ACL --> T2["Tier 2: Upstream AI Agent<br/>(e.g. ontosql-harness)<br/>+ 3-State Circuit Breaker"]
    MEM <--> T2
    T0 --> FMT["Mobile-First Formatter<br/>+ Platform Card Renderer"]
    T1 --> FMT
    T2 --> FMT
```

---

## 3-Command Quickstart (Standalone Simulator Included)

```bash
# 1. Install dependencies
uv sync --extra dev

# 2. Run routing, webhook dedup & ACL switch benchmark
uv run imgw benchmark --config config --strict

# 3. Launch FastAPI webhook server + Dual-Channel Interactive Simulator (http://127.0.0.1:8090)
uv run imgw serve --config config
```

Open `http://127.0.0.1:8090` to switch between **WeCom** and **Feishu Card** output formats, compare `u_exec` / `u_ops` / `u_sales` capability switches, test **Tier-0 `<1 ms` swatch fast-path**, and trigger **duplicate `message_id` webhook retry suppression** live.

### Connect to `ontosql-harness` as Upstream Enterprise SQL Agent

```bash
export IMGW_UPSTREAM_AGENT_URL="http://127.0.0.1:8080/v1/query"
uv run imgw serve --config config
```

---

## Quality & Verification

```bash
make check
# Runs: ruff format/check -> mypy --strict -> pytest --cov -> imgw benchmark --strict
```

See [docs/ADR-001-gateway-architecture.md](docs/ADR-001-gateway-architecture.md) for engineering design decisions.

## License

[MIT](LICENSE)
