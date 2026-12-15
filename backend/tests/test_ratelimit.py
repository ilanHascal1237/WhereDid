"""Tests for the in-memory per-IP rate limiter."""
from types import SimpleNamespace

from app import config
from app.ratelimit import RateLimiter, client_ip


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestRateLimiter:
    def test_allows_up_to_limit_then_blocks(self):
        clock = _Clock()
        rl = RateLimiter(3, window=60, clock=clock)
        assert [rl.hit("a") for _ in range(3)] == [0, 0, 0]
        assert rl.hit("a") > 0

    def test_keys_are_independent(self):
        rl = RateLimiter(1, window=60, clock=_Clock())
        assert rl.hit("a") == 0
        assert rl.hit("b") == 0
        assert rl.hit("a") > 0

    def test_window_resets(self):
        clock = _Clock()
        rl = RateLimiter(1, window=60, clock=clock)
        rl.hit("a")
        clock.now += 30
        assert 29 < rl.hit("a") <= 30
        clock.now += 31
        assert rl.hit("a") == 0

    def test_zero_limit_disables(self):
        rl = RateLimiter(0)
        assert all(rl.hit("a") == 0 for _ in range(1000))

    def test_sweep_drops_expired_keys(self):
        clock = _Clock()
        rl = RateLimiter(5, window=60, clock=clock)
        rl.SWEEP_THRESHOLD = 10
        for i in range(10):
            rl.hit(f"old{i}")
        clock.now += 61
        rl.hit("new")
        assert set(rl._hits) == {"new"}


def _request(peer="10.0.0.1", xff=None, **extra):
    headers = {"x-forwarded-for": xff} if xff else {}
    headers.update({k.replace("_", "-"): v for k, v in extra.items()})
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=peer))


def _env(monkeypatch, **values):
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    config.reset_settings()


class TestClientIp:
    def test_ignores_forwarded_header_by_default(self):
        assert client_ip(_request(xff="1.2.3.4")) == "10.0.0.1"

    def test_uses_rightmost_forwarded_hop_when_trusted(self, monkeypatch):
        monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
        config.reset_settings()
        # The leftmost entry is client-controlled; the proxy appends the real IP
        assert client_ip(_request(xff="6.6.6.6, 203.0.113.9")) == "203.0.113.9"

    def test_falls_back_to_peer_without_header(self, monkeypatch):
        monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
        config.reset_settings()
        assert client_ip(_request()) == "10.0.0.1"

    def test_hops_counts_trusted_proxies_from_the_right(self, monkeypatch):
        _env(monkeypatch, TRUST_PROXY_HEADERS="true", TRUSTED_PROXY_HOPS="3")
        # spoofed, real client, Cloudflare edge, Render load balancer
        req = _request(xff="6.6.6.6, 203.0.113.9, 172.71.1.1, 10.1.2.3")
        assert client_ip(req) == "203.0.113.9"

    def test_too_few_hops_falls_back_to_peer(self, monkeypatch):
        _env(monkeypatch, TRUST_PROXY_HEADERS="true", TRUSTED_PROXY_HOPS="3")
        assert client_ip(_request(xff="203.0.113.9, 10.1.2.3")) == "10.0.0.1"

    def test_garbage_forwarded_entry_falls_back_to_peer(self, monkeypatch):
        _env(monkeypatch, TRUST_PROXY_HEADERS="true")
        assert client_ip(_request(xff="1.2.3.4, not-an-ip")) == "10.0.0.1"

    def test_client_ip_header_wins(self, monkeypatch):
        _env(monkeypatch, CLIENT_IP_HEADER="CF-Connecting-IP", TRUST_PROXY_HEADERS="true")
        req = _request(xff="6.6.6.6, 10.1.2.3", cf_connecting_ip="198.51.100.7")
        assert client_ip(req) == "198.51.100.7"

    def test_client_ip_header_works_without_trust_proxy_headers(self, monkeypatch):
        _env(monkeypatch, CLIENT_IP_HEADER="True-Client-IP")
        assert client_ip(_request(true_client_ip="2001:DB8::1")) == "2001:db8::1"

    def test_missing_or_bad_client_ip_header_falls_back(self, monkeypatch):
        _env(monkeypatch, CLIENT_IP_HEADER="CF-Connecting-IP", TRUST_PROXY_HEADERS="true")
        assert client_ip(_request(xff="6.6.6.6, 203.0.113.9")) == "203.0.113.9"
        assert client_ip(_request(cf_connecting_ip="junk")) == "10.0.0.1"

    def test_header_ignored_when_not_configured(self):
        assert client_ip(_request(cf_connecting_ip="198.51.100.7")) == "10.0.0.1"
