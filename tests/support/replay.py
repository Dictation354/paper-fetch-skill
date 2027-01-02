"""Reuse immutable canonical builds across golden assertions and xdist workers.

Only unmodified canonical adapter builds opt in. Cache/retry/isolation tests use
``tests.golden_corpus.build_article_from_fixture`` directly. Every caller gets an
independent copy; the shared pickle is a trusted, session-local test artifact.
"""

import hashlib
import json
import pickle
from copy import deepcopy
from functools import cache
from pathlib import Path

from filelock import FileLock

from tests.support.layer_policy import reject
from tests.support.test_evidence import capture_reads, observe

ROOT: Path | None = None


@cache
def _build(key: str, asset_profile: str | None):
    from tests.golden_corpus import GoldenCorpusFixture, build_article_from_fixture

    sample = json.loads(key)
    fixture = GoldenCorpusFixture(sample["sample_id"], sample)
    if ROOT is None:
        raise RuntimeError("canonical reuse requires the golden session fixture")
    digest = hashlib.sha256(key.encode()).hexdigest()
    path = ROOT / f"{digest}.{asset_profile or 'default'}.pickle"
    with FileLock(str(path) + ".lock"):
        if path.exists():
            return pickle.loads(path.read_bytes())
        with capture_reads() as reads:
            article = build_article_from_fixture(fixture, asset_profile=asset_profile)
        envelope = (article, frozenset(reads))
        path.write_bytes(pickle.dumps(envelope))
        return envelope


def build_article_from_fixture(fixture, *, asset_profile=None):
    reject("full-paper replay builder")
    article, reads = _build(json.dumps(fixture.sample, sort_keys=True), asset_profile)
    observe(reads)
    return deepcopy(article)


def replay_with_content(fixture, *, asset_profile=None, download=None):
    """Return the provider's original inputs alongside a fresh canonical replay."""
    from unittest.mock import patch

    from tests import golden_corpus as corpus

    original = corpus._replay_article
    payloads = []

    def observe_payload(current, client, metadata, payload, **kwargs):
        payloads.append(payload)
        if download is not None:
            kwargs["downloaded_assets"] = download(client, metadata, payload)
        return original(current, client, metadata, payload, **kwargs)

    with patch.object(corpus, "_replay_article", observe_payload):
        article = corpus.build_article_from_fixture(
            fixture, asset_profile=asset_profile
        )
    if not payloads:
        from paper_fetch.acquisition import is_pdf_article

        assert is_pdf_article(article)
        return None, article
    (payload,) = payloads
    return payload.content, article


def freeze_reading_artifacts(
    article, dest, profile, *, root, include_refs="all", operation=None
):
    """Round-trip the model, write final artifacts and inspect the saved bytes."""
    from paper_fetch.models.codec import article_from_payload, model_to_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.acceptance.delivery_fidelity import DeliveryInput
    from paper_fetch.workflow.rendering import build_fetch_envelope

    options = RenderOptions(
        asset_profile=profile, include_refs=include_refs, max_tokens="full_text"
    )
    restored = article_from_payload(json.loads(json.dumps(model_to_payload(article))))
    envelope = build_fetch_envelope(
        restored, modes={"article", "markdown"}, render=options
    )
    request = DeliveryInput(envelope, options, operation=operation)
    return freeze_request_artifacts(request, dest, root=root)


def freeze_request_artifacts(request, dest, *, root):
    """Check the reading files for the same request as the main exports."""
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.workflow.acceptance.delivery_fidelity import (
        check_delivery as check_staging,
    )
    from paper_fetch.workflow.acceptance.fidelity import Checks as DeliveryChecks
    from tests.support.verification.delivery_fidelity import check_delivery
    from tests.support.verification.fidelity import Checks

    checks = Checks(publication=DeliveryChecks())
    save_reading_artifacts(
        dest,
        envelope=request.envelope,
        asset_profile=request.render.asset_profile,
        output_dir=root,
        checks=checks.publication,
    )
    artifacts = {
        file.name: file.read_bytes() for file in dest.iterdir() if file.is_file()
    }
    check_staging(
        checks.publication,
        request=request,
        artifacts=artifacts,
        root=root,
        destination=dest,
    )
    check_delivery(
        checks,
        request=request,
        artifacts=artifacts,
        root=root,
        destination=dest,
    )
    return artifacts, checks


def persisted_fixture_markdown(fixture, article):
    """Use the production persistence rewrite relative to this baseline's directory."""
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.rendering import (
        build_fetch_envelope,
        rewrite_markdown_asset_links,
    )
    from tests.golden_criteria import golden_criteria_asset

    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        ),
    )
    return rewrite_markdown_asset_links(
        envelope.markdown,
        envelope,
        target_path=golden_criteria_asset(fixture.doi, "extracted.md"),
    )


# Long enough to exercise the service token budget. Line breaks are intentional.
PDF_MARKDOWN = (
    "## PDF passthrough\n\n" + "First line  \nsecond line.\n\n" * 160 + "End."
)


def assert_persisted_replay(article, actual, expected):
    from paper_fetch.acquisition import is_pdf_article

    if not is_pdf_article(article):
        assert actual == expected
        return
    # The archived token estimate belongs to the original converter output.
    assert (
        actual.partition("token_estimate:")[0]
        == expected.partition("token_estimate:")[0]
    )
    assert article.sections[0].text == PDF_MARKDOWN
    assert actual.count(PDF_MARKDOWN) == 1
