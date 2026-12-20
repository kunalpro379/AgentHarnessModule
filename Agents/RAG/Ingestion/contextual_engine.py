"""Contextual, data-type-aware chunking.

Detects the data type of an upload and produces ``StagedChunk`` records that the
admin can review before anything is embedded:

* PDF / DOCX / MD / TXT -> heading-aware text chunks and table row-group chunks
* CSV / XLSX            -> table summary chunk + schema-aware row-group chunks
* JSON                  -> one chunk per logical object, with ``json_path`` and parent links

Every chunk keeps three separate things: the original ``content`` (never rewritten),
a ``context_prefix`` (document -> section path) and the embedding input
(``embed_text()`` = prefix + content). Only chunks with ``included=True`` are embedded.
"""
from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from Agents.RAG.Domain.models import ParsedPage

TEXT_WORDS = 450          # target words per text chunk
ROW_GROUP = 25            # rows per tabular chunk
MAX_AUTO_INCLUDE_ROWS = 500   # larger sheets: summary only by default (query via SQL instead)
MAX_JSON_CHUNKS = 2000

_ROW = re.compile(r"^\s*\|.*\|\s*$")
_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


@dataclass
class StagedChunk:
    id: str
    index: int
    data_type: str                  # unstructured | structured_table | table_summary | json_object
    content_type: str               # text | table | sheet_summary | row_group | json
    content: str
    page: int = 1
    section_path: List[str] = field(default_factory=list)
    parent_id: str = ""
    included: bool = True
    exclude_reason: str = ""
    token_count: int = 0
    start: Optional[int] = None     # character span inside the rendered markdown (for highlighting)
    end: Optional[int] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def context_prefix(self) -> str:
        return " > ".join(p for p in self.section_path if p)

    def embed_text(self) -> str:
        parts = [f"Context: {self.context_prefix}"] if self.context_prefix else []
        if self.meta.get("llm_context"):
            parts.append(f"About this passage: {self.meta['llm_context']}")
        parts.append(self.content)
        return "\n".join(parts)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["context_prefix"] = self.context_prefix
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StagedChunk":
        names = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in names})


def _cid() -> str:
    return f"c_{uuid.uuid4().hex[:10]}"


def _tokens(text: str) -> int:
    return max(1, len(text.split()))


def _locate(markdown: str, content: str, cursor: int) -> Tuple[Optional[int], Optional[int], int]:
    """Find ``content`` in the rendered markdown at/after ``cursor`` for viewer highlighting."""
    probe = content.strip()
    if not probe or not markdown:
        return None, None, cursor
    at = markdown.find(probe, cursor)
    if at < 0:
        at = markdown.find(probe[:80])
    if at < 0:
        return None, None, cursor
    return at, at + len(probe), max(cursor, at + 1)


# --------------------------------------------------------------------------- markdown tables
def _cells(line: str) -> List[str]:
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def split_blocks(text: str) -> List[Tuple[str, str]]:
    """Split text into ('table'|'text', block) keeping GFM tables whole."""
    lines = text.splitlines()
    out: List[Tuple[str, str]] = []
    buf: List[str] = []
    i = 0

    def flush() -> None:
        body = "\n".join(buf).strip()
        buf.clear()
        if body:
            out.append(("text", body))

    while i < len(lines):
        if _ROW.match(lines[i]) and i + 1 < len(lines) and _SEP.match(lines[i + 1]):
            flush()
            j = i
            while j < len(lines) and _ROW.match(lines[j]):
                j += 1
            out.append(("table", "\n".join(lines[i:j])))
            i = j
        else:
            buf.append(lines[i])
            i += 1
    flush()
    return out


def _table_groups(table_md: str) -> Tuple[List[str], List[List[str]]]:
    rows = [r for r in table_md.splitlines() if not _SEP.match(r)]
    header = _cells(rows[0]) if rows else []
    body = [_cells(r) for r in rows[1:]]
    return header, body


def _render_rows(header: List[str], rows: List[List[str]]) -> str:
    lines = []
    for r in rows:
        r = r + [""] * (len(header) - len(r))
        lines.append("; ".join(f"{h or f'col_{i + 1}'}: {v}" for i, (h, v) in enumerate(zip(header, r)) if v != ""))
    return "\n".join(lines)


