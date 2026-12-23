from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _installed_nginx_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHOPSTACK_NGINX_VERSION", "1.28.0")
