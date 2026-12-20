from __future__ import annotations

import html
import re

_TAG_RE = re.compile(r"[<>]")


def escape_xml_text(text: str) -> str:
    return html.escape(str(text), quote=False)


def escape_xml_attr(text: str) -> str:
    return html.escape(str(text), quote=True)


def wrap_tag(tag: str, content: str, attrs: dict | None = None) -> str:
    attr = ""
    for k, v in (attrs or {}).items():
        attr += f' {k}="{escape_xml_attr(v)}"'
    return f"<{tag}{attr}>{escape_xml_text(content)}</{tag}>"


def strip_tags(text: str) -> str:
    return _TAG_RE.sub("", str(text))
