"""ExtractionResult: the one shape every document extraction service returns."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class TextBlock:
    text: str
    page: Optional[int] = None
    heading: str = ""


@dataclass
class TableBlock:
    rows: List[Dict[str, Any]]
    title: str = ""
    page: Optional[int] = None
    sheet: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractionResult:
    service: str                      # registry name, e.g. "marker-pdf"
    engine: str                       # concrete engine, e.g. "marker-local"
    filename: str
    markdown: str = ""
    text_blocks: List[TextBlock] = field(default_factory=list)
    tables: List[TableBlock] = field(default_factory=list)
    page_count: int = 1
    confidence: float = 1.0           # 0..1; low values go to the review queue
    warnings: List[str] = field(default_factory=list)

    @property
    def kind(self) -> str:
        """structured / unstructured / mixed, used to route Gold outputs."""
        has_text = any(b.text.strip() for b in self.text_blocks)
        if self.tables and has_text:
            return "mixed"
        return "structured" if self.tables else "unstructured"

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind
        return d