# --------------------------------------------------------------------------- documents
def chunk_pages(pages: List[ParsedPage], *, title: str, markdown: str = "") -> List[StagedChunk]:
    """Heading-aware text chunks + table chunks, with page numbers and hierarchy."""
    chunks: List[StagedChunk] = []
    cursor = 0
    for page in pages:
        path = [title, page.section_heading] if page.section_heading else [title]
        words: List[str] = []
        count = 0

        def add(content: str, ctype: str, dtype: str, meta: Optional[Dict[str, Any]] = None) -> None:
            nonlocal cursor
            content = content.strip()
            if not content:
                return
            s, e, cursor = _locate(markdown, content, cursor)
            chunks.append(StagedChunk(
                id=_cid(), index=len(chunks) + 1, data_type=dtype, content_type=ctype,
                content=content, page=page.page_number, section_path=list(path),
                parent_id=f"sec::{page.section_heading}", token_count=_tokens(content),
                start=s, end=e, meta=meta or {},
            ))

        def flush_text() -> None:
            nonlocal words, count
            if words:
                add("\n\n".join(words), "text", "unstructured")
            words, count = [], 0

        for kind, block in split_blocks(page.text):
            if kind == "table":
                flush_text()
                header, body = _table_groups(block)
                if not body:
                    add(block, "text", "unstructured")
                    continue
                for g in range(0, len(body), ROW_GROUP):
                    grp = body[g:g + ROW_GROUP]
                    md = "\n".join(
                        ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
                        + ["| " + " | ".join(r) + " |" for r in grp]
                    )
                    add(md, "table", "structured_table",
                        {"columns": header, "row_start": g + 1, "row_end": g + len(grp), "row_count": len(body)})
                continue
            for para in re.split(r"\n{2,}", block):
                w = len(para.split())
                if count and count + w > TEXT_WORDS:
                    flush_text()
                words.append(para.strip())
                count += w
        flush_text()
    return chunks


def chunk_tabular(blob: bytes, suffix: str, *, title: str) -> Tuple[str, List[StagedChunk]]:
    """Schema-aware chunks for spreadsheets (one summary + row groups per detected table).

    Tables come from the shared cell reader (merged headers, title rows, several tables per sheet, totals rows
    left out), so these chunks describe exactly the tables the DataEngine stores.
    """
    from Agents.RAG.Ingestion.spreadsheet import read_workbook, unique_columns

    wb = read_workbook(blob, suffix)
    notes: Dict[str, List[str]] = {}
    for sh, text in wb.notes:
        notes.setdefault(sh, []).append(text)
    md_parts: List[str] = []
    chunks: List[StagedChunk] = []
    for t in wb.tables:
        sheet = t.label
        header = unique_columns(t.columns)
        rows = [r + [""] * (len(header) - len(r)) for r in t.rows]
        path = [title, str(sheet)]
        md_parts.append(f"## {sheet}\n\n| " + " | ".join(header) + " |\n|" + "---|" * len(header) + "\n"
                        + "\n".join("| " + " | ".join(r) + " |" for r in rows[:2000]))
        parent = f"sheet::{sheet}"
        sample = _render_rows(header, rows[:3])
        extra = " ".join(notes.pop(t.sheet, []))[:400]
        summary = (f"Sheet '{sheet}' in {title}: {len(rows)} rows, {len(header)} columns.\n"
                   f"Columns: {', '.join(header)}.\n" + (f"Notes: {extra}\n" if extra else "") + f"Sample:\n{sample}")
        chunks.append(StagedChunk(
            id=_cid(), index=len(chunks) + 1, data_type="table_summary", content_type="sheet_summary",
            content=summary, section_path=path, parent_id=parent, token_count=_tokens(summary),
            meta={"sheet": str(sheet), "columns": header, "row_count": len(rows)},
        ))
        auto = len(rows) <= MAX_AUTO_INCLUDE_ROWS
        for g in range(0, len(rows), ROW_GROUP):
            grp = rows[g:g + ROW_GROUP]
            content = _render_rows(header, grp)
            chunks.append(StagedChunk(
                id=_cid(), index=len(chunks) + 1, data_type="structured_table", content_type="row_group",
                content=content, section_path=path, parent_id=parent, token_count=_tokens(content),
                included=auto, exclude_reason="" if auto else "Large sheet: use SQL/dataset queries for rows",
                meta={"sheet": str(sheet), "columns": header, "row_start": g + 1, "row_end": g + len(grp),
                      "row_count": len(rows)},
            ))
    return "\n\n".join(md_parts), chunks


