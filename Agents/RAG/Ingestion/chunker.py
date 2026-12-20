"""Heading and sentence-aware semantic chunker with token overlap."""
from __future__ import annotations

import re
from typing import List, Tuple

from Agents.RAG.Domain.models import KnowledgeChunk, KnowledgeDocument, ParsedPage

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def split_sentences(text: str) -> List[str]:
    parts = [p.strip() for p in _SENTENCE_SPLIT.split(text or "") if p.strip()]
    return parts or ([text.strip()] if text and text.strip() else [])


from Agents.RAG.Retrieval.embeddings import tokenize


_TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def split_blocks(text: str) -> List[Tuple[str, str]]:
    """Split text into ("prose" | "table", block) runs; markdown tables stay intact."""
    blocks: List[Tuple[str, str]] = []
    buf: List[str] = []
    kind = "prose"
    for line in (text or "").splitlines():
        k = "table" if _TABLE_LINE.match(line) else "prose"
        if k != kind and buf:
            blocks.append((kind, "\n".join(buf)))
            buf = []
        kind = k
        buf.append(line)
    if buf:
        blocks.append((kind, "\n".join(buf)))
    # A single pipe line isn't a table.
    return [("prose", b) if k == "table" and len(b.splitlines()) < 2 else (k, b) for k, b in blocks if b.strip()]


class SemanticChunker:
    """Sentence-aware chunker preserving document title and section heading context."""

    def __init__(
        self,
        *,
        max_tokens: int = 300,
        overlap_tokens: int = 40,
        min_tokens: int = 20,
    ) -> None:
        self.max_tokens = max(40, max_tokens)
        self.overlap_tokens = max(0, overlap_tokens)
        self.min_tokens = max(1, min_tokens)

    def chunk_document(self, doc: KnowledgeDocument, pages: List[ParsedPage]) -> List[KnowledgeChunk]:
        chunks: List[KnowledgeChunk] = []
        for page in pages:
            current: List[str] = []
            current_tokens = 0
            for kind, block in split_blocks(page.text):
                if kind == "table":
                    # Flush prose, then emit the table as its own chunk(s) with the header kept.
                    if current:
                        chunks.append(self._make_chunk(doc, len(chunks), page, current))
                        current, current_tokens = [], 0
                    for part in self._split_table(block):
                        chunks.append(self._make_chunk(doc, len(chunks), page, [part], joiner="\n"))
                    continue
                for sentence in split_sentences(block):
                    s_toks = len(tokenize(sentence))
                    if current and current_tokens + s_toks > self.max_tokens:
                        chunks.append(self._make_chunk(doc, len(chunks), page, current))
                        current = self._overlap_tail(current)
                        current_tokens = len(tokenize(" ".join(current)))
                    current.append(sentence)
                    current_tokens += s_toks
            if current and (current_tokens >= self.min_tokens or not chunks):
                chunks.append(self._make_chunk(doc, len(chunks), page, current))
        return chunks

    def _split_table(self, table: str) -> List[str]:
        """Split a markdown table into row groups under max_tokens, repeating the header."""
        lines = [ln for ln in table.splitlines() if ln.strip()]
        if len(lines) <= 2 or len(tokenize(table)) <= self.max_tokens:
            return [table.strip()]
        header = lines[:2] if _TABLE_SEP.match(lines[1]) else lines[:1]
        body = lines[len(header):]
        head_toks = len(tokenize("\n".join(header)))
        parts: List[str] = []
        group: List[str] = []
        toks = head_toks
        for row in body:
            r = len(tokenize(row))
            if group and toks + r > self.max_tokens:
                parts.append("\n".join(header + group))
                group, toks = [], head_toks
            group.append(row)
            toks += r
        if group:
            parts.append("\n".join(header + group))
        return parts

    def _overlap_tail(self, sentences: List[str]) -> List[str]:
        if self.overlap_tokens <= 0:
            return []
        tail: List[str] = []
        total = 0
        for s in reversed(sentences):
            total += len(tokenize(s))
            if total > self.overlap_tokens:
                break
            tail.insert(0, s)
        return tail

    @staticmethod
    def _make_chunk(
        doc: KnowledgeDocument, index: int, page: ParsedPage, sentences: List[str], joiner: str = " "
    ) -> KnowledgeChunk:
        body = joiner.join(sentences).strip()
        sep = "\n" if joiner == "\n" else " "
        contextual = f"[{doc.title} | {page.section_heading}]{sep}{body}"
        return KnowledgeChunk(
            id=f"{doc.id}::v{doc.version}::chunk-{index:03d}",
            document_id=doc.id,
            chunk_index=index,
            page_number=page.page_number,
            section_heading=page.section_heading,
            title=doc.title,
            doc_type=doc.doc_type,
            source_authority=doc.source_authority,
            version=doc.version,
            valid_to=doc.valid_to,
            product_tags=list(doc.product_tags),
            content=contextual,
            token_count=len(tokenize(contextual)),
            metadata={
                "doc_key": doc.doc_key,
                "title": doc.title,
                "doc_type": doc.doc_type,
                "source_authority": doc.source_authority,
                "version": doc.version,
                "valid_to": doc.valid_to or "",
                "page_number": page.page_number,
                "section_heading": page.section_heading,
                "product_tags": ",".join(doc.product_tags),
            },
        )
