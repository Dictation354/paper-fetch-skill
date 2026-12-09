"""Use a prepared Invisible engine for local browser integration tests."""

import pytest


def prepare_offline_byparr(monkeypatch: pytest.MonkeyPatch) -> None:
    from invisible_core import _geo, _security_state
    from invisible_core.download import engine_status

    if not engine_status()[0]:
        pytest.skip("requires a prepared Invisible executable")

    def offline_egress_ip(_proxy):
        raise _geo.GeoTimezoneError("Offline browser test")

    # These tests use a fixed timezone and locale and serve their own responses.
    monkeypatch.setattr(_geo, "discover_egress_ip", offline_egress_ip)
    monkeypatch.setattr(_security_state, "ensure_security_state", lambda **_: None)
