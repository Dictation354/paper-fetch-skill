"""Unit rendering uses a boundary mock; real MathJax runs in integration."""

import pytest


@pytest.fixture(autouse=True)
def mock_tex_validation(monkeypatch):
    from paper_fetch.formula.validation import TexValidation, TexValidationSession

    monkeypatch.setattr(
        TexValidationSession,
        "_validate",
        lambda self, expression, display_mode: TexValidation(True),
    )


@pytest.fixture(autouse=True)
def mock_browser_dependencies(monkeypatch):
    """Packages/runtime are explicit boundaries in ordinary unit scenarios."""
    from paper_fetch.providers.browser_runtime import api, preparation

    monkeypatch.setattr(api, "package_versions", lambda: {})
    monkeypatch.setattr(preparation, "package_versions", lambda: {})


@pytest.fixture
def service_side_policies(monkeypatch):
    """Exercise publisher policies inside the service, using existing page mocks.

    Host-to-service routing is covered separately in test_native_service_contract.
    """
    from paper_fetch.providers.browser_runtime import service_client

    monkeypatch.setattr(service_client, "is_remote", lambda config, runtime: False)
