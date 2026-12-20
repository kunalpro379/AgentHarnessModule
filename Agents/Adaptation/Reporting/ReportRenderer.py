from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SummaryRow:
    task_id: str
    domain: str
    status: str
    chosen_label: str = ""
    score: float | None = None
    notes: str = ""


class ReportRenderer:
    def render(self, rows: list[SummaryRow]) -> str:
        lines = ["Harness Square report", "=" * 40]
        for row in rows:
            score = "ungraded" if row.score is None else f"{row.score:.2%}"
            lines.append(f"{row.domain}/{row.task_id}: {row.status}, chosen={row.chosen_label or '-'}, score={score}")
        return "\n".join(lines)
