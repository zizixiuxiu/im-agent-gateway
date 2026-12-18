# ADR-001: Dual-Channel IM Agent Gateway Design Decisions

1. **Channel-Agnostic Message Envelope (`ChannelAdapter` Protocol)**: Business logic operates solely on `InboundMessage` and `OutboundReply`, allowing identical routing, ACL switches, and memory handling across Feishu Interactive Cards and WeCom Markdown/News messages.
2. **Fast-Path Swatch Routing + Thread-Memory Bridging**: Exact catalog tokens bypass LLM latency completely (`<1 ms`), yet write a compact assistant summary into `ThreadMemoryStore` so the user's next conversational follow-up seamlessly retains context.
3. **Boolean Capability Switches Over Rigid Roles**: Enterprise teams frequently mix responsibilities (e.g., an ops manager needing workshop SQL without finance totals). Five explicit boolean switches (`allow_catalog`, `allow_kb`, `allow_sql_agent`, `allow_ops`, `allow_finance`) keep authorization auditable and trivial to maintain.
4. **Defense Against IM Webhook Retry Storms**: Constant-time cryptographic verification + `±300s` replay window + bounded TTL `DeduplicationStore` prevents duplicate agent charges and duplicate chat replies.
5. **Graceful Degradation via 3-State Circuit Breaker**: When an upstream LLM/SQL agent fails consecutively, the breaker trips `OPEN` and immediately serves degradation notices while preserving Tier-0 catalog and Tier-1 knowledge base availability.
