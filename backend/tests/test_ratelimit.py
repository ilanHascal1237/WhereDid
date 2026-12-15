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


def _request(peer="10.0.0.1", xff=None):
    headers = {"x-forwarded-for": xff} if xff else {}
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=peer))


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
