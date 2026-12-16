"""Provider-neutral HTML availability profiles and access signals."""

from __future__ import annotations

from typing import Any

from ..extraction.html.provider_rules import merged_site_rule, provider_html_rules


def site_rule_for_publisher(publisher: str | None) -> dict[str, Any]:
    return merged_site_rule(provider_html_rules(publisher))
