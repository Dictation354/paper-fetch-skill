from __future__ import annotations

import pytest

from paper_fetch.providers.base import (
    ProviderClient,
)


class EmptyWaterfallClient(ProviderClient):
    name = "empty_waterfall"


def test_default_fetch_raw_fulltext_raises() -> None:
    client = EmptyWaterfallClient()

    with pytest.raises(NotImplementedError, match="override fetch_raw_fulltext"):
        client.fetch_raw_fulltext("10.0000/empty", {}, context=None)
