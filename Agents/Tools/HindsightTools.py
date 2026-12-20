"""Agent tools for Credit Hindsighting. Thin wrappers over HindsightService (Usecases/CreditHindsighting/Services), the
same object the admin DMS / LOS / LMS portal uses, so the agent and the portal see the same cases, runs and results.

Same envelope as the analytics tools: ids and compact rows, never whole documents; errors carry a hint."""
from __future__ import annotations

from typing import Any, Optional

from Agents.HITL.Permission import Risk
from Agents.Tools.AnalyticsTools import envelope
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.Registry import ToolRegistry

HINDSIGHT_TOOL_NAMES = (
    "hindsight_list_cases", "hindsight_get_case", "hindsight_run_case", "hindsight_job_status", "hindsight_discrepancies",
    "hindsight_rule_results", "hindsight_case_fields", "hindsight_search_documents", "hindsight_rules", "hindsight_portfolio",
    "hindsight_update_discrepancy", "hindsight_publish_to_analytics", "hindsight_run_all", "hindsight_vkyc_results",
    "vkyc_analyze_video", "vkyc_list_analyses", "vkyc_get_analysis",
)


def register_hindsight_tools(registry: ToolRegistry, service: Any, *, data_engine: Any = None, data_tenant: Optional[str] = None,
                             actor: str = "agent") -> None:
    from Application.Usecases.CreditHindsighting.Services.hindsight_service import HindsightError

    def _fail(exc: HindsightError) -> ToolOutput:
        return envelope(False, "failed", summary=exc.message, error=exc.as_dict())

    def hindsight_list_cases(ctx: ToolContext, status: str = "", search: str = "", limit: int = 20) -> ToolOutput:
        """List hindsighting cases with status, partner, document count, open discrepancies and the latest verdict.

        status: optional filter (intake, collecting, decided, evaluated ...).
        search: optional text matched against case id, customer name or partner loan id.
        limit: max cases (1-100).
        """
        rows = service.list_cases(status, search, max(1, min(int(limit or 20), 100)))
        for r in rows:
            v = r.pop("verdict", None) or {}
            r["verdict"] = v.get("verdict")
        return envelope(data={"cases": rows}, summary=f"{len(rows)} case(s)",
                        next_actions=[{"tool": "hindsight_get_case", "why": "see one case in detail"}])

    def hindsight_get_case(ctx: ToolContext, case_id: str) -> ToolOutput:
        """One case: LOS/LMS details, parties, DMS documents (with detected type), payloads, rule result counts, verdict.

        case_id: the case id (usually the partner loan id).
        """
        try:
            s = service.case_summary(case_id)
        except HindsightError as exc:
            return _fail(exc)
        s["documents"] = [{k: d.get(k) for k in ("file_name", "document_name", "document_category", "status")} for d in s["documents"]]
        s["log"] = s["log"][:8]
        nxt = [{"tool": "hindsight_run_case", "why": "run or re-run the hindsight pipeline"}]
        if s["open_discrepancies"]:
            nxt.insert(0, {"tool": "hindsight_discrepancies", "why": "explain the open discrepancies"})
        return envelope(data=s, summary=f"{case_id}: {s['case'].get('status')}, {len(s['documents'])} document(s), "
                                         f"{s['open_discrepancies']} open discrepancy(ies)", next_actions=nxt)

    def hindsight_run_case(ctx: ToolContext, case_id: str, rerun_vkyc: bool = False) -> ToolOutput:
        """Start the full hindsight pipeline for a case in the background: collect LOS/LMS/DMS data, classify and extract every
        document, analyse VKYC, canonicalise fields, evaluate every active rule, decide the verdict. Returns a job id.

        case_id: the case to run.
        rerun_vkyc: true to analyse the VKYC video again even if it was analysed before.
        """
        try:
            job = service.run_case(case_id, actor=actor, rerun_vkyc=bool(rerun_vkyc))
        except HindsightError as exc:
            return _fail(exc)
        return envelope(status=job["status"], data=job, summary=f"job {job['job_id']} {job['status']} for {case_id}",
                        next_actions=[{"tool": "hindsight_job_status", "why": "poll until done, then read the discrepancies"}])

    def hindsight_job_status(ctx: ToolContext, job_id: str) -> ToolOutput:
        """Status of a pipeline run started with hindsight_run_case (queued, running, done, partial, failed) and its result.

        job_id: id returned by hindsight_run_case.
        """
        job = service.job(job_id)
        if job is None:
            return envelope(False, "failed", summary="unknown job", error={"code": "UNKNOWN_JOB", "message": job_id,
                                                                           "hint": "jobs are kept until the server restarts"})
        return envelope(status=job["status"], data=job, summary=f"{job['case_id']}: {job['status']}")

    def hindsight_discrepancies(ctx: ToolContext, case_id: str, status: str = "open") -> ToolOutput:
        """Discrepancies raised for a case: rule, type (KYC / Non KYC / Missing Document), severity, party and the evidence
        (both source values and the rule's remark).

        case_id: the case.
        status: open (default), ticketed, resolved, waived, or empty for all.
        """
        rows = service.discrepancies(case_id, status)
        return envelope(data={"discrepancies": rows[:60], "total": len(rows)}, summary=f"{len(rows)} {status or ''} discrepancy(ies)".strip())

    def hindsight_rule_results(ctx: ToolContext, case_id: str, result: str = "FAIL") -> ToolOutput:
        """Per-rule evaluation results for a case with the source values each rule compared.

        case_id: the case.
        result: PASS, FAIL (default), NA, ERROR, SKIP, or empty for all.
        """
        rows = service.rule_results(case_id, result)
        return envelope(data={"results": rows[:80], "total": len(rows)}, summary=f"{len(rows)} rule result(s)")

    def hindsight_case_fields(ctx: ToolContext, case_id: str, search: str = "") -> ToolOutput:
        """Canonical field values resolved for a case (what the rules see), e.g. Jarvis_Name, LoanAgr_Name, POI_DOB.

        case_id: the case.
        search: optional substring of the field name.
        """
        rows = service.canonical_fields(case_id, search)
        return envelope(data={"fields": rows[:150], "total": len(rows)}, summary=f"{len(rows)} field(s)")

    def hindsight_search_documents(ctx: ToolContext, query: str, case_id: str = "") -> ToolOutput:
        """Search the text extracted from case documents and the extracted field values. Cite file and page.

        query: words to find.
        case_id: optional, limit to one case.
        """
        try:
            hits = service.search_case_text(query, case_id)
        except HindsightError as exc:
            return _fail(exc)
        return envelope(data={"hits": hits}, summary=f"{len(hits)} match(es)")

    def hindsight_rules(ctx: ToolContext, kind: str = "parent", search: str = "", status: str = "Active") -> ToolOutput:
        """Browse the rule master: rule number, field, sources, match criteria, remark, applicability and script condition.

        kind: parent (default) or child (partner-specific thresholds).
        search: optional text in rule number, field or remark.
        status: Active (default), In-Active, or empty for all.
        """
        try:
            rows = service.rules(kind, search, status)
        except HindsightError as exc:
            return _fail(exc)
        warn = [] if rows else ["no rules matched; if the rule master is empty, an admin must upload the RULEMASteR file"]
        return envelope(data={"rules": rows[:60], "total": len(rows)}, summary=f"{len(rows)} {kind} rule(s)", warnings=warn)

    def hindsight_portfolio(ctx: ToolContext) -> ToolOutput:
        """Portfolio view: cases by status, partner-wise error %, most frequently failing rules, open discrepancies by type."""
        return envelope(data=service.portfolio(), summary="hindsight portfolio summary")

    def hindsight_update_discrepancy(ctx: ToolContext, disc_id: int, status: str) -> ToolOutput:
        """Change a discrepancy's status (recorded in the audit log).

        disc_id: id from hindsight_discrepancies.
        status: ticketed, resolved, waived or open.
        """
        try:
            service.set_discrepancy_status(int(disc_id), status, actor=actor)
        except HindsightError as exc:
            return _fail(exc)
        return envelope(data={"disc_id": disc_id, "status": status}, summary=f"discrepancy {disc_id} -> {status}")

    def hindsight_run_all(ctx: ToolContext, limit: int = 200, rerun_vkyc: bool = False) -> ToolOutput:
        """Queue the full hindsight pipeline (collect -> extract -> VKYC -> rules -> verdict -> analytics) for EVERY case
        in the background. Cases already running are not duplicated. Returns the queued job ids; poll
        hindsight_job_status or hindsight_list_cases to watch progress.

        limit: max cases to queue (default 200).
        rerun_vkyc: true to analyse every VKYC video again.
        """
        try:
            out = service.run_all_cases(actor=actor, limit=max(1, min(int(limit or 200), 1000)), rerun_vkyc=bool(rerun_vkyc))
        except HindsightError as exc:
            return _fail(exc)
        return envelope(data=out, summary=f"queued {out['queued']} case run(s)",
                        next_actions=[{"tool": "hindsight_job_status", "why": "poll a job until done"},
                                      {"tool": "hindsight_portfolio", "why": "watch error rates move as runs finish"}])

    def hindsight_publish_to_analytics(ctx: ToolContext) -> ToolOutput:
        """Publish cases, rule results and discrepancies as datasets in Intelligent Data Analytics, so they can be analysed,
        charted (WrenAI + ECharts) and put on dashboards with the data analyst tools."""
        if data_engine is None or not data_tenant:
            return envelope(False, "failed", summary="the data engine is not available for this workspace",
                            error={"code": "NO_DATA_ENGINE", "message": "data engine unavailable", "hint": "enable the Data capability"})
        try:
            out = service.publish_to_analytics(data_engine, data_tenant)
        except Exception as exc:  # publish must surface as a tool error, never crash the turn
            return envelope(False, "failed", summary=f"publish failed: {exc}",
                            error={"code": "PUBLISH_FAILED", "message": str(exc)[:500],
                                   "hint": "check the DataEngine lake/catalog and retry"})
        return envelope(data=out, summary="published " + ", ".join(f"{k} ({v['rows']} rows)" for k, v in out.items()),
                        next_actions=[{"tool": "run_analysis", "why": "build a hindsight dashboard from the published datasets"}])

    def hindsight_vkyc_results(ctx: ToolContext, case_id: str) -> ToolOutput:
        """Video KYC outcome for a case, per session: verdict (PASS / FAIL / REVIEW_FLAG), the name / DOB / ID read
        from the document the applicant showed on camera, the match scores against LOS / POI / Aadhaar XML, and how many
        cropped document scans were produced. Run hindsight_run_case first if there are no results.

        case_id: the case.
        """
        rows = service.vkyc_results(case_id)
        for r in rows:
            r.pop("_scan_paths", None)
        if not rows:
            return envelope(data={"sessions": []}, summary="no VKYC video registered for this case",
                            next_actions=[{"tool": "hindsight_get_case", "why": "check whether a VKYC video was uploaded"}])
        verdicts = ", ".join(str(r["verdict"] or r["status"]) for r in rows)
        return envelope(data={"sessions": rows}, summary=f"{len(rows)} VKYC session(s): {verdicts}")

    reads = (hindsight_vkyc_results, hindsight_list_cases, hindsight_get_case, hindsight_job_status, hindsight_discrepancies, hindsight_rule_results,
             hindsight_case_fields, hindsight_search_documents, hindsight_rules, hindsight_portfolio)
    for fn in reads:
        registry.register(fn, risk=Risk.READ)
    for fn in (hindsight_run_case, hindsight_run_all, hindsight_update_discrepancy, hindsight_publish_to_analytics):
        registry.register(fn, risk=Risk.WORKSPACE_WRITE)
