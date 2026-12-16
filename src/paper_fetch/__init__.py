"""Public package surface for paper-fetch, loaded on first access."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .acquisition import AcquisitionProvenance
    from .models.schema import (
        ArticleModel,
        FetchEnvelope,
        Metadata,
        Quality,
        RenderOptions,
        Section,
        TokenEstimateBreakdown,
    )
    from .service import fetch_paper, resolve_paper
    from .version import __version__
    from .workflow.types import FetchStrategy, PaperFetchFailure

__all__ = [
    "AcquisitionProvenance",
    "ArticleModel",
    "FetchEnvelope",
    "FetchStrategy",
    "Metadata",
    "PaperFetchFailure",
    "Quality",
    "RenderOptions",
    "Section",
    "TokenEstimateBreakdown",
    "__version__",
    "fetch_paper",
    "resolve_paper",
]


def __getattr__(name: str) -> Any:
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    if name == "__version__":
        module = ".version"
    elif name in {"FetchStrategy", "PaperFetchFailure"}:
        module = ".workflow.types"
    elif name in {"fetch_paper", "resolve_paper"}:
        module = ".service"
    elif name == "AcquisitionProvenance":
        module = ".acquisition"
    else:
        module = ".models.schema"
    value = getattr(import_module(module, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
