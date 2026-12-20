"""Metric regression detector across evaluation runs."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List


@dataclass(frozen=True)
class RegressionFinding:
    metric: str
    baseline: float
    current: float
    delta: float
    regressed: bool


class RegressionTracker:
    def __init__(self, tolerance: float = 0.02) -> None:
        self.tolerance = tolerance

    def compare(
        self,
        baseline_metrics: Dict[str, float],
        current_metrics: Dict[str, float],
    ) -> List[RegressionFinding]:
        findings: List[RegressionFinding] = []
        for metric, baseline in baseline_metrics.items():
            if metric not in current_metrics:
                continue
            current = current_metrics[metric]
            delta = current - baseline
            lower_better = metric.startswith("latency") or metric.endswith("cost_usd") or metric == "acl_leak_rate"
            regressed = delta > self.tolerance if lower_better else delta < -self.tolerance
            findings.append(
                RegressionFinding(
                    metric=metric,
                    baseline=baseline,
                    current=current,
                    delta=round(delta, 4),
                    regressed=regressed,
                )
            )
        return findings

    @staticmethod
    def load_metrics(path: Path) -> Dict[str, float]:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return {k: float(v) for k, v in payload["metrics"].items()}
