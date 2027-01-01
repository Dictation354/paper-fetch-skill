"""Source-key navigation for Elsevier Markdown, resolved after output selection."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from urllib.parse import quote

PREFIX = "elsevier-"


def anchor_id(key: str) -> str:
    return PREFIX + quote(str(key), safe="-_.:")


def xml_anchor(node: ET.Element):
    """Mark a native XML target without writing generated markup into the source."""
    from ..extraction.rich_text import source_ref
    from ..models.segments import Link

    key = node.attrib["id"]
    return Link(source_ref(node, "anchor"), "#" + anchor_id(key), (), target_ids=(key,))
