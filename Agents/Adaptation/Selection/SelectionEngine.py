from __future__ import annotations

from pathlib import Path
from typing import Dict

from ..Evidence.EvidenceBuilder import RolloutView
from ..Proposals.ProposalEngine import ProposalEngine


class SelectionEngine:
    """Combines objective trajectory health signals with contrastive LLM selection."""

    def __init__(self, proposals: ProposalEngine):
        self.proposals = proposals

    def choose(self, task, rollouts: Dict[str, RolloutView], finals: list[str]) -> str:
        # Prefer final candidates; fall back to any valid rollout if finals failed
        pool = [lbl for lbl in finals if rollouts.get(lbl) and rollouts[lbl].deliverable.strip()]
        if not pool:
            pool = [lbl for lbl, view in rollouts.items() if view and view.deliverable.strip()]
        if not pool:
            raise ValueError("no rollout produced a deliverable")

        # Filter to zero-error rollouts if any exist
        clean = [lbl for lbl in pool if rollouts[lbl].error_count == 0]
        candidates = clean or pool
        if len(candidates) == 1:
            return candidates[0]

        mission = (
            "Choose the single best final deliverable for this task based on correctness, "
            "completeness, and low error count. Return ONLY the winning label.\n\n"
            f"Task:\n{task.instruction}\n\nCandidates:\n"
            + "\n\n".join(
                f"{label} (errors={rollouts[label].error_count}):\n{rollouts[label].deliverable[:2500]}"
                for label in candidates
            )
        )
        reply = self.proposals.selector.call(mission, Path(self.proposals.config.run_root), "select")
        for label in candidates:
            if label in reply.text:
                return label
        return candidates[0]
