"""HTML image and figure label attributes."""

from __future__ import annotations

import re

from ...common_patterns import FIGURE_LABEL_CORE_PATTERN

FIGURE_LABEL_PATTERN = re.compile(
    rf"^\s*{FIGURE_LABEL_CORE_PATTERN}\s*[:.]?\s*(.*)$",
    flags=re.IGNORECASE,
)
INLINE_FIGURE_SRC_ATTR = "data-paper-fetch-inline-src"
INLINE_FIGURE_ALT_ATTR = "data-paper-fetch-inline-alt"
FIGURE_IMAGE_SRC_ATTRS = (
    INLINE_FIGURE_SRC_ATTR,
    "data-lg-src",
    "data-full-src",
    "data-src",
    "data-lazy-src",
    "src",
)
