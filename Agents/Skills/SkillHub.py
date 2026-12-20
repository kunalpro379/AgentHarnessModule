"""Dynamic Skill Discovery & Installation Hub for HarnessAgents/.agents/skills."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .SkillRegistry import SkillRegistry


def default_harness_skills_dir() -> Path:
    from Agents.Paths import skills_dir

    return skills_dir()


class SkillHub:
    """Searches local .agents/skills, skills.sh / npx skills, and curated GitHub skill registries."""

    def __init__(self, target_skills_dir: Optional[Path] = None, extra_roots: Optional[List[Path]] = None):
        self.target_dir = Path(target_skills_dir or default_harness_skills_dir())
        self.target_dir.mkdir(parents=True, exist_ok=True)
        roots = [self.target_dir]
        for r in (extra_roots or []):
            p = Path(r)
            if p not in roots:
                roots.append(p)
        self.registry = SkillRegistry(roots)

    def load_curated_sources(self) -> Dict[str, Any]:
        for root in self.registry.roots:
            cfg = root / "registry-sources.json"
            if cfg.is_file():
                try:
                    return json.loads(cfg.read_text(encoding="utf-8"))
                except Exception:
                    pass
        return {"leaderboard": "https://skills.sh/", "registries": []}

    def search_local(self, query: str, top_k: int = 8) -> List[Dict[str, Any]]:
        matches = self.registry.match(query, top_k=top_k)
        return [
            {
                "name": skill.name,
                "description": skill.description,
                "score": score,
                "source": "local",
                "path": str(skill.skill_md),
            }
            for score, skill in matches
        ]

    def search_curated(self, query: str) -> List[Dict[str, Any]]:
        tokens = [t for t in re.split(r"\W+", (query or "").lower()) if len(t) > 1]
        sources = self.load_curated_sources()
        hits: List[Dict[str, Any]] = []
        for entry in sources.get("registries", []):
            hay = " ".join([
                entry.get("id", ""),
                entry.get("repo", ""),
                " ".join(entry.get("categories", [])),
                " ".join(entry.get("featured_skills", [])),
            ]).lower()
            if not tokens or any(tok in hay for tok in tokens):
                hits.append(entry)
        return hits

    def search_remote_cli(self, query: str, owner: str = "") -> Dict[str, Any]:
        """Runs `npx skills find` non-interactively if npx is available."""
        npx = shutil.which("npx")
        if not npx:
            return {"available": False, "results": [], "note": "npx not installed on PATH"}
        cmd = [npx, "--yes", "skills", "find"]
        if query:
            cmd.append(query)
        if owner:
            cmd.extend(["--owner", owner])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=20, shell=False)
            out = (proc.stdout or "").strip()
            return {"available": True, "returncode": proc.returncode, "output": out[:4000]}
        except Exception as exc:
            return {"available": True, "error": str(exc), "output": ""}

    def search_skills_sh_api(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        """Queries skills.sh public search endpoint if reachable."""
        if not query.strip():
            return []
        url = f"https://skills.sh/api/search?q={urllib.parse.quote(query.strip())}&limit={limit}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Hyperflow-HarnessAgent/1.0"})
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                skills = data.get("skills") if isinstance(data, dict) else data
                return skills[:limit] if isinstance(skills, list) else []
        except Exception:
            return []

    def search(self, query: str, include_remote: bool = True, owner: str = "") -> Dict[str, Any]:
        local = self.search_local(query)
        curated = self.search_curated(query)
        remote_api = self.search_skills_sh_api(query) if include_remote else []
        remote_cli = self.search_remote_cli(query, owner=owner) if (include_remote and not remote_api) else {}
        return {
            "query": query,
            "local_skills": local,
            "skills_sh_results": remote_api,
            "curated_registries": curated,
            "cli_search": remote_cli,
        }

    @staticmethod
    def _sanitize_name(raw: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9_-]+", "-", (raw or "").strip()).strip("-").lower()
        return clean or "custom-skill"

    def _download_github_skill(self, owner_repo: str, skill_name: str) -> Optional[str]:
        candidates = [
            f"https://raw.githubusercontent.com/{owner_repo}/main/skills/{skill_name}/SKILL.md",
            f"https://raw.githubusercontent.com/{owner_repo}/main/.agents/skills/{skill_name}/SKILL.md",
            f"https://raw.githubusercontent.com/{owner_repo}/main/{skill_name}/SKILL.md",
            f"https://raw.githubusercontent.com/{owner_repo}/main/SKILL.md",
        ]
        for url in candidates:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Hyperflow-HarnessAgent/1.0"})
                with urllib.request.urlopen(req, timeout=8.0) as resp:
                    text = resp.read().decode("utf-8", errors="replace")
                    if text.strip():
                        return text
            except Exception:
                continue
        return None

    def install(self, source: str, skill_name: str = "") -> Dict[str, Any]:
        """
        Installs a skill into HarnessAgents/.agents/skills/<skill_name>/SKILL.md.
        Supports:
          - owner/repo@skill_name (via GitHub raw download or `npx skills add`)
          - https://github.com/owner/repo/...
          - local directory path containing SKILL.md
        """
        src = (source or "").strip()
        if not src:
            return {"success": False, "error": "source is required"}

        # 1. Local folder install
        local_path = Path(src)
        if local_path.is_dir() and (local_path / "SKILL.md").is_file():
            name = self._sanitize_name(skill_name or local_path.name)
            dest = self.target_dir / name
            shutil.copytree(local_path, dest, dirs_exist_ok=True)
            return {"success": True, "skill": name, "path": str(dest / "SKILL.md"), "method": "local_copy"}

        # 2. Parse owner/repo@skill or GitHub URL
        owner_repo = ""
        resolved_skill = skill_name
        if "@" in src and "/" in src and not src.startswith("http"):
            owner_repo, sk = src.split("@", 1)
            resolved_skill = resolved_skill or sk
        else:
            m = re.match(r"https?://github\.com/([^/]+/[^/]+?)(?:\.git|/tree/[^/]+/(.*))?$", src)
            if m:
                owner_repo = m.group(1)
                sub = (m.group(2) or "").strip("/")
                if not resolved_skill and sub:
                    resolved_skill = sub.split("/")[-1]
            elif "/" in src and src.count("/") == 1:
                owner_repo = src

        safe_name = self._sanitize_name(resolved_skill or owner_repo.split("/")[-1])

        if owner_repo:
            content = self._download_github_skill(owner_repo, safe_name)
            if content:
                dest = self.target_dir / safe_name
                dest.mkdir(parents=True, exist_ok=True)
                (dest / "SKILL.md").write_text(content, encoding="utf-8")
                return {
                    "success": True,
                    "skill": safe_name,
                    "path": str(dest / "SKILL.md"),
                    "source": owner_repo,
                    "method": "github_raw",
                }

        # 3. Fallback: `npx skills add <source>` inside HarnessAgents workspace
        npx = shutil.which("npx")
        if npx:
            try:
                cmd = [npx, "--yes", "skills", "add", src, "-y"]
                if resolved_skill:
                    cmd.extend(["--skill", resolved_skill])
                proc = subprocess.run(
                    cmd,
                    cwd=str(self.target_dir.parents[1]),
                    capture_output=True,
                    text=True, errors="replace",
                    timeout=45,
                    shell=False,
                )
                installed = self.registry.get(safe_name)
                if proc.returncode == 0 or installed:
                    return {
                        "success": True,
                        "skill": safe_name,
                        "path": str(installed.skill_md) if installed else str(self.target_dir),
                        "method": "npx_skills",
                        "stdout": (proc.stdout or "")[:1500],
                    }
                return {"success": False, "error": proc.stderr or proc.stdout or "npx skills add failed"}
            except Exception as exc:
                return {"success": False, "error": str(exc)}

        return {"success": False, "error": f"Could not fetch skill from '{source}'"}
