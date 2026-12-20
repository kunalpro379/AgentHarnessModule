"""Silver layer: normalize column names, infer types, score confidence. Never silently guesses."""
from __future__ import annotations

import hashlib
import re
from typing import List, Tuple

import pandas as pd

_NUM_STRIP = re.compile(r"[,\s₹$€£`]|rs\.?|inr|usd", re.I)
_DATE_LIKE = re.compile(r"^\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|"
                        r"\d{1,2}[ -][A-Za-z]{3,9}[ -,]+\d{2,4}|[A-Za-z]{3,9}[ -]\d{1,2},?[ -]\d{4})\s*$")


def normalize_column_names(names: List[object]) -> List[str]:
    out: List[str] = []
    seen: dict[str, int] = {}
    for i, raw in enumerate(names, start=1):
        s = re.sub(r"[^0-9a-zA-Z]+", "_", str(raw or "").strip().lower()).strip("_")
        if not s or s.startswith("unnamed"):
            s = f"col_{i}"
        if s[0].isdigit():
            s = "c_" + s
        n = seen.get(s, 0)
        seen[s] = n + 1
        out.append(s if n == 0 else f"{s}_{n + 1}")
    return out


def _to_number(series: pd.Series) -> Tuple[pd.Series, float]:
    text = series.astype("string").str.strip()
    neg = text.str.match(r"^\(.*\)$", na=False)
    cleaned = text.str.replace(r"^\((.*)\)$", r"\1", regex=True).str.replace(_NUM_STRIP, "", regex=True)
    pct = cleaned.str.endswith("%", na=False)
    cleaned = cleaned.str.rstrip("%")
    nums = pd.to_numeric(cleaned, errors="coerce")
    nums = nums.where(~neg, -nums)
    nonblank = text.notna() & (text != "") & (text != "-")
    ok = float(nums[nonblank].notna().mean()) if nonblank.any() else 0.0
    return nums, ok if not pct.any() else min(ok, 0.99)


def _infer_column(series: pd.Series) -> Tuple[pd.Series, str]:
    if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
        if pd.api.types.is_bool_dtype(series):
            return series, "boolean"
        if pd.api.types.is_integer_dtype(series):
            return series, "integer"
        if pd.api.types.is_float_dtype(series):
            return series, "double"
        if pd.api.types.is_datetime64_any_dtype(series):
            return series, "timestamp"
        return series.astype("string"), "string"
    s = series.astype("string").str.strip().replace({"": pd.NA, "-": pd.NA, "nan": pd.NA, "None": pd.NA, "NULL": pd.NA})
    nonnull = s.dropna()
    if nonnull.empty:
        return s, "string"
    if float(nonnull.str.match(_DATE_LIKE).mean()) >= 0.8:
        iso = float(nonnull.str.match(r"^\d{4}-\d{2}-\d{2}").mean()) >= 0.99
        kwargs = {"format": "ISO8601"} if iso else {"dayfirst": True}   # ISO is unambiguous; others read day-first
        parsed = pd.to_datetime(nonnull, errors="coerce", **kwargs)
        if float(parsed.notna().mean()) >= 0.8:
            return pd.to_datetime(s, errors="coerce", **kwargs), "timestamp"
    nums, ok = _to_number(s)
    if ok >= 0.8:
        non_na = nums.dropna()
        if len(non_na) and (non_na == non_na.round()).all() and non_na.abs().max() < 2**53:
            return nums.astype("Int64"), "integer"
        return nums.astype("float64"), "double"
    return s, "string"


def to_silver(df: pd.DataFrame) -> Tuple[pd.DataFrame, float, List[str]]:
    """Return (clean dataframe, confidence 0..1, warnings)."""
    warnings: List[str] = []
    df = df.copy()
    df.columns = normalize_column_names(list(df.columns))
    original_cols = len(df.columns)
    df = df.dropna(how="all")
    df = df.loc[:, ~df.isna().all()]
    dropped = original_cols - len(df.columns)
    if df.empty:
        return df, 0.0, ["table has no data after cleaning"]
    cols = {}
    for c in df.columns:
        cols[c], _ = _infer_column(df[c])
    clean = pd.DataFrame(cols).reset_index(drop=True)
    fill = float(1 - clean.isna().to_numpy().mean())
    generic = sum(1 for c in clean.columns if re.fullmatch(r"(col|c)_\d+", c)) / max(1, len(clean.columns))
    confidence = max(0.0, min(1.0, fill * (1 - 0.5 * generic)))
    if dropped:
        confidence *= 1 - dropped / max(1, original_cols)
        warnings.append(f"{dropped} empty column(s) were dropped")
    if generic:
        warnings.append(f"{generic:.0%} of columns have no header; names were generated")
    if fill < 0.6:
        warnings.append(f"table is sparse ({fill:.0%} cells filled)")
    if len(clean) < 2:
        confidence = min(confidence, 0.6)
        warnings.append("table has fewer than 2 rows")
    return clean, round(confidence, 3), warnings


def dtype_label(series: pd.Series) -> str:
    _, label = _infer_column(series)
    return label


def schema_hash(df: pd.DataFrame) -> str:
    sig = "|".join(f"{c}:{dtype_label(df[c])}" for c in df.columns)
    return hashlib.sha256(sig.encode()).hexdigest()[:16]


def frame_hash(df: pd.DataFrame) -> str:
    return hashlib.sha256(pd.util.hash_pandas_object(df.astype("string"), index=False).values.tobytes()).hexdigest()
