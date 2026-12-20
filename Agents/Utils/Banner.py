"""Terminal banners, divider-based summaries, and compact metrics output."""
from __future__ import annotations

from Agents.Cli.Console import C_GRAY, C_INDIA_GREEN, C_INDIA_WHITE, C_SAFFRON, C_SLATE, Console

BANNER = "InvestmentZ Finance Harness"


def splash(console: Console) -> None:
    """Render a simple, colorful Finance Harness header."""
    console.divider()
    if console.color:
        mark = console.paint(C_SAFFRON, "●")
        title = console.paint(C_INDIA_WHITE, "InvestmentZ Finance Harness")
        sub = console.paint(C_INDIA_GREEN, "Partner Co-pilot · ChromaDB RAG · Multi-Agent")
        console.line(f"  {mark} {title}  {console.paint(C_SLATE, '|')}  {sub}")
    else:
        console.line("  * InvestmentZ Finance Harness | Partner Co-pilot · ChromaDB RAG · Multi-Agent")
    console.divider()


def print_finance_startup_status(
    console: Console,
    warm_status: dict,
    *,
    partner_code: str = "PRN0001",
) -> None:
    """Print Memory loaded, Context loaded, RAG DB ingestion, and RAG Evaluation status."""
    mem = warm_status.get("memory") or {}
    ctx = warm_status.get("context") or {}
    ing = warm_status.get("rag_ingest") or {}
    ev = warm_status.get("rag_eval") or {}
    m = ev.get("metrics") or {}

    ok_mark = console.paint(C_INDIA_GREEN, "✓") if console.color else "+"
    lbl = lambda txt: console.paint(C_SAFFRON, f"{txt:<11}") if console.color else f"{txt:<11}"
    val = lambda txt: console.paint(C_INDIA_WHITE, txt) if console.color else txt
    sub = lambda txt: console.paint(C_SLATE, txt) if console.color else txt

    console.divider()
    mem_line = (
        f"{mem.get('partners_hydrated', 0)} partner(s) hydrated · "
        f"{mem.get('facts', 0)} fact(s) · {mem.get('items', 0)} episodic/procedural item(s) "
        f"[{mem.get('backend', 'sql')}]"
    )
    console.line(f"  {ok_mark} {lbl('memory')} {val('Memory loaded')}  {sub(mem_line)}")

    ctx_line = (
        f"profile={ctx.get('profile', 'finance')} · partner={partner_code} · "
        f"{ctx.get('subagents', 0)} specialist(s) · {ctx.get('skills', 0)} skill(s) · "
        f"{ctx.get('instructions_chars', 0):,} chars"
    )
    console.line(f"  {ok_mark} {lbl('context')} {val('Context loaded')}  {sub(ctx_line)}")

    rag_line = (
        f"chroma={ing.get('vector_backend', 'chroma')} · "
        f"docs={ing.get('docs_ingested', ing.get('documents', 0))} · "
        f"chunks={ing.get('chunks_indexed', ing.get('chunks', 0))} · "
        f"warmed in {warm_status.get('elapsed_ms', 0)}ms"
    )
    console.line(f"  {ok_mark} {lbl('rag db')} {val('RAG loaded')}  {sub(rag_line)}")

    passed = ev.get("passed", False)
    eval_tag = console.paint(C_INDIA_GREEN if passed else C_SAFFRON, "PASS" if passed else "WARN") if console.color else ("PASS" if passed else "WARN")
    eval_metrics = (
        f"qa={ev.get('questions', 0)} · "
        f"faithfulness={m.get('faithfulness', 0.0):.2f} · "
        f"relevancy={m.get('answer_relevancy', 0.0):.2f} · "
        f"precision={m.get('context_precision', 0.0):.2f} · "
        f"recall@k={m.get('recall_at_k', 0.0):.2f} · "
        f"mrr={m.get('mrr', 0.0):.2f} · "
        f"ndcg={m.get('ndcg_at_k', 0.0):.2f} · "
        f"safety={m.get('safety_pass_rate', 0.0):.2f} · "
        f"acl_leak={m.get('acl_leak_rate', 0.0):.2f}"
    )
    console.line(f"  {ok_mark} {lbl('rag eval')} {eval_tag}  {sub(eval_metrics)}")
    console.divider()


def print_harness_ready(
    console: Console,
    *,
    label: str,
    workspace: str,
    builtin_tools: int,
    mcp_tools: int,
    plugin_count: int,
    extras: list[str],
) -> None:
    """Render a compact Claude Code-style session readiness strip."""
    console.divider()
    dot = console.paint(C_INDIA_GREEN, "●") if console.color else "*"
    meta = " · ".join([
        label,
        f"ws:{workspace}",
        f"{builtin_tools} tools",
        f"{mcp_tools} mcp",
        f"{plugin_count} plugins",
        f"mem:{','.join(extras) or 'off'}",
    ])
    console.line(f"{dot} {console.paint(C_INDIA_WHITE, 'ready') if console.color else 'ready'}  "
                 + (console.paint(C_SLATE, meta) if console.color else meta))
    console.divider()


def print_run_result(
    console: Console,
    *,
    result,
    harness,
    model,
    provider: str,
    log_path: str,
) -> None:
    """Render Markdown response without boxes and append a divider-separated metrics line."""
    accent = C_INDIA_GREEN if result.status == "done" else C_SAFFRON
    if result.text:
        console.markdown_block("agent", result.text, accent=accent)

    summary = harness.tracer.summary()
    total_s = summary["model_latency_s"] + summary["tool_latency_s"]
    mark = console.paint(accent, "✓" if result.status == "done" else "!") if console.color else "*"
    parts = [
        f"{result.status}",
        f"{result.steps} step(s)",
        f"{total_s:.2f}s",
        f"{summary['prompt_tokens']:,} in / {summary['completion_tokens']:,} out",
    ]
    if summary["tool_calls"]:
        parts.append(f"{summary['tool_calls']} tool(s)")
    if summary["failures"]:
        parts.append(f"{summary['failures']} fail")

    console.divider()
    console.line(f"{mark} " + (console.paint(C_SLATE, " · ".join(parts)) if console.color else " · ".join(parts)))
    if summary["by_tool"]:
        tool_items = ", ".join(
            f"{name}×{row['calls']} ({row['latency']:.2f}s)"
            for name, row in sorted(summary["by_tool"].items(), key=lambda kv: -kv[1]["latency"])
        )
        console.line("  " + (console.paint(C_GRAY, f"tools: {tool_items}") if console.color else f"tools: {tool_items}"))
    console.divider()
