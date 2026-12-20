# agentverse/observability

Tracing, metrics, logging — all subscribed to the EventBus automatically.

| File | Contents |
|---|---|
| `tracing.py` | `Tracer` + `Span` — OTel-compatible span tree (run → node → llm/tool/retrieval). |
| `metrics.py` | `Metrics` — counters/histograms/gauges + domain helpers (`llm_call`, `tool_call`, `retrieval`, `agent_run`). |
| `logging.py` | `AgentLogger` — structured logs with bound run/agent/node/trace context. |

Design: components emit `AgentEvent`s; these subscribers consume them.
Zero instrumentation code inside patterns/tools.
