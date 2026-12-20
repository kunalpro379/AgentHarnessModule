"""Agent tools for Video KYC: crop the identity document out of a VKYC recording, read it, and compare it with the
values the application says. Thin wrappers over Usecases/CreditHindsighting/tools/vkyc_extraction/standalone.py, the
same code the Hindsight pipeline uses, so CreditGPT and Hindsighting read videos the same way.

Videos are only read from the allowed roots given at registration (workspace, DMS store, hindsight case folders); a
path outside them is refused. Results are written under `results_root/<subject>/<run>/`."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List

from Agents.HITL.Permission import Risk
from Agents.Tools.AnalyticsTools import envelope
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.Registry import ToolRegistry

VKYC_TOOL_NAMES = ("vkyc_analyze_video", "vkyc_list_analyses", "vkyc_get_analysis")


def _inside(path: Path, roots: Iterable[Path]) -> bool:
    p = path.resolve()
    return any(p == r or r in p.parents for r in roots)


def list_analyses(results_root: Path, subject: str = "", limit: int = 30) -> List[Dict[str, Any]]:
    out = []
    if not results_root.is_dir():
        return out
    for f in sorted(results_root.glob("*/*/result.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        if subject and f.parent.parent.name != subject:
            continue
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({"analysis_id": f.parent.name, "subject": f.parent.parent.name, "verdict": r.get("verdict"),
                    "video": r.get("video"), "fields": sorted(r.get("details", {})), "scans": len(r.get("doc_scans", [])),
                    "created_at": r.get("created_at")})
        if len(out) >= limit:
            break
    return out


def get_analysis(results_root: Path, analysis_id: str) -> Dict[str, Any] | None:
    if not analysis_id or "/" in analysis_id or "\\" in analysis_id or ".." in analysis_id:
        return None
    for f in results_root.glob(f"*/{analysis_id}/result.json"):
        r = json.loads(f.read_text(encoding="utf-8"))
        r["subject"] = f.parent.parent.name
        return r
    return None


def register_vkyc_tools(registry: ToolRegistry, *, results_root: Path, allowed_roots: Iterable[Path], workspace: Path) -> None:
    from Application.Usecases.CreditHindsighting.tools.vkyc_extraction.standalone import analyze_video, new_analysis_dir

    roots = [Path(r).resolve() for r in allowed_roots]
    results_root = Path(results_root)

    def vkyc_analyze_video(ctx: ToolContext, video_path: str, subject: str = "", expected_name: str = "",
                           expected_dob: str = "", expected_pan: str = "", expected_aadhaar: str = "",
                           expected_address: str = "") -> ToolOutput:
        """Analyse a Video KYC recording: find the frames where the applicant shows the ID document, crop and clean
        the document image, read name / DOB / PAN / Aadhaar / address, and compare them with the expected values.
        Verdict is PASS, FAIL or REVIEW_FLAG with reasons. Use it for CreditGPT applications and ad-hoc checks; for a
        Hindsight case, hindsight_run_case already does this and hindsight_vkyc_results shows the outcome.

        video_path: .webm/.mp4 file inside the workspace, DMS store or a hindsight case folder.
        subject: application id or case id the video belongs to (used as the results folder).
        expected_name, expected_dob (YYYY-MM-DD), expected_pan, expected_aadhaar, expected_address: values from the
            application, LOS or bureau report to compare against. Leave empty to only extract.
        """
        p = Path(video_path)
        if not p.is_absolute():
            p = Path(workspace) / p
        if not _inside(p, roots):
            return envelope(False, "failed", summary="video path is outside the allowed folders",
                            error={"code": "PATH_NOT_ALLOWED", "message": str(p)[:200],
                                   "hint": "use a file from the workspace, the DMS store or a hindsight case folder"})
        expected = {"name": expected_name, "dob": expected_dob, "pan": expected_pan, "aadhaar": expected_aadhaar,
                    "address": expected_address}
        try:
            res = analyze_video(p, new_analysis_dir(results_root, subject or p.parent.name), expected)
        except (ValueError, FileNotFoundError) as exc:
            return envelope(False, "failed", summary=str(exc)[:200],
                            error={"code": "BAD_VIDEO", "message": str(exc)[:300], "hint": "check the path and file type"})
        status = "done" if res["verdict"] == "PASS" else "needs_review"
        return envelope(status=status, data=res, warnings=res.get("warnings", []),
                        summary=f"VKYC {res['verdict']}: {len(res['details'])} field(s) read, "
                                f"{len(res['doc_scans'])} document scan(s) from {res['frames']} frames",
                        next_actions=[{"tool": "vkyc_get_analysis", "why": "reopen this result later by analysis_id"}])

    def vkyc_list_analyses(ctx: ToolContext, subject: str = "", limit: int = 20) -> ToolOutput:
        """Earlier VKYC analyses, newest first (verdict, fields read, number of document scans).

        subject: optional application id / case id.
        limit: max results (1-100).
        """
        rows = list_analyses(results_root, subject, max(1, min(int(limit or 20), 100)))
        return envelope(data={"analyses": rows}, summary=f"{len(rows)} VKYC analysis(es)")

    def vkyc_get_analysis(ctx: ToolContext, analysis_id: str) -> ToolOutput:
        """One VKYC analysis: verdict, reasons, extracted details, expected values, per-field match scores, scan files.

        analysis_id: id from vkyc_analyze_video or vkyc_list_analyses.
        """
        r = get_analysis(results_root, analysis_id)
        if r is None:
            return envelope(False, "failed", summary="analysis not found",
                            error={"code": "UNKNOWN_ANALYSIS", "message": analysis_id, "hint": "call vkyc_list_analyses"})
        return envelope(data=r, summary=f"VKYC {r.get('verdict')} for {r.get('subject')}")

    registry.register(vkyc_analyze_video, risk=Risk.WORKSPACE_WRITE)
    registry.register(vkyc_list_analyses, risk=Risk.READ)
    registry.register(vkyc_get_analysis, risk=Risk.READ)
