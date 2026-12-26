from __future__ import annotations

import pytest

from paper_fetch.models.codec import (
    article_from_payload,
    envelope_from_payload,
    trace_from_payload,
)
from paper_fetch.models.schema import FetchEnvelope
from paper_fetch.tracing import TraceContext, trace_event
from tests.support.fetch_fixtures import sample_envelope


def test_envelope_round_trip_has_one_quality_and_acquisition_owner(monkeypatch):
    from unittest.mock import Mock

    from paper_fetch.models import codec, quality

    envelope = sample_envelope(modes={"article", "markdown", "metadata"})
    envelope.trace = [
        trace_event("fulltext", "elsevier", "fail", context=TraceContext(attempt=1)),
        trace_event("fulltext", "elsevier", "ok", context=TraceContext(attempt=2)),
    ]
    envelope.quality.confidence = "low"
    envelope.quality.semantic_losses.table_fallback_count = 1
    envelope.quality.extraction_revision -= 1
    value = envelope.to_dict()
    metrics = Mock(wraps=quality._article_body_quality_metrics)
    monkeypatch.setattr(quality, "_article_body_quality_metrics", metrics)
    for name in ("quality_from_payload", "trace_from_payload"):
        monkeypatch.setattr(codec, name, Mock(wraps=getattr(codec, name)))
    assert (
        not {"has_fulltext", "warnings", "source_trail", "token_estimate"}
        & value.keys()
    )
    assert not {"quality", "acquisition", "trace"} & value["article"].keys()
    decoded = envelope_from_payload(value)
    codec.quality_from_payload.assert_called_once()
    codec.trace_from_payload.assert_called_once()
    assert decoded.to_dict() == value
    assert decoded.quality is decoded.article.quality
    assert [event.attempt for event in decoded.trace] == [1, 2]
    standalone = article_from_payload(envelope.article.to_dict())
    assert standalone.to_dict() == envelope.article.to_dict()
    metrics.assert_not_called()


def test_removed_model_projections_and_string_trace_are_rejected():
    with pytest.raises(TypeError):
        FetchEnvelope(doi=None, source="test", has_fulltext=True)  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        trace_from_payload(["fulltext:legacy_ok"])
    value = sample_envelope(modes={"markdown"}).to_dict()
    with pytest.raises(ValueError):
        envelope_from_payload({**value, "has_fulltext": True})
    with pytest.raises(ValueError):
        envelope_from_payload({**value, "source_trail": []})