def chunk_json(blob: bytes, *, title: str) -> Tuple[str, List[StagedChunk]]:
    """Object-aware chunks; each keeps its ``json_path`` and parent chunk id."""
    data = json.loads(blob.decode("utf-8", errors="replace"))
    chunks: List[StagedChunk] = []

    def label(node: Dict[str, Any]) -> str:
        for k in ("name", "title", "id", "label"):
            if k in node and not isinstance(node[k], (dict, list)):
                return f"{k}={node[k]}"
        return ""

    def walk(node: Any, path: str, parent: str, trail: List[str]) -> None:
        if len(chunks) >= MAX_JSON_CHUNKS:
            return
        if isinstance(node, dict):
            scalars = {k: v for k, v in node.items() if not isinstance(v, (dict, list))}
            here = parent
            sub = trail + ([label(node)] if label(node) else [])
            if scalars:
                content = "\n".join(f"{k}: {v}" for k, v in scalars.items())
                cid = _cid()
                chunks.append(StagedChunk(
                    id=cid, index=len(chunks) + 1, data_type="json_object", content_type="json",
                    content=content, section_path=[title, path] + [s for s in sub if s],
                    parent_id=parent, token_count=_tokens(content), meta={"json_path": path},
                ))
                here = cid
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    walk(v, f"{path}.{k}", here, sub)
        elif isinstance(node, list):
            if node and all(not isinstance(x, (dict, list)) for x in node):
                content = ", ".join(str(x) for x in node[:200])
                chunks.append(StagedChunk(
                    id=_cid(), index=len(chunks) + 1, data_type="json_object", content_type="json",
                    content=f"{path}: {content}", section_path=[title, path], parent_id=parent,
                    token_count=_tokens(content), meta={"json_path": path},
                ))
            else:
                for i, item in enumerate(node):
                    walk(item, f"{path}[{i}]", parent, trail)

    walk(data, "$", "root", [])
    return json.dumps(data, indent=2, ensure_ascii=False)[:2_000_000], chunks


# --------------------------------------------------------------------------- exclusion by prompt
_LEAD = re.compile(r"^(please\s+)?(do\s*not|don'?t|dont|never)?\s*(insert|index|store|add|include|ingest|keep|save)?\s*"
                   r"(this|these|the|any|all)?\s*(part|parts|section|sections|content)?\s*"
                   r"(about|on|of|containing|mentioning|for)?\s*", re.I)
_PAGE = re.compile(r"\bpages?\s+(\d+)(?:\s*(?:-|to|–)\s*(\d+))?", re.I)


