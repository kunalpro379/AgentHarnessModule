from __future__ import annotations

from Agents.Memory.Procedural.Procedure import Procedure


class ProcedureStore:
    def __init__(self) -> None:
        self.procedures: list[Procedure] = []

    def add(self, proc: Procedure) -> Procedure:
        for p in self.procedures:
            if (p.trigger, p.error, p.steps) == (proc.trigger, proc.error, proc.steps):
                p.support = max(p.support, proc.support)
                p.entities = sorted(set(p.entities) | set(proc.entities))
                return p
        self.procedures.append(proc)
        return proc

    def lookup(self, trigger: str, error: str) -> Procedure | None:
        matches = [p for p in self.procedures
                   if p.trigger == trigger and p.error == error]
        return max(matches, key=lambda p: (p.success_rate, p.support), default=None)

    def record_outcome(self, proc_id: str, success: bool) -> None:
        for p in self.procedures:
            if p.id == proc_id:
                if success:
                    p.successes += 1
                else:
                    p.failures += 1

    def __len__(self) -> int:
        return len(self.procedures)
