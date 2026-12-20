# agentverse/skills

Skills registry — packaged capability bundles users attach to agents.

A skill = `SKILL.md`/`manifest.yaml` (prompt section + tool list + policy)
+ optional `tools.py`. Loaded from disk dirs, single files, or packages.

| File | Contents |
|---|---|
| `skill.py` | `Skill`, `SkillManifest` (pydantic), `Skill.apply_to(builder)`. |
| `registry.py` | `SkillsRegistry` — register/get/clone (Prototype: per-agent copies) + `search()` for marketplace-style discovery. |
| `loader.py` | `SkillLoader` — `load_dir`, `load_file`, `load_package`, `scan_python_tools`. |

On-disk convention:
```
skills/<name>/
  SKILL.md        # front-matter + prompt body
  manifest.yaml   # optional structured manifest
  tools.py        # optional auto-registered tools
```
