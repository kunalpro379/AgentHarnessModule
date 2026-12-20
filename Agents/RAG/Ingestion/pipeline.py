"""DocumentIngestionService orchestrating Vault, ParserRegistry, Chunker, Embedder, DB & Chroma."""
from __future__ import annotations

import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from Usecases.Finance.Database.repositories import KnowledgeRepository
from Agents.RAG.Domain.models import KnowledgeDocument
from Agents.RAG.Domain.protocols import Embedder, VectorBackend
from Agents.RAG.Ingestion.chunker import SemanticChunker
from Agents.RAG.Ingestion.document_extract import extract_document
from Agents.RAG.Ingestion.marker_extractor import MARKER_SUFFIXES, MarkerExtractor
from Agents.RAG.Ingestion.parsers import ParserRegistry, parse_frontmatter
from Agents.RAG.Ingestion.vault import LocalArtifactVault, sha256_bytes

logger = logging.getLogger("Hyperflow.Finance.RAG.Ingestion")


class DocumentIngestionService:
    """Idempotent ingestion state machine: pending -> processing -> approved | failed | retired."""

    def __init__(
        self,
        *,
        knowledge_repo: KnowledgeRepository,
        vector_store: VectorBackend,
        embedder: Embedder,
        vault: LocalArtifactVault,
        parsers: Optional[ParserRegistry] = None,
        chunker: Optional[SemanticChunker] = None,
        marker: Optional[MarkerExtractor] = None,
        tabular_store: Optional[Any] = None,
    ) -> None:
        self.marker = marker
        self.tabular_store = tabular_store
        self.repo = knowledge_repo
        self.vector_store = vector_store
        self.embedder = embedder
        self.vault = vault
        self.parsers = parsers or ParserRegistry()
        self.chunker = chunker or SemanticChunker()

    def ingest_bytes(
        self,
        *,
        filename: str,
        blob: bytes,
        doc_key: Optional[str] = None,
        title: Optional[str] = None,
        doc_type: str = "operational",
        source_authority: str = "ACMIIL_PRODUCT",
        approval_status: str = "approved",
        version: str = "1.0",
        product_tags: Optional[List[str]] = None,
        segment_scope: str = "all_partners",
        language: str = "en",
        valid_from: Optional[str] = None,
        valid_to: Optional[str] = None,
        owner_partner_id: Optional[str] = None,
        visibility: str = "shared",
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> Dict[str, Any]:
        suffix = Path(filename).suffix.lower() or ".md"
        checksum = sha256_bytes(blob)

        fm: Dict[str, Any] = {}
        if suffix in (".md", ".txt"):
            fm, _ = parse_frontmatter(blob.decode("utf-8", errors="replace"))

        resolved_key = str(doc_key or fm.get("doc_key") or Path(filename).stem)
        resolved_title = str(title or fm.get("title") or resolved_key.replace("-", " ").title())
        resolved_type = str(fm.get("doc_type") or doc_type)
        resolved_auth = str(fm.get("source_authority") or source_authority)
        resolved_ver = str(fm.get("version") or version)
        resolved_tags = list(
            product_tags if product_tags is not None
            else fm.get("product_tags") or ["MF", "SIF", "BASKET", "PMS", "TRADING", "IPO"]
        )
        resolved_seg = str(fm.get("segment_scope") or segment_scope)
        resolved_vfrom = valid_from if valid_from is not None else fm.get("valid_from")
        resolved_vto = valid_to if valid_to is not None else fm.get("valid_to")

        existing = self.repo.find_by_key_version(resolved_key, resolved_ver)
        if existing and existing["checksum"] == checksum and existing["approval_status"] == approval_status:
            return {"doc_id": existing["id"], "status": "unchanged", "chunks": 0}
        if existing and existing["checksum"] == checksum and existing["approval_status"] == "retired":
            # The user discarded this exact document: re-seeding must not bring it back.
            # (A changed file, i.e. a new checksum, is treated as new content and ingested again.)
            return {"doc_id": existing["id"], "status": "retired", "chunks": 0}

        doc_id = str(existing["id"]) if existing else f"doc_{uuid.uuid4().hex[:12]}"
        eff_visibility = "private_partner" if owner_partner_id else visibility
        self.repo.upsert_document(
            {
                "id": doc_id,
                "doc_key": resolved_key,
                "title": resolved_title,
                "doc_type": resolved_type,
                "source_authority": resolved_auth,
                "approval_status": "processing",
                "version": resolved_ver,
                "product_tags_json": json.dumps(resolved_tags),
                "segment_scope": resolved_seg,
                "owner_partner_id": owner_partner_id,
                "visibility": eff_visibility,
                "language": language,
                "valid_from": resolved_vfrom,
                "valid_to": resolved_vto,
                "checksum": checksum,
                "vault_path": "",
                "error_message": None,
                "created_at": time.time(),
            }
        )

        try:
            if progress_callback:
                engines = self.marker.engines() if (self.marker is not None and suffix in MARKER_SUFFIXES) else []
                progress_callback(12, f"Extracting with Marker ({engines[0]})" if engines else "Parsing document")
            extracted = extract_document(blob, suffix, filename, self.marker)
            pages = extracted.pages
            if progress_callback:
                progress_callback(24, f"Storing source and rendered document ({extracted.engine})")
            vault_rel = self.vault.store(
                doc_id=doc_id,
                version=resolved_ver,
                suffix=suffix,
                blob=blob,
                pages=pages,
                markdown=extracted.markdown,
                engine=extracted.engine,
                page_count=extracted.page_count,
            )
            extracted_assets: List[Dict[str, Any]] = []
            if suffix == ".pdf":
                from Agents.RAG.Ingestion.pdf_assets import copy_assets_dir, extract_pdf_images

                extracted_assets = extract_pdf_images(blob, self.doc_assets_dir(doc_id))
                v_dir = self.vault.resolve(vault_rel)
                if v_dir is not None and extracted_assets:
                    copy_assets_dir(self.doc_assets_dir(doc_id), v_dir / "assets")
            doc_obj = KnowledgeDocument(
                id=doc_id,
                doc_key=resolved_key,
                title=resolved_title,
                doc_type=resolved_type,
                source_authority=resolved_auth,
                approval_status=approval_status,
                version=resolved_ver,
                product_tags=resolved_tags,
                segment_scope=resolved_seg,
                language=language,
                valid_from=resolved_vfrom,
                valid_to=resolved_vto,
                checksum=checksum,
                vault_path=vault_rel,
            )
            if progress_callback:
                progress_callback(32, "Extracting tables & generating summary")
            extracted_tables: List[Dict[str, Any]] = []
            if self.tabular_store is not None and extracted.markdown:
                try:
                    extracted_tables = self.tabular_store.load_markdown_tables(
                        org=owner_partner_id or "shared",
                        document_id=doc_id,
                        title=resolved_title,
                        markdown=extracted.markdown,
                    )
                except Exception as exc:
                    logger.warning("Failed to extract markdown tables for %s: %s", filename, exc)

            # Build concise extractive summary + table manifest
            clean_lines = [ln.strip() for ln in (extracted.markdown or "").splitlines() if ln.strip() and not ln.strip().startswith("|")]
            summary_body = " ".join(clean_lines)[:1000]
            if extracted_tables:
                tbl_desc = "; ".join(f"{t['table']} ({t['rows']} rows)" for t in extracted_tables)
                doc_summary = f"Summary of {resolved_title}: {summary_body}\n\nExtracted Tables: {tbl_desc}"
            else:
                doc_summary = f"Summary of {resolved_title}: {summary_body}"

            if progress_callback:
                progress_callback(36, "Creating searchable chunks")
            chunks = self.chunker.chunk_document(doc_obj, pages)
            if progress_callback:
                progress_callback(52, "Generating embeddings")
            embeddings = self.embedder.embed_batch([c.content for c in chunks])

            chunk_rows = [
                {
                    "id": c.id,
                    "chunk_index": c.chunk_index,
                    "page_number": c.page_number,
                    "section_heading": c.section_heading,
                    "content": c.content,
                    "token_count": c.token_count,
                    "embedding_dim": len(vec),
                    "embedding_json": json.dumps(vec),
                    "metadata_json": json.dumps(c.metadata),
                }
                for c, vec in zip(chunks, embeddings)
            ]
            if progress_callback:
                progress_callback(76, "Saving chunk records")
            self.repo.replace_chunks(
                document_id=doc_id,
                doc_title=resolved_title,
                chunk_rows=chunk_rows,
                approval_status=approval_status,
                vault_path=vault_rel,
            )
            if progress_callback:
                progress_callback(88, "Updating vector index")
            self.vector_store.delete_by_document(doc_id)
            self.vector_store.upsert(
                ids=[c.id for c in chunks],
                embeddings=embeddings,
                documents=[c.content for c in chunks],
                metadatas=[
                    {
                        **c.metadata,
                        "document_id": doc_id,
                        "owner_partner_id": owner_partner_id or "",
                        "visibility": eff_visibility,
                    }
                    for c in chunks
                ],
            )
            if progress_callback:
                progress_callback(97, "Finalizing ingestion")
            return {
                "doc_id": doc_id,
                "status": approval_status,
                "chunks": len(chunks),
                "tables": extracted_tables,
                "assets": len(extracted_assets),
                "summary": doc_summary,
            }
        except Exception as exc:
            logger.exception("Ingestion failed for %s: %s", filename, exc)
            self.repo.mark_failed(doc_id, str(exc))
            raise

    def ingest_prepared(
        self,
        *,
        filename: str,
        blob: bytes,
        markdown: str,
        engine: str,
        page_count: int,
        pages: List[Any],
        chunks: List[Any],
        doc_key: str,
        title: str,
        doc_type: str = "operational",
        source_authority: str = "COMPANY",
        version: str = "1.0",
        approval_status: str = "approved",
        product_tags: Optional[List[str]] = None,
        tenant_id: str = "",
        valid_from: Optional[str] = None,
        valid_to: Optional[str] = None,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> Dict[str, Any]:
        """Index reviewed ``StagedChunk``s. Only the chunks passed in are embedded.

        The embedding input is context prefix + content; the stored text stays the original.
        """
        suffix = Path(filename).suffix.lower() or ".md"
        checksum = sha256_bytes(blob)
        tags = list(product_tags or ["MF", "SIF", "BASKET", "PMS", "TRADING", "IPO"])
        existing = self.repo.find_by_key_version(doc_key, version)
        doc_id = str(existing["id"]) if existing else f"doc_{uuid.uuid4().hex[:12]}"
        self.repo.upsert_document({
            "id": doc_id, "doc_key": doc_key, "title": title, "doc_type": doc_type,
            "source_authority": source_authority, "approval_status": "processing", "version": version,
            "product_tags_json": json.dumps(tags), "segment_scope": "all_partners",
            "owner_partner_id": None, "visibility": "shared", "language": "en",
            "valid_from": valid_from, "valid_to": valid_to, "checksum": checksum, "vault_path": "",
            "error_message": None, "created_at": time.time(),
        })
        indexed = False
        try:
            if progress_callback:
                progress_callback(20, "Saving original file locally")
            vault_rel = self.vault.store(
                doc_id=doc_id, version=version, suffix=suffix, blob=blob, pages=pages,
                markdown=markdown, engine=engine, page_count=page_count,
            )
            if suffix == ".pdf":
                from Agents.RAG.Ingestion.pdf_assets import copy_assets_dir, extract_pdf_images

                assets_target = self.doc_assets_dir(doc_id)
                if not any(assets_target.glob("page_*")):
                    extract_pdf_images(blob, assets_target)
                v_dir = self.vault.resolve(vault_rel)
                if v_dir is not None:
                    copy_assets_dir(assets_target, v_dir / "assets")
            # Parent sections (built only from kept chunks) for parent-child retrieval.
            parents: Dict[str, List[str]] = {}
            for c in chunks:
                parents.setdefault(c.parent_id or "root", []).append(c.content)
            parent_dir = self.vault.resolve(vault_rel)
            if parent_dir is not None:
                (parent_dir / "parents.json").write_text(
                    json.dumps({k: "\n\n".join(v) for k, v in parents.items()}, ensure_ascii=False),
                    encoding="utf-8",
                )
            if progress_callback:
                progress_callback(45, f"Embedding {len(chunks)} selected chunks")
            vectors = self.embedder.embed_batch([c.embed_text() for c in chunks])
            ids = [f"{doc_id}::v{version}::{c.id}" for c in chunks]
            rows, metas = [], []
            for i, (c, cid, vec) in enumerate(zip(chunks, ids, vectors), 1):
                meta = {
                    "doc_key": doc_key, "title": title, "doc_type": doc_type,
                    "source_authority": source_authority, "version": version, "valid_to": "",
                    "page_number": c.page, "section_heading": c.context_prefix[:300],
                    "product_tags": ",".join(tags), "data_type": c.data_type,
                    "content_type": c.content_type, "parent_id": c.parent_id,
                    "json_path": str(c.meta.get("json_path", "")),
                    "sheet": str(c.meta.get("sheet", "")),
                    "tenant_id": tenant_id,
                    "embedding_model": getattr(self.embedder, "name", ""),
                }
                metas.append({**meta, "document_id": doc_id, "owner_partner_id": "", "visibility": "shared"})
                rows.append({
                    "id": cid, "chunk_index": i, "page_number": c.page,
                    "section_heading": c.context_prefix[:300], "content": c.content,
                    "token_count": c.token_count, "embedding_dim": len(vec),
                    "embedding_json": json.dumps(vec), "metadata_json": json.dumps({**meta, **c.meta}),
                })
            if progress_callback:
                progress_callback(75, "Updating vector index")
            self.vector_store.delete_by_document(doc_id)
            self.vector_store.upsert(ids=ids, embeddings=vectors, documents=[c.content for c in chunks],
                                     metadatas=metas)
            indexed = True
            self.repo.replace_chunks(document_id=doc_id, doc_title=title, chunk_rows=rows,
                                     approval_status=approval_status, vault_path=vault_rel)
            if progress_callback:
                progress_callback(97, "Finalizing")
            return {"doc_id": doc_id, "status": approval_status, "chunks": len(chunks)}
        except Exception as exc:
            logger.exception("Prepared ingestion failed for %s", filename)
            if indexed:
                try:
                    self.vector_store.delete_by_document(doc_id)
                except Exception:
                    logger.warning("Could not roll back vectors for %s", doc_id)
            self.repo.mark_failed(doc_id, str(exc))
            raise

    tabular_store: Any = None

    def reindex_all(self, batch: int = 64) -> int:
        """Re-embed every approved document's stored chunks into the current vector collection."""
        docs = {str(d["id"]): d for d in self.repo.list_documents(status="approved")}
        if not docs:
            return 0
        rows = self.repo.get_chunks_for_documents(list(docs))
        total = 0
        for i in range(0, len(rows), batch):
            part = rows[i:i + batch]
            metas, texts = [], []
            for r in part:
                try:
                    meta = dict(json.loads(r.get("metadata_json") or "{}"))
                except Exception:
                    meta = {}
                d = docs[str(r["document_id"])]
                meta = {k: v for k, v in meta.items() if isinstance(v, (str, int, float, bool))}
                meta.update({"document_id": str(r["document_id"]), "owner_partner_id": d.get("owner_partner_id") or "",
                             "visibility": d.get("visibility") or "shared"})
                metas.append(meta)
                heading = str(r.get("section_heading") or "")
                content = str(r["content"])
                texts.append(f"Context: {heading}\n{content}" if heading and not content.startswith("[") else content)
            vecs = self.embedder.embed_batch(texts)
            self.vector_store.upsert(ids=[str(r["id"]) for r in part], embeddings=vecs,
                                     documents=[str(r["content"]) for r in part], metadatas=metas)
            total += len(part)
        return total

    def doc_assets_dir(self, document_id: str) -> Path:
        d = (self.vault.root_dir.parent / "assets" / str(document_id)).resolve()
        d.mkdir(parents=True, exist_ok=True)
        return d

    def list_assets(self, document_id: str, *, url_prefix: str = "") -> List[Dict[str, Any]]:
        from Agents.RAG.Ingestion.pdf_assets import load_assets_manifest

        return load_assets_manifest(self.doc_assets_dir(document_id), url_prefix=url_prefix)

    def resolve_asset(self, document_id: str, filename: str) -> Optional[Path]:
        from Agents.RAG.Ingestion.pdf_assets import safe_asset_file

        return safe_asset_file(self.doc_assets_dir(document_id), filename)

    def edit_committed_chunk(self, document_id: str, chunk_id: str, new_content: str) -> Dict[str, Any]:
        """Update chunk content in storage and re-embed into ChromaDB Vector Store."""
        clean = (new_content or "").strip()
        if not clean:
            raise ValueError("Chunk text cannot be empty.")
        docs = {str(d["id"]): d for d in self.repo.list_documents()}
        doc = docs.get(document_id)
        if not doc:
            raise ValueError("Document not found.")

        store = getattr(self.repo, "chunk_store", None)
        updated_row: Optional[Dict[str, Any]] = None
        if store is not None:
            updated_row = store.update_chunk(document_id, chunk_id, clean)
        if updated_row is None:
            # Update legacy SQL table if chunk is stored there
            tok = max(1, len(clean.split()))
            with self.repo.db.connection() as conn:
                cur = conn.execute(
                    "UPDATE fFinance_knowledge_chunks SET content = ?, token_count = ? WHERE document_id = ? AND id = ?",
                    (clean, tok, document_id, chunk_id),
                )
                if cur.rowcount > 0:
                    updated_row = conn.execute(
                        "SELECT * FROM fFinance_knowledge_chunks WHERE document_id = ? AND id = ?",
                        (document_id, chunk_id),
                    ).fetchone()
                    if self.repo.db.backend == "sqlite":
                        conn.execute(
                            "UPDATE fFinance_knowledge_chunks_fts SET content = ? WHERE document_id = ? AND chunk_id = ?",
                            (clean, document_id, chunk_id),
                        )
        if not updated_row:
            raise ValueError("Chunk not found.")

        vec = self.embedder.embed_batch([clean])[0]
        try:
            meta = dict(json.loads(updated_row.get("metadata_json") or "{}"))
        except Exception:
            meta = {}
        meta = {k: v for k, v in meta.items() if isinstance(v, (str, int, float, bool))}
        meta.update({
            "document_id": document_id,
            "doc_key": str(doc.get("doc_key") or ""),
            "title": str(doc.get("title") or ""),
            "doc_type": str(doc.get("doc_type") or ""),
            "source_authority": str(doc.get("source_authority") or ""),
            "version": str(doc.get("version") or "1.0"),
            "page_number": int(updated_row.get("page_number") or 1),
            "section_heading": str(updated_row.get("section_heading") or ""),
            "owner_partner_id": doc.get("owner_partner_id") or "",
            "visibility": doc.get("visibility") or "shared",
        })
        self.vector_store.upsert(ids=[chunk_id], embeddings=[vec], documents=[clean], metadatas=[meta])
        return dict(updated_row)

    def delete_committed_chunk(self, document_id: str, chunk_id: str) -> bool:
        """Delete a single chunk from local store/DB and ChromaDB vector index."""
        deleted = False
        store = getattr(self.repo, "chunk_store", None)
        if store is not None:
            deleted = store.delete_chunk(document_id, chunk_id)
        if not deleted:
            with self.repo.db.connection() as conn:
                cur = conn.execute(
                    "DELETE FROM fFinance_knowledge_chunks WHERE document_id = ? AND id = ?",
                    (document_id, chunk_id),
                )
                deleted = cur.rowcount > 0
                if deleted and self.repo.db.backend == "sqlite":
                    conn.execute(
                        "DELETE FROM fFinance_knowledge_chunks_fts WHERE document_id = ? AND chunk_id = ?",
                        (document_id, chunk_id),
                    )
        if deleted and hasattr(self.vector_store, "collection"):
            try:
                self.vector_store.collection.delete(ids=[chunk_id])
            except Exception:
                pass
        return deleted

    def retire_document(self, document_id: str) -> bool:
        ok = self.repo.retire_document(document_id)
        if ok:
            self.vector_store.delete_by_document(document_id)
            if self.tabular_store is not None:
                self.tabular_store.drop_document(document_id)
            store = getattr(self.repo, "chunk_store", None)
            if store is not None:
                store.delete(document_id)
        return ok

    def ingest_directory(self, corpus_dir: Path) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        root = Path(corpus_dir)
        if not root.is_dir():
            return results
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix.lower() in (".md", ".txt", ".pdf", ".docx", ".csv", ".tsv", ".xlsx", ".xlsm", ".xls", ".xlsb"):
                res = self.ingest_bytes(filename=path.name, blob=path.read_bytes())
                results.append({"file": path.name, **res})
        return results
