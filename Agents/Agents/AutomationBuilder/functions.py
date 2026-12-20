"""Deterministic node functions for automation graphs.

Registry name -> ``fn(input_text, params) -> str``. Also resolves dotted
import paths ``"package.module.func"``.
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any, Callable

Fn = Callable[[str, dict[str, Any]], str]
FUNCTION_REGISTRY: dict[str, Fn] = {}


def register_function(name: str | None = None):
    def deco(fn: Fn) -> Fn:
        FUNCTION_REGISTRY[name or fn.__name__] = fn
        return fn
    return deco


def _dotted_get(path: str) -> Any:
    module_name, _, attr = path.rpartition(".")
    if not module_name:
        return FUNCTION_REGISTRY.get(path)
    module = importlib.import_module(module_name)
    obj = module
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj


def resolve(dotted: str) -> Fn:
    fn = _dotted_get((dotted or "").strip())
    if not callable(fn):
        raise ValueError(
            f"unknown function {dotted!r}; registered: "
            f"{sorted(FUNCTION_REGISTRY)}")
    return fn


# ------------------------------------------------------------- builtins

@register_function("echo")
def echo(text: str, params: dict) -> str:
    return text


@register_function("uppercase")
def uppercase(text: str, params: dict) -> str:
    return text.upper()


@register_function("lowercase")
def lowercase(text: str, params: dict) -> str:
    return text.lower()


@register_function("strip")
def strip_text(text: str, params: dict) -> str:
    return text.strip()


@register_function("write_file")
def write_file(text: str, params: dict) -> str:
    path = params.get("path") or params.get("file")
    if not path:
        raise ValueError("write_file requires params.path")
    target = Path(str(path))
    if not target.is_absolute():
        ws = params.get("workspace")
        target = (Path(ws) / target) if ws else target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return f"wrote {len(text)} chars to {target}"


@register_function("append_file")
def append_file(text: str, params: dict) -> str:
    path = params.get("path") or params.get("file")
    if not path:
        raise ValueError("append_file requires params.path")
    target = Path(str(path))
    if not target.is_absolute():
        ws = params.get("workspace")
        target = (Path(ws) / target) if ws else target
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    return f"appended to {target}"


@register_function("json_extract")
def json_extract(text: str, params: dict) -> str:
    path = str(params.get("path") or params.get("key") or "")
    data = json.loads(text)
    cur: Any = data
    for part in [p for p in path.split(".") if p]:
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            cur = cur[int(part)]
        else:
            raise KeyError(f"cannot resolve {path!r} at {part!r}")
    return cur if isinstance(cur, str) else json.dumps(cur, indent=2)


@register_function("template")
def template(text: str, params: dict) -> str:
    tpl = str(params.get("template") or params.get("format") or "{input}")
    return tpl.replace("{input}", text)


@register_function("notify_log")
def notify_log(text: str, params: dict) -> str:
    log_path = params.get("log_path")
    if log_path:
        target = Path(str(log_path))
    else:
        from Agents.Paths import agents_dir
        target = agents_dir() / "automations" / "run.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    return f"logged to {target}"


@register_function("truncate")
def truncate(text: str, params: dict) -> str:
    n = int(params.get("chars", params.get("max_chars", 2000)))
    return text if len(text) <= n else text[:n] + f"\n[... {len(text) - n} chars truncated]"


# ------------------------------------------------------------- stocks

def _yahoo_daily(symbol: str, days: int = 120) -> list[dict]:
    """Fetch daily OHLCV from Yahoo Finance chart API (no key needed).

    Returns oldest->newest rows with date/open/high/low/close/volume.
    """
    import json as _json
    import urllib.parse
    import urllib.request
    from datetime import datetime, timezone
    sym = symbol.strip().upper()
    if ".NS" in sym or ".BO" in sym:
        pass  # keep exchange suffix as-is
    elif sym.isalpha() and len(sym) <= 5:
        sym = sym  # Yahoo accepts plain tickers for US listings
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(sym)}?range=1y&interval=1d")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = _json.loads(resp.read(5_000_000).decode("utf-8", "replace"))
    result = (data.get("chart") or {}).get("result") or []
    if not result:
        err = ((data.get("chart") or {}).get("error") or {})
        raise ValueError(f"no yahoo data for {symbol!r}: {err.get('description', 'unknown')}")
    r = result[0]
    ts = (r.get("timestamp") or [])[-days * 2:]
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    closes = q.get("close") or []
    opens = q.get("open") or []
    highs = q.get("high") or []
    lows = q.get("low") or []
    vols = q.get("volume") or []
    # quote arrays align with timestamp array; use the tail window
    n = min(len(ts), len(closes))
    out = []
    for i in range(max(0, n - days), n):
        c = closes[i]
        if c is None:
            continue
        d = datetime.fromtimestamp(ts[i], tz=timezone.utc).date().isoformat()
        out.append({
            "date": d,
            "open": opens[i] if i < len(opens) and opens[i] is not None else c,
            "high": highs[i] if i < len(highs) and highs[i] is not None else c,
            "low": lows[i] if i < len(lows) and lows[i] is not None else c,
            "close": float(c),
            "volume": float(vols[i]) if i < len(vols) and vols[i] else 0.0,
        })
    if not out:
        raise ValueError(f"empty price series for {symbol!r}")
    return out


def _sma(vals: list[float], n: int) -> float:
    return sum(vals[-n:]) / n if len(vals) >= n else sum(vals) / len(vals)


def _rsi(closes: list[float], n: int = 14) -> float:
    if len(closes) < n + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[-n:]) / n
    al = sum(losses[-n:]) / n
    if al == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + ag / al)


def _pct(a: float, b: float) -> float:
    return (a - b) / b * 100.0 if b else 0.0


@register_function("stock_report")
def stock_report(text: str, params: dict) -> str:
    """Fetch daily prices, compute trend indicators, return a markdown report."""
    import re as _re
    raw = params.get("symbols") or params.get("tickers") or text or ""
    if isinstance(raw, list):
        symbols = [str(s) for s in raw]
    else:
        symbols = [s for s in _re.findall(r"[A-Za-z][A-Za-z0-9.\-]{0,9}", str(raw))
                   if len(s) >= 1][: params.get("max_symbols", 8) or 8]
    # drop common non-ticker words
    symbols = [s for s in symbols
               if s.lower() not in {"the", "and", "for", "with", "stock", "stocks",
                                    "market", "price", "analyze", "analysis"}]
    if not symbols:
        symbols = ["AAPL", "MSFT", "GOOGL"]
    days = int(params.get("days", 120))

    lines = ["# Stock Market Analysis", ""]
    lines.append(f"Symbols: {', '.join(symbols)}  ·  window: {days} trading days")
    lines.append("")
    lines.append("| Symbol | Last | 1D % | 1W % | 1M % | SMA20 | SMA50 | RSI(14) | Trend |")
    lines.append("|---|---|---|---|---|---|---|---|---|")

    trends = []
    errors = []
    for sym in symbols:
        try:
            rows = _yahoo_daily(sym, days)
        except Exception as exc:
            errors.append(f"{sym}: {exc}")
            continue
        closes = [r["close"] for r in rows]
        last = closes[-1]
        prev = closes[-2] if len(closes) > 1 else last
        w_ago = closes[-6] if len(closes) >= 6 else closes[0]
        m_ago = closes[-22] if len(closes) >= 22 else closes[0]
        sma20, sma50 = _sma(closes, 20), _sma(closes, 50)
        rsi = _rsi(closes)
        up = last > sma20 > sma50
        down = last < sma20 < sma50
        trend = "BULLISH" if up else ("BEARISH" if down else "NEUTRAL")
        trends.append(trend)
        lines.append(
            f"| {sym} | {last:.2f} | {_pct(last, prev):+.2f}% "
            f"| {_pct(last, w_ago):+.2f}% | {_pct(last, m_ago):+.2f}% "
            f"| {sma20:.2f} | {sma50:.2f} | {rsi:.1f} | {trend} |")

    lines.append("")
    lines.append("## Analysis")
    bull = trends.count("BULLISH")
    bear = trends.count("BEARISH")
    neut = trends.count("NEUTRAL")
    if trends:
        if bull > bear and bull >= neut:
            lines.append(f"Market tone is **BULLISH** ({bull} bullish / {bear} bearish / {neut} neutral). "
                         "Prices are trading above rising medium-term averages — momentum favors upside, "
                         "though overbought RSI readings (>70) warn of short-term pullback risk.")
        elif bear > bull and bear >= neut:
            lines.append(f"Market tone is **BEARISH** ({bull} bullish / {bear} bearish / {neut} neutral). "
                         "Prices sit below declining averages — downside momentum dominates; watch for "
                         "oversold RSI (<30) reversal setups.")
        else:
            lines.append(f"Market tone is **NEUTRAL/MIXED** ({bull} bullish / {bear} bearish / {neut} neutral). "
                         "No clear directional consensus — range-bound conditions likely; trade smaller "
                         "size or wait for a breakout.")
    for sym_err in errors:
        lines.append(f"- ⚠ {sym_err}")
    lines.append("")
    lines.append("_Data: Yahoo Finance daily OHLCV. Indicators are descriptive, not financial advice._")
    return "\n".join(lines)
