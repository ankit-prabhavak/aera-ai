"""Client IP resolution: X-Forwarded-For is trusted only through the configured proxy count."""

from types import SimpleNamespace

import pytest

from app.api.deps import client_ip
from app.core.config import get_settings


def req(xff: str | None, peer: str = "10.0.0.9", **extra: str):
    headers = {"x-forwarded-for": xff} if xff is not None else {}
    headers.update({k.replace("_", "-"): v for k, v in extra.items()})
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers)


@pytest.fixture
def hops(monkeypatch):
    def set_hops(n: int) -> None:
        monkeypatch.setattr(get_settings(), "trusted_proxy_count", n)

    return set_hops


def test_default_ignores_forwarded_header(hops):
    hops(0)
    assert client_ip(req("1.2.3.4")) == "10.0.0.9"


def test_one_proxy_uses_rightmost_and_ignores_spoofed_prefix(hops):
    hops(1)
    assert client_ip(req("6.6.6.6, 203.0.113.7")) == "203.0.113.7"


def test_two_proxies_use_second_from_right(hops):
    hops(2)
    assert client_ip(req("6.6.6.6, 203.0.113.7, 10.1.1.1")) == "203.0.113.7"


def test_short_missing_or_invalid_header_falls_back_to_peer(hops):
    hops(2)
    assert client_ip(req("203.0.113.7")) == "10.0.0.9"
    hops(1)
    assert client_ip(req(None)) == "10.0.0.9"
    assert client_ip(req("not-an-ip")) == "10.0.0.9"


SECRET = "s" * 40


def test_bff_header_is_trusted_only_with_the_matching_secret(hops, monkeypatch):
    from pydantic import SecretStr

    hops(1)
    monkeypatch.setattr(get_settings(), "bff_shared_secret", SecretStr(SECRET))
    assert client_ip(req("9.9.9.9", x_client_ip="203.0.113.5", x_bff_secret=SECRET)) == "203.0.113.5"
    # wrong secret, or no secret: the claimed address is ignored
    assert client_ip(req("9.9.9.9", x_client_ip="203.0.113.5", x_bff_secret="w" * 40)) == "9.9.9.9"
    assert client_ip(req("9.9.9.9", x_client_ip="203.0.113.5")) == "9.9.9.9"
    # garbage address with the right secret falls through to the proxy logic
    assert client_ip(req("9.9.9.9", x_client_ip="nope", x_bff_secret=SECRET)) == "9.9.9.9"


def test_bff_header_ignored_when_no_secret_configured(hops):
    hops(0)
    assert client_ip(req(None, x_client_ip="203.0.113.5", x_bff_secret=SECRET)) == "10.0.0.9"
