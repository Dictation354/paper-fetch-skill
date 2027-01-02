"""Explicit service-side publisher policy boundary for local DOM contracts."""

import pytest


@pytest.fixture
def service_side_policies(monkeypatch):
    from paper_fetch.providers.browser_runtime import service_client

    monkeypatch.setattr(service_client, "is_remote", lambda config, runtime: False)


@pytest.fixture
def native_local_environment(monkeypatch):
    """Local HTTP contracts do not depend on external IP/GeoIP services."""
    monkeypatch.setenv("BROWSER_TIMEZONE", "UTC")
    monkeypatch.setenv("BROWSER_LOCALE", "en-US")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    import os

    # Native Stealth reads its prepared certificate/GeoIP state beside the
    # shared browser cache; paper-fetch profiles and results remain isolated.
    monkeypatch.setenv(
        "INVISIBLE_PLAYWRIGHT_CACHE_DIR", os.environ["INVISIBLE_PLAYWRIGHT_ENGINE_DIR"]
    )
