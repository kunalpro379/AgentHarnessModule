"""End-to-end Finance RAG evaluation runner with cost tracking & report generation."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from Usecases.Finance.Database.connection import DatabaseConfig, DatabaseManager
from Usecases.Finance.Database.repositories import KnowledgeRepository, PartnerRepository
from Usecases.Finance.Database.seed import PartnerSeedService
from Usecases.Finance.Security.auth import PartnerAuthenticator
from Agents.RAG.Evaluation.cost_tracker import CostTracker
from Agents.RAG.Evaluation.evaluator import RagEvaluator
from Agents.RAG.Evaluation.reports import write_markdown_report, write_ragas_jsonl
from Agents.RAG.Evaluation.synthetic import SyntheticQAGenerator
from Agents.RAG.Ingestion.chunker import SemanticChunker
from Agents.RAG.Ingestion.pipeline import DocumentIngestionService
from Agents.RAG.Ingestion.vault import LocalArtifactVault
from Agents.RAG.Retrieval.acl_filter import KnowledgeACLFilter
from Agents.RAG.Retrieval.embeddings import make_embedder
from Agents.RAG.Retrieval.fusion import HybridRankFuser
from Agents.RAG.Retrieval.reranker import LexicalSentenceReranker
from Agents.RAG.Retrieval.service import AdvancedKnowledgeService
from Agents.RAG.Retrieval.vector_store import ChromaVectorStore
from Agents.Paths import resolve_path
from Agents.Utils.RuntimeConfig import load_runtime_config


def run_finance_rag_evaluation(
    workspace: Optional[Path] = None,
    qa_limit: int = 12,
    db: Optional[DatabaseManager] = None,
    ingest_corpus: bool = True,
) -> Dict[str, Any]:
    ws = Path(workspace).resolve() if workspace else Path(__file__).resolve().parents[3]
    cfg = load_runtime_config(ws)
    rag_cfg = cfg.get("rag") or {}
    fin_cfg = cfg.get("finance") or {}

    active_db = db or DatabaseManager(DatabaseConfig.from_runtime(ws))
    PartnerSeedService(active_db).seed()
    auth = PartnerAuthenticator(PartnerRepository(active_db))
    partner = auth.resolve(partner_id="ptr_01")

    chroma_dir = resolve_path(str(rag_cfg.get("chroma_dir", ".agents/knowledge/chroma")), ws)
    vault_dir = resolve_path(str(rag_cfg.get("vault_dir", ".agents/knowledge/vault")), ws)
    corpus_dir = resolve_path(str(rag_cfg.get("corpus_dir", ".agents/knowledge/corpus")), ws)
    reports_dir = resolve_path(str(fin_cfg.get("storage_dir", ".agents/storage")), ws) / "eval_reports"

    embedder = make_embedder(
        str(rag_cfg.get("embedder", "hashing")),
        dim=int(rag_cfg.get("embedding_dim", 512)),
    )
    vec_store = ChromaVectorStore(chroma_dir, str(rag_cfg.get("chroma_collection", "investmentz_knowledge")))
    k_repo = KnowledgeRepository(active_db)
    vault = LocalArtifactVault(vault_dir)
    chunker = SemanticChunker(
        max_tokens=int(rag_cfg.get("chunk_max_tokens", 300)),
        overlap_tokens=int(rag_cfg.get("chunk_overlap_tokens", 40)),
        min_tokens=int(rag_cfg.get("chunk_min_tokens", 20)),
    )
    pipeline = DocumentIngestionService(
        knowledge_repo=k_repo,
        vector_store=vec_store,
        embedder=embedder,
        vault=vault,
        chunker=chunker,
    )
    if ingest_corpus:
        pipeline.ingest_directory(corpus_dir)

    acl_filter = KnowledgeACLFilter(k_repo)
    fuser = HybridRankFuser(
        mode=str(rag_cfg.get("fusion_mode", "rrf")),
        bm25_weight=float(rag_cfg.get("bm25_weight", 0.45)),
        semantic_weight=float(rag_cfg.get("semantic_weight", 0.55)),
        rrf_k=int(rag_cfg.get("rrf_k", 60)),
    )
    top_k = int(rag_cfg.get("top_k", 4))
    service = AdvancedKnowledgeService(
        acl_filter=acl_filter,
        vector_store=vec_store,
        embedder=embedder,
        fuser=fuser,
        reranker=LexicalSentenceReranker(top_n=top_k),
        min_relevance=float(rag_cfg.get("min_relevance", 0.08)),
        top_k=top_k,
    )

    acl_res = acl_filter.resolve_authorized_chunks(partner)
    questions = SyntheticQAGenerator().generate(list(acl_res.allowed_chunks.values()), limit=qa_limit)
    report = RagEvaluator(service, partner, top_k=top_k).evaluate(questions)

    cost = CostTracker().estimate(report.case_results)
    report.metrics["input_tokens"] = float(cost.input_tokens)
    report.metrics["output_tokens"] = float(cost.output_tokens)
    report.metrics["estimated_cost_usd"] = cost.estimated_cost_usd

    report.write_json(reports_dir / "finance_rag_eval.json")
    write_ragas_jsonl(report.case_results, reports_dir / "finance_ragas.jsonl")
    write_markdown_report(
        report,
        reports_dir / "finance_rag_eval.md",
        input_tokens=cost.input_tokens,
        output_tokens=cost.output_tokens,
        estimated_cost_usd=cost.estimated_cost_usd,
    )
    return {
        "passed": report.passed,
        "questions": len(questions),
        "metrics": report.metrics,
        "report_path": str(reports_dir / "finance_rag_eval.md"),
    }
