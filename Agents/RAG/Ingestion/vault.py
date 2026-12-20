"""Local SHA-256 content-addressable artifact vault for raw & parsed documents."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from Agents.RAG.Domain.models import ParsedPage


def sha256_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


class LocalArtifactVault:
    """Stores raw uploaded/corpus documents and parsed page provenance locally."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def store(
        self,
        *,
        doc_id: str,
        version: str,
        suffix: str,
        blob: bytes,
        pages: List[ParsedPage],
        markdown: Optional[str] = None,
        engine: str = "",
        page_count: int = 0,
    ) -> str:
        digest = sha256_bytes(blob)
        rel_dir = Path(digest[:2]) / doc_id / f"v{version}"
        target_dir = self.root_dir / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / f"raw{suffix.lower()}").write_bytes(blob)
        if markdown is not None:
            # Rendered document for the viewer and the agent's read_document tool.
            (target_dir / "document.md").write_text(markdown, encoding="utf-8")
            (target_dir / "meta.json").write_text(
                json.dumps({"engine": engine, "page_count": page_count, "suffix": suffix.lower()}, ensure_ascii=False),
                encoding="utf-8",
            )
        lines = [
            json.dumps(
                {"page_number": p.page_number, "section_heading": p.section_heading, "text": p.text},
                ensure_ascii=False,
            )
            for p in pages
        ]
        (target_dir / "parsed_pages.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(rel_dir.as_posix())

    # ------------------------------------------------------------------ reading
    def resolve(self, vault_path: str) -> Optional[Path]:
        """Absolute directory for a stored document, refusing paths outside the vault."""
        if not vault_path:
            return None
        target = (self.root_dir / vault_path).resolve()
        if self.root_dir not in target.parents and target != self.root_dir:
            return None
        return target if target.is_dir() else None

    def read_markdown(self, vault_path: str) -> Dict[str, Any]:
        """Rendered markdown + engine info; rebuilt from parsed pages for older documents."""
        d = self.resolve(vault_path)
        if d is None:
            return {"markdown": "", "engine": "", "page_count": 0}
        meta: Dict[str, Any] = {}
        if (d / "meta.json").is_file():
            try:
                meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        if (d / "document.md").is_file():
            md = (d / "document.md").read_text(encoding="utf-8", errors="replace")
        else:
            parts: List[str] = []
            last = None
            pages = 0
            if (d / "parsed_pages.jsonl").is_file():
                for line in (d / "parsed_pages.jsonl").read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    p = json.loads(line)
                    pages = max(pages, int(p.get("page_number") or 1))
                    if p.get("section_heading") != last:
                        parts.append(f"## {p.get('section_heading')}")
                        last = p.get("section_heading")
                    parts.append(str(p.get("text") or ""))
            md = "\n\n".join(parts)
            meta.setdefault("engine", "legacy")
            meta.setdefault("page_count", pages)
        return {"markdown": md, "engine": meta.get("engine", ""), "page_count": meta.get("page_count", 0)}

    def raw_file(self, vault_path: str) -> Optional[Path]:
        d = self.resolve(vault_path)
        if d is None:
            return None
        for f in d.glob("raw.*"):
            return f
        return None
