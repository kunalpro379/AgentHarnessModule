"""Read access to ingested documents (rendered markdown, tables, original file).

Used by the document viewer API and by the agent's read_document / document_tables tools,
so one access rule applies everywhere: administrators see everything; a partner sees
approved shared documents they are entitled to, plus their own private uploads.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from Agents.RAG.Ingestion.vault import LocalArtifactVault

_ROW = re.compile(r"^\s*\|(.*)\|\s*$")
_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_NUM = re.compile(r"^\(?[-+]?[₹$€£]?\s*[\d,]*\.?\d+\s*(%|cr|crore|l|lakh|lakhs|k|m|bn)?\)?$", re.I)


def _cells(line: str) -> List[str]:
    m = _ROW.match(line)
    inner = m.group(1) if m else line.strip().strip("|")
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", inner)]


def to_number(v: str) -> Optional[float]:
    """Parse '₹1,23,450', '18.4%', '(1,200)', '4.8 Cr', '12 L' into a float (rupees/units)."""
    s = str(v).strip()
    if not s or not _NUM.match(s.replace(" ", "")):
        return None
    neg = s.startswith("(") and s.endswith(")")
    unit = (re.search(r"(cr|crore|lakhs|lakh|l|k|m|bn|%)\s*\)?$", s, re.I) or [None])[0]
    num = re.sub(r"[^\d.\-+]", "", s.replace(",", ""))
    try:
        x = float(num)
    except ValueError:
        return None
    mult = {"cr": 1e7, "crore": 1e7, "l": 1e5, "lakh": 1e5, "lakhs": 1e5, "k": 1e3, "m": 1e6, "bn": 1e9}
    if unit:
        x *= mult.get(unit.lower().strip(") "), 1)
    return -x if neg else x


def markdown_tables(md: str, *, max_tables: int = 50, max_rows: int = 500) -> List[Dict[str, Any]]:
    """GFM tables in document order, with the nearest preceding heading as title."""
    tables: List[Dict[str, Any]] = []
    lines = md.splitlines()
    heading = ""
    i = 0
    while i < len(lines) and len(tables) < max_tables:
        line = lines[i]
        if line.lstrip().startswith("#"):
            heading = line.lstrip("# ").strip()
        if _ROW.match(line) and i + 1 < len(lines) and _SEP.match(lines[i + 1]):
            cols = _cells(line)
            rows: List[Dict[str, Any]] = []
            j = i + 2
            while j < len(lines) and _ROW.match(lines[j]):
                vals = _cells(lines[j])
                vals += [""] * (len(cols) - len(vals))
                rows.append({c or f"col_{k + 1}": vals[k] for k, c in enumerate(cols)})
                j += 1
            cols = [c or f"col_{k + 1}" for k, c in enumerate(cols)]
            numeric = [c for c in cols if rows and sum(to_number(r[c]) is not None for r in rows) >= max(1, int(0.6 * len(rows)))]
            tables.append(
                {
                    "index": len(tables),
                    "title": heading or f"Table {len(tables) + 1}",
                    "columns": cols,
                    "numeric_columns": numeric,
                    "row_count": len(rows),
                    "rows": rows[:max_rows],
                }
            )
            i = j
            continue
        i += 1
    return tables


class DocumentLibrary:
    def __init__(self, knowledge_repo: Any, vault: LocalArtifactVault, acl_filter: Any) -> None:
        self.repo = knowledge_repo
        self.vault = vault
        self.acl = acl_filter

    # ------------------------------------------------------------- access rule
    def can_read(self, doc: Dict[str, Any], *, partner: Any = None, is_admin: bool = False) -> bool:
        if is_admin:
            return True
        if partner is None:
            return False
        owner = str(doc.get("owner_partner_id") or "")
        if owner:
            return owner == partner.partner_id and doc.get("approval_status") in ("approved", "processing", "failed")
        return bool(self.acl.is_document_authorized(doc, partner, date.today().isoformat()))

    def get(self, document_id: str, *, partner: Any = None, is_admin: bool = False) -> Optional[Dict[str, Any]]:
        for d in self.repo.list_documents():
            if str(d["id"]) == document_id:
                return d if self.can_read(d, partner=partner, is_admin=is_admin) else None
        return None

    def list_visible(self, *, partner: Any = None, is_admin: bool = False, query: str = "") -> List[Dict[str, Any]]:
        q = query.strip().lower()
        out = []
        for d in self.repo.list_documents():
            if d.get("approval_status") == "retired" and not is_admin:
                continue
            if not self.can_read(d, partner=partner, is_admin=is_admin):
                continue
            if q and q not in f"{d.get('title')} {d.get('doc_key')} {d.get('doc_type')}".lower():
                continue
            out.append(d)
        return out

    # ---------------------------------------------------------------- content
    def content(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        info = self.vault.read_markdown(str(doc.get("vault_path") or ""))
        md = info["markdown"]
        return {
            "markdown": md,
            "engine": info["engine"],
            "page_count": info["page_count"],
            "tables": markdown_tables(md),
            "word_count": len(md.split()),
        }

    def raw_path(self, doc: Dict[str, Any]) -> Optional[Path]:
        return self.vault.raw_file(str(doc.get("vault_path") or ""))

    def chunks(self, doc_id: str) -> List[Dict[str, Any]]:
        return [
            {k: r.get(k) for k in ("id", "chunk_index", "page_number", "section_heading", "content", "token_count")}
            for r in self.repo.get_chunks_for_documents([doc_id])
        ]
