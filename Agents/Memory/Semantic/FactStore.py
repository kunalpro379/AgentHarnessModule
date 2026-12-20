from __future__ import annotations

import json
from dataclasses import asdict

from Agents.Memory.Semantic.Claims import Claim, Op
from Agents.Memory.Semantic.Fact import Fact


def _same(a: str, b: str) -> bool:
    return a.strip("` ").casefold() == b.strip("` ").casefold()


class FactStore:
    def __init__(self, override_margin: float = 0.3) -> None:
        self.override_margin = override_margin
        self.facts: list[Fact] = []
        self.log: list[tuple[Op, Claim, str | None]] = []

    def current(self, subject: str, attribute: str) -> Fact | None:
        for f in reversed(self.facts):
            if f.key == (subject, attribute) and f.status == "active":
                return f
        return None

    def active(self) -> list[Fact]:
        return [f for f in self.facts if f.status == "active"]

    def history(self, subject: str, attribute: str) -> list[Fact]:
        return sorted((f for f in self.facts if f.key == (subject, attribute)),
                      key=lambda f: f.valid_from)

    def as_of(self, subject: str, attribute: str, t: float) -> Fact | None:
        for f in self.history(subject, attribute):
            if f.valid_from <= t and (f.valid_to is None or t < f.valid_to):
                return f
        return None

    def decide(self, claim: Claim) -> Op:
        cur = self.current(claim.subject, claim.attribute)
        if claim.kind == "delete":
            return Op.NOOP if cur is None else Op.DELETE
        if cur is None:
            return Op.ADD
        if _same(cur.value, claim.value or ""):
            return Op.UPDATE
        if claim.confidence + self.override_margin < cur.confidence:
            return Op.NOOP
        return Op.SUPERSEDE

    def apply(self, claim: Claim) -> tuple[Op, Fact | None]:
        op = self.decide(claim)
        cur = self.current(claim.subject, claim.attribute)
        if op is Op.ADD:
            return self._record(op, claim, self._insert(claim))
        if op is Op.UPDATE:
            cur.t = claim.t
            cur.confidence = 1 - (1 - cur.confidence) * (1 - claim.confidence)
            cur.support += 1
        elif op is Op.SUPERSEDE:
            new = self._insert(claim)
            cur.status, cur.valid_to, cur.superseded_by = "superseded", claim.t, new.id
            return self._record(op, claim, new)
        elif op is Op.DELETE:
            cur.status, cur.valid_to = "deleted", claim.t
        return self._record(op, claim, cur)

    def conflicts(self) -> list[Claim]:
        return [c for op, c, fid in self.log if op is Op.NOOP and fid is not None]

    def _insert(self, claim: Claim) -> Fact:
        fact = Fact(claim.subject, claim.attribute, claim.value or "", claim.t,
                    claim.confidence, claim.source, valid_from=claim.t)
        self.facts.append(fact)
        return fact

    def _record(self, op: Op, claim: Claim, fact: Fact | None) -> tuple[Op, Fact | None]:
        self.log.append((op, claim, fact.id if fact else None))
        return op, fact

    def to_json(self) -> str:
        return json.dumps([asdict(f) for f in self.facts], sort_keys=True)

    @classmethod
    def from_json(cls, s: str) -> "FactStore":
        store = cls()
        store.facts = [Fact(**d) for d in json.loads(s)]
        return store
