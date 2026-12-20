from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from Agents.Types.Memory import MemoryEntry, Metadata, SearchOptions


class FileMemoryStore:
    name = "files"

    def __init__(self, directory: str | Path) -> None:
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def _slug(self, content: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", content.lower()).strip("-")
        return (slug[:40] or "note") + "-" + uuid.uuid4().hex[:6]

    def _meta_path(self, entry_id: str) -> Path:
        return self.dir / f"{entry_id}.json"

    def add(self, content: str, metadata: Metadata | None = None) -> MemoryEntry:
        entry_id = uuid.uuid4().hex[:12]
        meta = dict(metadata or {})
        meta.update({"id": entry_id, "created": time.time()})
        md_name = f"{self._slug(content)}.md"
        (self.dir / md_name).write_text(content, encoding="utf-8")
        meta["file"] = md_name
        self._meta_path(entry_id).write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        return MemoryEntry(content=content, store_name=self.name, metadata=meta)

    def _iter(self):
        for mp in sorted(self.dir.glob("*.json")):
            try:
                meta = json.loads(mp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            md = self.dir / str(meta.get("file") or mp.with_suffix(".md").name)
            content = ""
            if md.exists():
                try:
                    content = md.read_text(encoding="utf-8")
                except OSError:
                    pass
            yield meta.get("id", mp.stem), mp, md, content, meta

    def search(self, query: str, options: SearchOptions | None = None
               ) -> list[MemoryEntry]:
        opts = options or {}
        limit = int(opts.get("max_search_results")
                    or opts.get("top_k") or 10)
        q = (query or "").lower()
        scored = []
        for eid, mp, md, content, meta in self._iter():
            text = (content + " " + json.dumps(meta, default=str)).lower()
            score = sum(1 for tok in q.split() if tok and tok in text)
            scored.append((score, meta.get("created", 0), eid, content, meta))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [MemoryEntry(content=c, store_name=self.name,
                            metadata=m | {"id": eid})
                for _, _, eid, c, m in scored[:limit]]

    def remove(self, entry_id: str) -> bool:
        for eid, mp, md, content, meta in list(self._iter()):
            if eid != entry_id:
                continue
            for p in (mp, md):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            return True
        return False
