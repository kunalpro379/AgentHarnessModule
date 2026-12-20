"""Learned user preferences (key/value with support + confidence) and regex extraction from text.

Records (default file ``preferences.json``, newest 100 kept)::

    {"id", "key", "value", "source", "confidence", "support", "evidence", "created_at", "updated_at"}

Learning the same key/value again raises ``support`` and ``confidence`` instead of duplicating.
Each learn is also appended to an adaptation log (``adaptation_preferences.jsonl``).
"""
from __future__ import annotations

import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Pattern, Sequence, Tuple

from Agents.Memory.Stores.UserFiles import UserDocumentStore

PreferencePattern = Tuple[Pattern[str], str]

DEFAULT_PATTERNS: List[PreferencePattern] = [
    (re.compile(r"\b(?:i\s+prefer|always\s+use|please\s+use|format\s+as|show\s+me\s+in)\s+([^.!?\n]{3,80})", re.I),
     "preferred_style"),
    (re.compile(r"\b(?:in\s+hindi|hinglish|english|marathi|gujarati|tamil|bengali)\b", re.I), "language"),
    (re.compile(r"\b(?:pdf|word|docx|excel|xlsx|pptx|pitch\s*deck|vega|svg|cards?)\b", re.I), "deliverable_format"),
]


class PreferenceStore:
    def __init__(self, docs: UserDocumentStore, *, filename: str = "preferences.json",
                 log_filename: Optional[str] = "adaptation_preferences.jsonl",
                 patterns: Optional[Sequence[PreferencePattern]] = None, max_items: int = 100) -> None:
        self.docs = docs
        self.filename = filename
        self.log_filename = log_filename
        self.patterns = list(patterns) if patterns is not None else list(DEFAULT_PATTERNS)
        self.max_items = max_items
        self._lock = threading.RLock()

    def list(self, owner: str) -> List[Dict[str, Any]]:
        rows = self.docs.read_json(owner, self.filename, [])
        return sorted(rows, key=lambda r: -float(r.get("updated_at") or 0.0))

    def get(self, owner: str, key: str) -> Optional[Dict[str, Any]]:
        return next((p for p in self.list(owner) if p.get("key") == key), None)

    @staticmethod
    def normalize(key: str, value: str) -> Tuple[str, str]:
        clean_k = re.sub(r"\s+", "_", (key or "preference").strip().lower())[:64] or "preference"
        return clean_k, " ".join((value or "").split())[:240]

    def learn(self, owner: str, *, key: str, value: str, source: str = "chat", confidence: float = 0.85,
              evidence: str = "") -> Dict[str, Any]:
        """Upsert a preference; returns the stored record ({} when value is empty)."""
        clean_k, clean_v = self.normalize(key, value)
        if not clean_v:
            return {}
        now = time.time()
        with self._lock:
            prefs: List[Dict[str, Any]] = self.docs.read_json(owner, self.filename, [])
            rec = next((p for p in prefs
                        if p.get("key") == clean_k and str(p.get("value", "")).lower() == clean_v.lower()), None)
            if rec is not None:
                rec["support"] = int(rec.get("support", 1)) + 1
                rec["confidence"] = min(0.99, round(max(float(rec.get("confidence", confidence)), confidence) + 0.03, 3))
                rec["updated_at"] = now
                rec["source"] = source
            else:
                rec = {"id": f"pref_{uuid.uuid4().hex[:10]}", "key": clean_k, "value": clean_v, "source": source,
                       "confidence": round(confidence, 3), "support": 1, "evidence": evidence[:240],
                       "created_at": now, "updated_at": now}
                prefs.append(rec)
            self.docs.write_json(owner, self.filename, prefs[-self.max_items:])
        if self.log_filename:
            self.docs.append_jsonl(owner, self.log_filename, {"ts": now, "key": clean_k, "value": clean_v,
                                                              "source": source, "confidence": rec["confidence"]})
        return rec

    def delete(self, owner: str, pref_id: str) -> bool:
        with self._lock:
            prefs: List[Dict[str, Any]] = self.docs.read_json(owner, self.filename, [])
            kept = [p for p in prefs if p.get("id") != pref_id]
            if len(kept) == len(prefs):
                return False
            self.docs.write_json(owner, self.filename, kept)
        return True

    def extract(self, text: str) -> List[Tuple[str, str]]:
        """(key, value) candidates found in free text by the configured patterns."""
        found: List[Tuple[str, str]] = []
        raw = text or ""
        for pat, key in self.patterns:
            for m in pat.finditer(raw):
                val = (m.group(1) if m.lastindex else m.group(0)).strip(" .,;:")
                if val and len(val) >= 2:
                    found.append((key, val))
        return found
