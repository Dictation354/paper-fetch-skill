"""Batch lookup scans each distinct output directory once."""

from pathlib import Path

from paper_fetch.delivery.lookup import lookup_receipts


def test_batch_scans_each_input_directory_once(tmp_path, monkeypatch):
    original_glob = Path.glob
    scans = []

    def glob(path, pattern, **kwargs):
        scans.append((path, pattern))
        return original_glob(path, pattern, **kwargs)

    monkeypatch.setattr(Path, "glob", glob)
    dois = ["10.1000/example", "10.1000/second", "10.1000/example"]
    assert lookup_receipts(dois, [tmp_path, tmp_path]) == {}
    assert scans == [(tmp_path / ".paper-fetch-results", "*/*/manifest.json")]
