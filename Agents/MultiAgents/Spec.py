from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

_UNSET = object()


@dataclass(frozen=True)
class Fixed:
    value: Any = None


@dataclass(frozen=True)
class Inherit:
    pass


@dataclass(frozen=True)
class Open:
    pass


@dataclass(frozen=True)
class Choice:
    options: tuple = ()


def _coerce_axis(raw: Any):
    if isinstance(raw, (Fixed, Inherit, Open, Choice)):
        return raw
    if not isinstance(raw, dict):
        return Open()
    kind = str(raw.get("type", "open")).lower()
    if kind == "fixed":
        return Fixed(raw.get("value"))
    if kind == "inherit":
        return Inherit()
    if kind == "choice":
        return Choice(tuple(raw.get("options") or ()))
    return Open()


def resolve_axis(axis: Any, parent_value: Any = None,
                 model_value: Any = _UNSET) -> Any:
    ax = _coerce_axis(axis)
    if isinstance(ax, Fixed):
        return ax.value
    if isinstance(ax, Inherit):
        return parent_value
    if isinstance(ax, Choice):
        if model_value is _UNSET or model_value is None:
            return ax.options[0] if ax.options else parent_value
        if model_value in ax.options:
            return model_value
        return ax.options[0] if ax.options else parent_value
    return parent_value if model_value is _UNSET else model_value


@dataclass
class AgentSpec:
    """Authority-mode axes for model-driven child agent configuration.

    Each axis maps a config field to Fixed (developer-pinned), Inherit
    (parent value), Open (model free choice), or Choice (model picks from
    developer-supplied options).
    """
    axes: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AgentSpec":
        return cls(axes={k: _coerce_axis(v) for k, v in (data or {}).items()})

    def resolve(self, parent: dict[str, Any] | None = None,
                model: dict[str, Any] | None = None) -> dict[str, Any]:
        parent = parent or {}
        model = model or {}
        out: dict[str, Any] = {}
        for key, axis in self.axes.items():
            out[key] = resolve_axis(axis, parent.get(key),
                                    model.get(key, _UNSET))
        return out

    def schema_properties(self) -> dict[str, Any]:
        props: dict[str, Any] = {}
        for key, axis in self.axes.items():
            ax = _coerce_axis(axis)
            if isinstance(ax, Open):
                props[key] = {}
            elif isinstance(ax, Choice):
                props[key] = {"enum": list(ax.options)}
        return props
