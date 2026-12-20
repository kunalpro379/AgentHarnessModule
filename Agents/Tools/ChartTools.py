from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput

_CHART_TYPES = {
    "area": "generate_area_chart",
    "bar": "generate_bar_chart",
    "boxplot": "generate_boxplot_chart",
    "column": "generate_column_chart",
    "district_map": "generate_district_map",
    "dual_axes": "generate_dual_axes_chart",
    "fishbone": "generate_fishbone_diagram",
    "flow": "generate_flow_diagram",
    "funnel": "generate_funnel_chart",
    "histogram": "generate_histogram_chart",
    "line": "generate_line_chart",
    "liquid": "generate_liquid_chart",
    "map": "generate_map_chart",
    "mind_map": "generate_mind_map",
    "network": "generate_network_graph",
    "organization": "generate_organization_chart",
    "pie": "generate_pie_chart",
    "radar": "generate_radar_chart",
    "sankey": "generate_sankey_chart",
    "scatter": "generate_scatter_chart",
    "spreadsheet": "generate_spreadsheet_chart",
    "stream": "generate_stream_chart",
    "treemap": "generate_treemap_chart",
    "venn": "generate_venn_chart",
}

_RUNTIME_KEY = "antv_chart_client"


def _resolve_tool_name(chart_type: str) -> str:
    key = (chart_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    key = key.removeprefix("generate_").removesuffix("_chart").removesuffix("_diagram").removesuffix("_graph")
    if key in _CHART_TYPES:
        return _CHART_TYPES[key]
    # accept full tool names verbatim
    candidate = f"generate_{key}_chart"
    if candidate in _CHART_TYPES.values():
        return candidate
    known = ", ".join(sorted(_CHART_TYPES))
    raise ToolError(f"unknown chart_type {chart_type!r}; supported: {known}")


def _extra(ctx: ToolContext) -> dict:
    state = ctx.state
    extra = getattr(state, "extra", None)
    if extra is None:
        extra = {}
        try:
            state.extra = extra
        except Exception:
            pass
    return extra


def _get_client(ctx: ToolContext):
    extra = _extra(ctx)
    client = extra.get(_RUNTIME_KEY)
    if client is not None:
        return client

    from Agents.MCP.Servers import connect_server, load_server_configs
    from Agents.Utils.ResourceLoader import mcp_config_paths

    workspace = Path(ctx.workspace)
    cfg = None
    for candidate in mcp_config_paths(workspace):
        try:
            servers = load_server_configs(candidate)
        except Exception:
            continue
        if "antv-chart" in servers:
            cfg = servers["antv-chart"]
            break
    if cfg is None:
        raise ToolError(
            "antv-chart MCP server is not configured; add it to .agents/mcp.json "
            "(npx --yes @antv/mcp-server-chart)")
    client = connect_server("antv-chart", cfg, workspace=workspace)
    extra[_RUNTIME_KEY] = client
    return client


def _normalize_data(data: Any) -> Any:
    """Accept list-of-dicts or {fields, values} table and return AntV-friendly data."""
    if data is None:
        return None
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        fields = data.get("fields") or data.get("columns")
        values = data.get("values") or data.get("rows")
        if isinstance(fields, list) and isinstance(values, list):
            return [dict(zip([str(f) for f in fields], row if isinstance(row, list) else [row]))
                    for row in values]
        return data
    return data


def generate_chart(ctx: ToolContext, chart_type: str, data: Any = None,
                   title: str = "", width: int = 0, height: int = 0,
                   **kwargs: Any) -> ToolOutput:
    """Generate a chart image via the AntV chart MCP server and return its URL.

    Use this whenever the user asks to visualize, chart, graph, or plot data.
    Pick chart_type from: bar, column, line, area, scatter, pie, radar,
    funnel, treemap, sankey, stream, histogram, boxplot, heatmap-style,
    dual_axes, liquid, venn, mind_map, network, organization, flow,
    district_map, spreadsheet, map.

    Args:
        chart_type: Chart kind, e.g. 'bar', 'line', 'pie', 'scatter'.
        data: Rows as a list of objects (e.g. [{"category": "A", "value": 10}])
            or a table {"fields": [...], "values": [[...], ...]}.
        title: Chart title.
        width/height: Optional pixel size overrides.
        kwargs: Any extra chart-specific options forwarded to the MCP tool
            (e.g. group=true, stack=false, axisXTitle, palette, theme).
    """
    tool_name = _resolve_tool_name(chart_type)
    arguments: dict[str, Any] = dict(kwargs)
    normalized = _normalize_data(data)
    if normalized is not None:
        arguments.setdefault("data", normalized)
    if title:
        arguments.setdefault("title", title)
    if width:
        arguments.setdefault("width", int(width))
    if height:
        arguments.setdefault("height", int(height))

    client = _get_client(ctx)
    result = client.call_tool(tool_name, arguments)
    text = result if isinstance(result, str) else json.dumps(result, default=str)
    return ToolOutput(
        f"{tool_name} -> {text}\n\n"
        "If the result contains an image URL, embed it in your reply as "
        "markdown: ![chart](URL). Always pair the chart with a markdown "
        "table of the underlying numbers and 2-5 numeric insights.")


def register_chart_tools(registry) -> None:
    registry.register(generate_chart, name="generate_chart", risk=Risk.EXTERNAL)
