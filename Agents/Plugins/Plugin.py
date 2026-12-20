from __future__ import annotations

from typing import Any


class Plugin:
    name = "plugin"

    def init_agent(self, agent: Any) -> None:
        pass

    def context_sections(self) -> dict[str, Any]:
        return {}

    def on_event(self, event: Any) -> str:
        return ""


class PluginRegistry:
    def __init__(self):
        self._plugins: list[Plugin] = []

    def register(self, plugin: Plugin) -> None:
        self._plugins.append(plugin)

    def discover(self, directory) -> int:
        import importlib.util
        from pathlib import Path
        count = 0
        seen: set[int] = set()
        for path in sorted(Path(directory).glob("*.py")):
            if path.name.startswith("_"):
                continue
            spec = importlib.util.spec_from_file_location(
                f"harness_plugin_{path.stem}", path)
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for attr in vars(mod).values():
                if id(attr) in seen:
                    continue
                if isinstance(attr, Plugin):
                    self.register(attr)
                    seen.add(id(attr))
                    count += 1
                elif isinstance(attr, type) and issubclass(attr, Plugin) and attr is not Plugin:
                    self.register(attr())
                    seen.add(id(attr))
                    count += 1
        return count

    @property
    def plugins(self) -> list[Plugin]:
        return list(self._plugins)

    def install(self, agent: Any) -> None:
        for p in self._plugins:
            p.init_agent(agent)
            for name, fn in p.context_sections().items():
                agent.builder.add_section(name, fn)
            agent.log.subscribers.append(lambda ev, p=p: p.on_event(ev))