def apply_exclude_prompt(chunks: List[StagedChunk], prompt: str) -> Dict[str, Any]:
    """Mark chunks as excluded using plain-language rules.

    Understands: ``page 3``, ``pages 2-5``, ``tables``, ``section <name>``, and keywords/phrases
    separated by commas, semicolons or new lines. Matching chunks get ``included=False``.
    """
    text = (prompt or "").strip()
    if not text:
        return {"excluded": 0, "rules": []}
    rules: List[str] = []
    pages: List[Tuple[int, int]] = []
    sections: List[str] = []
    terms: List[str] = []
    tables = False
    for seg in re.split(r"[;\n]+|,(?![^(]*\))", text):
        seg = seg.strip().strip(".")
        if not seg:
            continue
        for m in _PAGE.finditer(seg):
            a = int(m.group(1))
            pages.append((a, int(m.group(2) or a)))
        low = seg.lower()
        if re.search(r"\btables?\b", low) and not _PAGE.search(seg):
            tables = True
            continue
        m = re.search(r"\bsections?\s+[\"']?(.+?)[\"']?$", seg, re.I)
        if m and not _PAGE.search(seg):
            sections.append(m.group(1).lower())
            continue
        if _PAGE.search(seg):
            continue
        term = _LEAD.sub("", seg).strip(" \"'")
        if term:
            terms.append(term.lower())
    n = 0
    for c in chunks:
        if not c.included:
            continue
        hay = (c.content + " " + c.context_prefix).lower()
        reason = ""
        for a, b in pages:
            if a <= c.page <= b:
                reason = f"page {a}" if a == b else f"pages {a}-{b}"
        if not reason and tables and c.data_type in ("structured_table",):
            reason = "tables"
        if not reason:
            for s in sections:
                if s in c.context_prefix.lower():
                    reason = f"section '{s}'"
                    break
        if not reason:
            for t in terms:
                if t in hay:
                    reason = f"mentions '{t}'"
                    break
        if reason:
            c.included = False
            c.exclude_reason = f"Excluded by prompt: {reason}"
            n += 1
    rules = ([f"pages {a}-{b}" for a, b in pages] + (["tables"] if tables else [])
             + [f"section {s}" for s in sections] + [f"keyword {t}" for t in terms])
    return {"excluded": n, "rules": rules}


# --------------------------------------------------------------------------- quality validation
MIN_WORDS = 3
MAX_TOKENS = 1200


def validate_chunks(chunks: List[StagedChunk]) -> Dict[str, int]:
    """Exclude duplicates and fragments, flag oversized chunks. Returns counts."""
    seen: Dict[str, int] = {}
    dup = short = long_ = 0
    for c in chunks:
        norm = re.sub(r"\W+", " ", c.content.lower()).strip()
        warnings: List[str] = []
        if len(norm.split()) < MIN_WORDS:
            if c.included:
                c.included, c.exclude_reason = False, "Too short to be useful"
            short += 1
        elif norm in seen:
            if c.included:
                c.included, c.exclude_reason = False, f"Duplicate of chunk #{seen[norm]}"
            dup += 1
        else:
            seen[norm] = c.index
        if c.token_count > MAX_TOKENS:
            warnings.append("very long chunk")
            long_ += 1
        if warnings:
            c.meta["warnings"] = warnings
    return {"duplicates": dup, "too_short": short, "oversized": long_}


# --------------------------------------------------------------------------- LLM context enrichment
_FACT = re.compile(r"\b(?:\d[\d,.%]*|[A-Z][a-zA-Z]{2,})\b")


def context_is_supported(context: str, source_text: str) -> bool:
    """Reject generated context that introduces numbers or names absent from the source."""
    allowed = source_text.lower()
    words = context.split()
    for i, tok in enumerate(words):
        for m in _FACT.findall(tok):
            if i == 0 and not m[0].isdigit():
                continue
            if m.lower() not in allowed:
                return False
    return True


def enrich_chunks(chunks: List[StagedChunk], complete: Any, *, title: str, limit: int = 300) -> Dict[str, int]:
    """Add a short, validated situating sentence to each included chunk.

    ``complete(prompt) -> str`` is any LLM call. The original content is never changed; the
    sentence goes to ``meta['llm_context']`` and is only used in the embedding input.
    """
    done = rejected = failed = 0
    for c in [x for x in chunks if x.included][:limit]:
        prompt = (
            "Write ONE sentence (max 30 words) that situates the passage below inside its document, "
            "to help search. Use only facts present in the passage, title or section path. "
            "Do not add numbers or names that are not there. Output the sentence only.\n\n"
            f"Document: {title}\nSection: {c.context_prefix}\n\nPassage:\n{c.content[:1800]}"
        )
        try:
            out = " ".join(str(complete(prompt)).split()).strip(" \"'")
        except Exception:
            failed += 1
            continue
        if not out or len(out.split()) > 40 or not context_is_supported(out, f"{c.content} {c.context_prefix} {title}"):
            rejected += 1
            continue
        c.meta["llm_context"] = out
        done += 1
    return {"enriched": done, "rejected": rejected, "failed": failed}
