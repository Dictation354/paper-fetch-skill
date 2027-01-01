"""Directed transfers retain source identity independently of the file chosen."""

import hashlib
from pathlib import Path

import pytest

from paper_fetch import targeted_assets
from paper_fetch.runtime import RuntimeContext
from tests.support.asset_delivery_scenarios import PNG, SOURCE, ImageTransport
from tests.support.wiley_page_assets import png_bytes


def _row(kind):
    return {
        "asset_id": "chosen",
        "object_id": "chosen",
        "representation_id": "image-1",
        "source_anchor": "primary:/figure[1]",
        "anchor_key": "fig1",
        "kind": kind,
        "url": "https://example.test/fig1.png",
    }


@pytest.mark.parametrize("kind", ["formula", "figure"])
@pytest.mark.parametrize(
    "field",
    [
        None,
        "object_id",
        "source_anchor",
        "anchor_key",
        "representation_id",
        "kind",
        "redirect",
        "body",
        "missing_object",
        "missing_representation",
        "url_only",
    ],
)
def test_selected_download_requires_its_own_source_and_bytes(
    tmp_path, monkeypatch, kind, field
):
    row = _row(kind)
    state = targeted_assets.AssetContext("10.1000/example", "", SOURCE, assets=[row])

    def transfer(_state, selected, output, _runtime):
        path = output / "f1.png"
        path.write_bytes(b"not an image" if field == "body" else PNG)
        record = dict(
            selected[0], source_url=row["url"], download_url=row["url"], path=str(path)
        )
        if field == "redirect":
            record["source_url"] = "https://example.test/fig2.png"
        elif field == "missing_object":
            del record["object_id"]
        elif field == "missing_representation":
            del record["representation_id"]
        elif field == "url_only":
            record = {"source_url": row["url"], "path": str(path)}
        elif field and field != "body":
            record[field] = "other"
        return {"assets": [record]}

    monkeypatch.setattr(targeted_assets, "_download_selected", transfer)
    with RuntimeContext(env={}, clients={}, transport=ImageTransport()) as runtime:
        result = targeted_assets.fetch_selected_assets(
            state, asset_ids=["chosen"], runtime=runtime, output_dir=str(tmp_path)
        )
    (item,) = result["results"]
    assert row["representation_id"] == "image-1" and row["object_id"] == "chosen"
    if field:
        assert result["status"] == "error" and item["status"] == "failed"
        assert item["reason"] == (
            "asset_verification_failed"
            if field == "body"
            else "object_binding_unverified"
        )
        assert not list(tmp_path.iterdir())
    else:
        assert item["status"] == "ok" and item["representation_id"] == "image-1"
        assert Path(item["path"]).read_bytes() == PNG
    state.close()


def test_repeated_selection_verifies_same_file_without_rebinding_to_changed_bytes(
    tmp_path,
):
    state = targeted_assets.AssetContext(
        "10.1000/example", "", SOURCE, assets=[_row("figure")]
    )
    transport = ImageTransport()
    with RuntimeContext(env={}, clients={}, transport=transport) as runtime:
        original = targeted_assets.fetch_selected_assets(
            state, asset_ids=["chosen"], runtime=runtime
        )
        (item,) = original["results"]
        assert item["sha256"] == hashlib.sha256(PNG).hexdigest()
        Path(item["path"]).write_bytes(png_bytes(500, 500))
        changed = targeted_assets.fetch_selected_assets(
            state, kind="figure", runtime=runtime, output_dir=str(tmp_path)
        )
    assert changed["status"] == "error"
    assert changed["results"][0]["reason"] == "asset_verification_failed"
    assert not list(tmp_path.iterdir())
    assert transport.requests == [_row("figure")["url"]]
    state.close()


@pytest.mark.parametrize("case", ["shared", "changed", "distinct_signature"])
def test_shared_file_must_match_the_requested_source_and_its_original_digest(
    tmp_path, case
):
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    donor = _row("figure")
    other = dict(
        donor,
        object_id="other",
        asset_id="other",
        representation_id="image-2",
        source_anchor="primary:/figure[2]",
        anchor_key="fig2",
    )
    state = targeted_assets.AssetContext(
        "10.1000/example", "", SOURCE, assets=[donor, other]
    )
    local = state.temporary_dir() / "donor.png"
    updated = png_bytes(300, 300)
    local.write_bytes(updated if case == "changed" else PNG)
    donor.update(
        path=str(local),
        sha256=hashlib.sha256(PNG).hexdigest(),
        downloaded_bytes=len(PNG),
    )
    requested = donor["url"]
    if case == "distinct_signature":
        requested += "?Signature=FAKE_PRIVATE_B"
        state.remember_requests(
            [
                dict(donor, url=donor["url"] + "?Signature=FAKE_PRIVATE_A"),
                dict(other, url=requested),
            ]
        )
    transport = FixtureHtmlTransport(
        {requested: http_response(requested, updated, "image/png")}
    )
    with RuntimeContext(env={}, clients={}, transport=transport) as runtime:
        result = targeted_assets.fetch_selected_assets(
            state,
            runtime=runtime,
            output_dir=str(tmp_path),
            **(
                {"urls": [requested]}
                if case == "distinct_signature"
                else {"asset_ids": ["other"]}
            ),
        )
    (item,) = result["results"]
    assert "FAKE_PRIVATE" not in str(item)
    assert item["asset_id"] == item["object_id"] == "other"
    assert [r["url"] for r in transport.calls] == (
        [requested] if case == "distinct_signature" else []
    )
    if case == "changed":
        assert item["status"] == "failed" and not list(tmp_path.iterdir())
    else:
        assert item["status"] == "ok" and item["representation_id"] == "image-2"
        assert Path(item["path"]).read_bytes() == (
            updated if case == "distinct_signature" else PNG
        )
    state.close()


@pytest.mark.parametrize("selector", ["asset_ids", "urls"])
def test_image_command_rejects_an_attachment_or_a_source_dataset(selector, tmp_path):
    entries = [
        dict(_row(k), asset_id=k, object_id=k) for k in ("supplementary", "source_data")
    ]
    state = targeted_assets.AssetContext("10.1000/example", "", SOURCE, assets=entries)
    selectors = (
        [r["asset_id"] for r in entries]
        if selector == "asset_ids"
        else [entries[0]["url"]]
    )
    transport = ImageTransport()
    with RuntimeContext(env={}, clients={}, transport=transport) as runtime:
        result = targeted_assets.fetch_selected_assets(
            state, runtime=runtime, output_dir=str(tmp_path), **{selector: selectors}
        )
    assert not transport.requests and not list(tmp_path.iterdir())
    assert result["status"] == "error"
    assert result["results"] == [
        dict(selector=s, status="failed", reason="asset_not_found") for s in selectors
    ]
    state.close()
