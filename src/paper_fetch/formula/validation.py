"""Document-scoped TeX validation and same-node MathML selection (never PDF)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..extraction.mathml import render_presentation_mathml
from . import convert
from .paths import formula_env, formula_tools_subpaths


@dataclass
class TexValidation:
    valid: bool
    error: str | None = None
    available: bool = True
    node_id: str = ""
    source_tex: str = ""
    backend: str | None = None
    mathml: dict[str, Any] | None = None


TexResponses = dict[tuple[str, bool], list[TexValidation]]
tex_responses: ContextVar[TexResponses | None] = ContextVar(
    "tex_responses", default=None
)


@dataclass
class FormulaSelection:
    node_id: str
    source_tex: str
    final_latex: str
    valid: bool
    validation_errors: list[str] = field(default_factory=list)
    backend: str | None = None
    style_degradations: list[str] = field(default_factory=list)
    equivalence: dict[str, Any] | None = None

    @property
    def degraded(self) -> bool:
        return not self.valid or bool(
            self.backend
            and (
                self.style_degradations
                or not self.equivalence
                or self.equivalence["status"] != "equivalent"
            )
        )


class TexValidationSession:
    def __init__(self) -> None:
        self.reconcile_mathml: Callable[..., tuple[str, dict]] | None = None
        self.native_mathml_latex: Callable[[ET.Element, str, str], str] | None = None
        self.session_id = uuid4().hex
        self.worker: convert.MathMLToLatexWorker | None = None
        self.unavailable: str | None = None
        self.selections: dict[tuple, FormulaSelection] = {}

    def validate(
        self,
        expression: str,
        display_mode: bool,
        *,
        node_id: str = "",
        source_tex: str = "",
        backend: str | None = None,
    ) -> TexValidation:
        if self.reconcile_mathml and backend and source_tex:
            response = self._validate(expression, display_mode, assistive=True)
        else:
            response = self._validate(expression, display_mode)
        evidence = tex_responses.get()
        if evidence is not None:
            # Preserve the worker response before any backend selection or
            # quality summary. Recompiling would replay document-local macros.
            response.node_id = node_id
            response.source_tex = source_tex
            response.backend = backend
            key = expression, display_mode
            evidence.setdefault(key, []).append(response)
        return response

    def _validate(
        self, expression: str, display_mode: bool, *, assistive: bool = False
    ) -> TexValidation:
        if self.unavailable:
            return TexValidation(False, self.unavailable, available=False)
        try:
            if self.worker is None:
                env = dict(formula_env())
                node = env.get("MATHML_TO_LATEX_NODE_BIN") or shutil.which(
                    "node", path=env.get("PATH", os.defpath)
                )
                candidates = formula_tools_subpaths("tex_validation_worker.mjs", env)
                candidates.append(
                    Path(__file__).parents[1]
                    / "resources/formula/tex_validation_worker.mjs"
                )
                script = next((p for p in candidates if p.is_file()), candidates[-1])
                if not node:
                    raise RuntimeError(
                        "MathJax validator unavailable: node executable not found"
                    )
                self.worker = convert._mathml_worker_for(
                    node_bin=node,
                    script_path=str(script),
                    cwd=script.parent,
                    env=env,
                )
            result = self.worker.request(
                {
                    "session": self.session_id,
                    "expression": expression,
                    "displayMode": display_mode,
                    "assistive": assistive,
                },
                timeout_seconds=convert.DEFAULT_TIMEOUT_SECONDS,
            )
            error = result.get("error")
            return TexValidation(
                bool(result.get("valid")),
                error.get("message") if isinstance(error, dict) else error,
                mathml=result.get("mathml"),
            )
        except (
            OSError,
            RuntimeError,
            subprocess.TimeoutExpired,
            json.JSONDecodeError,
        ) as exc:
            self.unavailable = f"MathJax validator unavailable: {exc}"
            return TexValidation(False, self.unavailable, available=False)

    def close(self) -> None:
        if self.worker is not None and not self.unavailable:
            with suppress(
                OSError, RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError
            ):
                self.worker.request(
                    {"operation": "close", "session": self.session_id},
                    timeout_seconds=5,
                )


_SESSION: ContextVar[TexValidationSession | None] = ContextVar(
    "formula_document", default=None
)


@contextmanager
def formula_validation_session(*, new_document: bool = False):
    """Nested rendering shares a document; the owner always releases its macros."""
    active = _SESSION.get()
    if active is not None and not new_document:
        yield active
        return
    session = TexValidationSession()
    token = _SESSION.set(session)
    try:
        yield session
        if active is not None:
            # A fetch can try several representations. Publish diagnostics only
            # from a completed extraction, without sharing that document's macros.
            active.selections = session.selections
    finally:
        session.close()
        _SESSION.reset(token)


def formula_diagnostics() -> list[dict[str, Any]]:
    session = _SESSION.get()
    results = []
    if session:
        for item in session.selections.values():
            data = asdict(item)
            if item.equivalence is None:
                del data["equivalence"]
            results.append(data)
    return results


def capture_formula_diagnostics(losses, *, count_fallbacks: bool = False) -> None:
    selections = formula_diagnostics()
    if not selections:
        return
    previous = {
        (d["node_id"], d["source_tex"], d["final_latex"])
        for d in losses.formula_diagnostics
        if "source_tex" in d
    }
    losses.formula_diagnostics = selections + [
        d for d in losses.formula_diagnostics if "asset_id" in d
    ]
    if count_fallbacks:
        losses.formula_fallback_count += sum(
            bool(item["source_tex"])
            and (bool(item["backend"]) or not item["valid"])
            and (item["node_id"], item["source_tex"], item["final_latex"])
            not in previous
            for item in selections
        )


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1]


def same_node_mathml(element: ET.Element | None) -> ET.Element | None:
    if element is None:
        return None
    candidates = [
        n
        for n in element.iter()
        if isinstance(n.tag, str) and _local_name(n.tag) == "math"
    ]
    return candidates[0] if len(candidates) == 1 else None


def conversion_mathml(element: ET.Element) -> ET.Element:
    """Discard converter TeX hints only on a copy, retaining captured source."""
    clone = deepcopy(element)
    for parent in clone.iter():
        for key in list(parent.attrib):
            if _local_name(key).lower() in {
                "data-paper-fetch-alttext-tex",
                "alttext",
                "alt-text",
                "tex",
                "latex",
                "data-tex",
                "data-latex",
            }:
                del parent.attrib[key]
        for child in list(parent):
            if isinstance(child.tag, str) and _local_name(child.tag) in {
                "annotation",
                "annotation-xml",
                "tex-math",
            }:
                parent.remove(child)
    return clone


def select_formula_latex(
    source_tex: str,
    mathml: ET.Element | None,
    *,
    display_mode: bool,
    node_id: str = "",
) -> FormulaSelection:
    with formula_validation_session() as session:
        raw = convert.stringify_mathml(mathml)
        selection = convert.configured_backend(formula_env())
        key = (source_tex, raw, display_mode, node_id, selection)
        if key in session.selections:
            return session.selections[key]
        selected = FormulaSelection(
            node_id or f"formula-{len(session.selections) + 1}",
            source_tex,
            source_tex,
            False,
        )
        session.selections[key] = selected

        def compile_candidate(value: str, backend: str | None = None) -> TexValidation:
            return session.validate(
                value,
                display_mode,
                node_id=selected.node_id,
                source_tex=source_tex,
                backend=backend,
            )

        if source_tex:
            validation = compile_candidate(source_tex)
            if validation.valid:
                selected.valid = True
                return selected
            selected.validation_errors.append(
                validation.error or "Source TeX validation failed"
            )
            if not validation.available:
                return selected
        if mathml is None:
            selected.validation_errors.append("No unambiguous same-node MathML")
            return selected
        prepared = conversion_mathml(mathml)
        for name in convert.backend_order(selection):
            result = convert.convert_mathml_element_to_latex(
                prepared, display_mode=display_mode, backend=name
            )
            if result.status == "ok" and result.latex:
                latex = result.latex
                if not source_tex and session.native_mathml_latex:
                    latex = session.native_mathml_latex(prepared, latex, name)
                validation = compile_candidate(latex, name)
                if validation.valid:
                    selected.backend, selected.final_latex, selected.valid = (
                        name,
                        latex,
                        True,
                    )
                    break
                selected.validation_errors.append(f"{name}: {validation.error}")
                if not validation.available:
                    return selected
            else:
                selected.validation_errors.append(f"{name}: {result.error}")
        if not selected.valid:
            expression = render_presentation_mathml(prepared)
            if expression:
                validation = compile_candidate(expression, "internal_mathml")
                if validation.valid:
                    selected.backend, selected.final_latex, selected.valid = (
                        "internal_mathml",
                        expression,
                        True,
                    )
                else:
                    selected.validation_errors.append(
                        f"internal_mathml: {validation.error}"
                    )
        if selected.valid and selected.backend:
            # Converters cannot represent every publisher font variant. Report
            # this loss instead of altering commands in the captured source TeX.
            variants = {n.get("mathvariant", "") for n in prepared.iter()}
            if re.search(r"\\sc(?![A-Za-z])", source_tex) or any(
                "small-caps" in v for v in variants
            ):
                selected.style_degradations.append("small-caps")
            if (
                source_tex
                and session.reconcile_mathml
                and validation.mathml
                and node_id
                and same_node_mathml(prepared) is prepared
            ):
                selected.final_latex, selected.equivalence = session.reconcile_mathml(
                    prepared,
                    validation.mathml,
                    source_tex,
                    selected.final_latex,
                    lambda candidate: compile_candidate(candidate, selected.backend),
                )
            if source_tex and selected.degraded:
                selected.style_degradations.append(
                    "MathML font styling may differ from source TeX"
                )
        return selected
