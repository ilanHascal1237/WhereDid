"""Daily reminder push notifications (app/push, app/routes/push.py).

Encryption is checked by decrypting with an independent implementation
(http_ece, from web-push-libs) and the VAPID JWT by verifying its ES256
signature. One test delivers a real HTTP request to a local stand-in push
service. Mongo is replaced by a small in-memory collection.
"""
import base64
import http.server
import json
import threading
from datetime import datetime, timezone
from unittest.mock import patch

import http_ece
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.testclient import TestClient

import main
from app import config
from app.config import ConfigError, load_settings
from app.push import reminders, subscriptions, webpush
from app.push.webpush import PushResult, VapidKeys, b64url_decode, b64url_encode
from app.routes import push as push_routes

PUBLIC, PRIVATE = webpush.generate_vapid_keys()
KEYS = VapidKeys(PUBLIC, PRIVATE, "https://wheredid.example")
CRON = "c" * 40
FCM = "https://fcm.googleapis.com/fcm/send/abc123"


class Browser:
    """A subscriber: its own P-256 key pair and auth secret."""

    def __init__(self, endpoint=FCM):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"
        self.endpoint = endpoint

    @property
    def p256dh(self):
        return b64url_encode(
            self.key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
        )

    def subscription(self):
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": b64url_encode(self.auth)}}

    def decrypt(self, body: bytes) -> bytes:
        return http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth, version="aes128gcm")


# --- in-memory stand-in for the push_subscriptions collection --------------

class FakeSubs:
    def __init__(self):
        self.docs = {}

    @staticmethod
    def _match(doc, query):
        for k, v in query.items():
            if isinstance(v, dict) and "$ne" in v:
                if doc.get(k) == v["$ne"]:
                    return False
            elif doc.get(k) != v:
                return False
        return True

    def find(self, query=None):
        return [dict(d) for d in self.docs.values() if self._match(d, query or {})]

    def find_one(self, query):
        found = self.find(query)
        return found[0] if found else None

    def update_one(self, query, update, upsert=False):
        doc = self.docs.get(query["_id"])
        if doc is None:
            if not upsert:
                return
            doc = {"_id": query["_id"], **update.get("$setOnInsert", {})}
            self.docs[query["_id"]] = doc
        doc.update(update.get("$set", {}))
        for k, n in update.get("$inc", {}).items():
            doc[k] = doc.get(k, 0) + n

    def delete_one(self, query):
        class R:
            deleted_count = 1 if self.docs.pop(query["_id"], None) else 0
        return R()

    def count_documents(self, query):
        return len(self.find(query))

    def estimated_document_count(self):
        return len(self.docs)


@pytest.fixture
def subs():
    fake = FakeSubs()
    with patch.object(subscriptions, "collection", lambda: fake):
        yield fake


@pytest.fixture
def push_env(monkeypatch):
    monkeypatch.setenv("VAPID_PUBLIC_KEY", PUBLIC)
    monkeypatch.setenv("VAPID_PRIVATE_KEY", PRIVATE)
    monkeypatch.setenv("PUSH_CRON_TOKEN", CRON)
    config.reset_settings()
    push_routes._write_limiter = None
    for limiter in (push_routes._test_limiter, push_routes._cron_failures):
        limiter._buckets.clear()
    yield
    config.reset_settings()


client = TestClient(main.app)


def stored(browser, **overrides):
    fields = subscriptions.validate_subscribe(
        {"subscription": browser.subscription(), "timeZone": "America/Chicago", "hour": 9, **overrides}
    )
    return fields


# --- encryption and VAPID ---------------------------------------------------

class TestEncryption:
    def test_independent_implementation_decrypts_it(self):
        browser = Browser()
        payload = json.dumps({"title": "Hi", "body": "Keep your 5-day streak alive."}).encode()
        body = webpush.encrypt(payload, browser.p256dh, b64url_encode(browser.auth))
        assert browser.decrypt(body) == payload

    def test_header_layout(self):
        browser = Browser()
        salt = b"s" * 16
        body = webpush.encrypt(b"x", browser.p256dh, b64url_encode(browser.auth), salt=salt)
        assert body[:16] == salt
        assert int.from_bytes(body[16:20], "big") == webpush.RECORD_SIZE
        assert body[20] == 65 and body[21] == 0x04  # keyid is our uncompressed public key
        # 1 byte payload + 1 delimiter + 16 byte GCM tag
        assert len(body) == 21 + 65 + 18

    def test_fresh_key_and_salt_each_time(self):
        browser = Browser()
        a = webpush.encrypt(b"same", browser.p256dh, b64url_encode(browser.auth))
        b = webpush.encrypt(b"same", browser.p256dh, b64url_encode(browser.auth))
        assert a != b

    def test_wrong_auth_secret_cannot_decrypt(self):
        browser = Browser()
        body = webpush.encrypt(b"secret", browser.p256dh, b64url_encode(b"f" * 16))
        with pytest.raises(Exception):
            browser.decrypt(body)

    @pytest.mark.parametrize("p256dh,auth", [
        ("not-a-key", b64url_encode(b"0" * 16)),
        (b64url_encode(b"\x04" + b"\x00" * 64), b64url_encode(b"0" * 16)),  # not on the curve
        (None, b64url_encode(b"0" * 8)),  # short auth (p256dh filled below)
    ])
    def test_bad_subscription_keys(self, p256dh, auth):
        p256dh = p256dh or Browser().p256dh
        with pytest.raises(webpush.WebPushError):
            webpush.encrypt(b"x", p256dh, auth)

    def test_payload_cap(self):
        browser = Browser()
        with pytest.raises(webpush.WebPushError):
            webpush.encrypt(b"x" * 5000, browser.p256dh, b64url_encode(browser.auth))


class TestVapid:
    def _parse(self, header):
        assert header.startswith("vapid t=")
        token_part, key_part = header[len("vapid "):].split(", ")
        return token_part[2:], key_part[2:]

    def test_jwt_is_signed_by_our_key(self):
        token, k = self._parse(KEYS.authorization(FCM, now=1_000_000))
        assert k == PUBLIC
        head, claims, sig = token.split(".")
        assert json.loads(b64url_decode(head)) == {"typ": "JWT", "alg": "ES256"}
        body = json.loads(b64url_decode(claims))
        assert body == {"aud": "https://fcm.googleapis.com", "exp": 1_000_000 + 12 * 3600, "sub": "https://wheredid.example"}
        raw = b64url_decode(sig)
        assert len(raw) == 64
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        public = webpush.load_public_key(b64url_decode(PUBLIC))
        public.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
        with pytest.raises(InvalidSignature):
            public.verify(der, f"{head}.{claims}x".encode(), ec.ECDSA(hashes.SHA256()))

    def test_audience_is_the_endpoint_origin(self):
        token, _ = self._parse(KEYS.authorization("https://web.push.apple.com/QGa1b2c3"))
        assert json.loads(b64url_decode(token.split(".")[1]))["aud"] == "https://web.push.apple.com"

    def test_validate_rejects_mismatched_pair(self):
        other_public, _ = webpush.generate_vapid_keys()
        with pytest.raises(webpush.WebPushError, match="match"):
            VapidKeys(other_public, PRIVATE, "mailto:a@b.c").validate()
        VapidKeys(PUBLIC, PRIVATE, "mailto:a@b.c").validate()


class StubPushService(http.server.BaseHTTPRequestHandler):
    received = []
    status = 201

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        StubPushService.received.append((self.path, self.headers, body))
        self.send_response(StubPushService.status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def test_send_delivers_an_encrypted_message_over_http():
    server = http.server.HTTPServer(("127.0.0.1", 0), StubPushService)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_port}/push/xyz"
        browser = Browser(endpoint)
        StubPushService.received.clear()
        result = webpush.send(endpoint, browser.p256dh, b64url_encode(browser.auth),
                              {"title": "T", "body": "B"}, KEYS, ttl=60, topic="daily-reminder")
        assert result.ok
        path, headers, body = StubPushService.received[0]
        assert path == "/push/xyz"
        assert headers["Content-Encoding"] == "aes128gcm"
        assert headers["TTL"] == "60"
        assert headers["Topic"] == "daily-reminder"
        assert headers["Authorization"].startswith("vapid t=")
        assert json.loads(browser.decrypt(body)) == {"title": "T", "body": "B"}

        StubPushService.status = 410
        assert webpush.send(endpoint, browser.p256dh, b64url_encode(browser.auth), {}, KEYS).gone
    finally:
        StubPushService.status = 201
        server.shutdown()


def test_send_reports_network_errors_as_status_0():
    browser = Browser()
    result = webpush.send("http://127.0.0.1:9/nothing", browser.p256dh, b64url_encode(browser.auth), {}, KEYS, timeout=2)
    assert result == PushResult(0) and not result.ok and not result.gone


# --- subscription validation -------------------------------------------------

class TestValidation:
    @pytest.mark.parametrize("endpoint", [
        "https://fcm.googleapis.com/fcm/send/x",
        "https://updates.push.services.mozilla.com/wpush/v2/x",
        "https://web.push.apple.com/QOx",
        "https://wns2-par02p.notify.windows.com/w/?token=x",
    ])
    def test_known_push_services(self, endpoint):
        assert subscriptions.validate_endpoint(endpoint) == endpoint

    @pytest.mark.parametrize("endpoint", [
        "http://fcm.googleapis.com/fcm/send/x",  # not https
        "https://evil.example/fcm.googleapis.com",
        "https://fcm.googleapis.com.evil.example/x",
        "https://notfcm.googleapis.com/x",
        "https://169.254.169.254/latest/meta-data",
        "https://user:pw@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "https://fcm.googleapis.com/" + "a" * 1100,
        "",
        None,
        42,
    ])
    def test_everything_else_is_refused(self, endpoint):
        with pytest.raises(subscriptions.SubscriptionError):
            subscriptions.validate_endpoint(endpoint)

    def test_full_body(self):
        browser = Browser()
        fields = subscriptions.validate_subscribe({
            "subscription": browser.subscription(),
            "timeZone": "Europe/London",
            "hour": 8,
            "streak": {"count": 4, "lastWonDate": "2026-12-19"},
            "lastPlayedDate": "2026-12-19",
        })
        assert fields["tz"] == "Europe/London" and fields["hour"] == 8
        assert fields["streak"] == {"count": 4, "lastWonDate": "2026-12-19"}
        assert fields["lastPlayed"] == "2026-12-19"

    def test_defaults(self):
        fields = subscriptions.validate_subscribe({"subscription": Browser().subscription(), "timeZone": "UTC"})
        assert fields["hour"] == 9
        assert fields["streak"] == {"count": 0, "lastWonDate": None}
        assert fields["lastPlayed"] is None

    @pytest.mark.parametrize("change", [
        {"timeZone": "Mars/Olympus"},
        {"timeZone": None},
        {"hour": 3},
        {"hour": 23},
        {"hour": True},
        {"hour": "9"},
        {"streak": {"count": -1}},
        {"streak": {"count": 1, "lastWonDate": "yesterday"}},
        {"lastPlayedDate": "2026-1-1"},
        {"subscription": {"endpoint": FCM}},
        {"subscription": {"endpoint": FCM, "keys": {"p256dh": "AAAA", "auth": "AAAA"}}},
    ])
    def test_bad_fields(self, change):
        body = {"subscription": Browser().subscription(), "timeZone": "UTC", **change}
        with pytest.raises(subscriptions.SubscriptionError):
            subscriptions.validate_subscribe(body)


# --- who is due and what it says ---------------------------------------------

DAY = "2026-12-21"


def at(hour_utc, minute=5):
    return datetime(2026, 12, 21, hour_utc, minute, tzinfo=timezone.utc)


def sub_doc(**overrides):
    doc = {"_id": "id1", "tz": "America/New_York", "hour": 9, "streak": {"count": 0, "lastWonDate": None},
           "lastPlayed": None, "lastSent": None}
    doc.update(overrides)
    return doc


class TestDue:
    def test_from_the_chosen_hour(self):
        # 9 AM New York is 14:00 UTC in December
        assert not reminders.is_due(sub_doc(), DAY, at(13, 59))
        assert reminders.is_due(sub_doc(), DAY, at(14))
        assert reminders.is_due(sub_doc(), DAY, at(20))

    def test_not_at_night(self):
        assert not reminders.is_due(sub_doc(), DAY, datetime(2026, 12, 22, 3, 0, tzinfo=timezone.utc))  # 10 PM NY

    def test_late_hour_still_gets_one_hour(self):
        doc = sub_doc(hour=22)
        assert reminders.is_due(doc, DAY, datetime(2026, 12, 22, 3, 5, tzinfo=timezone.utc))  # 10:05 PM NY

    def test_other_time_zones(self):
        la = sub_doc(tz="America/Los_Angeles")
        assert not reminders.is_due(la, DAY, at(16))  # 8 AM LA
        assert reminders.is_due(la, DAY, at(17))  # 9 AM LA

    def test_once_per_game_date(self):
        assert not reminders.is_due(sub_doc(lastSent=DAY), DAY, at(15))
        assert reminders.is_due(sub_doc(lastSent="2026-12-20"), DAY, at(15))

    def test_not_after_playing_today(self):
        assert not reminders.is_due(sub_doc(lastPlayed=DAY), DAY, at(15))
        assert not reminders.is_due(sub_doc(streak={"count": 3, "lastWonDate": DAY}), DAY, at(15))

    def test_bad_zone_is_never_due(self):
        assert not reminders.is_due(sub_doc(tz="Nowhere/Land"), DAY, at(15))


class TestMessage:
    def test_live_streak(self):
        msg = reminders.message(sub_doc(streak={"count": 6, "lastWonDate": "2026-12-20"}), DAY)
        assert "6-day streak" in msg["body"]
        assert msg["title"] == "New WhereDid Daily" and msg["tag"] == "daily" and msg["url"].startswith("/")

    def test_one_day_streak(self):
        msg = reminders.message(sub_doc(streak={"count": 1, "lastWonDate": "2026-12-20"}), DAY)
        assert "two in a row" in msg["body"]

    def test_broken_streak_is_not_mentioned(self):
        msg = reminders.message(sub_doc(streak={"count": 6, "lastWonDate": "2026-12-18"}), DAY)
        assert "streak" not in msg["body"]
        assert msg["body"] == "Today's mystery player is up. Where did they go to college?"

    def test_previous_day_across_months(self):
        assert reminders.previous_day("2027-01-01") == "2026-12-31"


class TestSendDue:
    def test_sends_to_due_and_records_it(self, subs):
        browser = Browser()
        subscriptions.upsert(stored(browser, streak={"count": 2, "lastWonDate": "2026-12-20"}))
        sent = []

        def sender(sub, payload):
            sent.append((sub["endpoint"], payload))
            return PushResult(201)

        result = reminders.send_due(KEYS, DAY, now=at(15), sender=sender)
        assert (result.due, result.sent) == (1, 1)
        assert "2-day streak" in sent[0][1]["body"]
        assert list(subs.docs.values())[0]["lastSent"] == DAY
        # Second run the same day sends nothing.
        again = reminders.send_due(KEYS, DAY, now=at(16), sender=sender)
        assert (again.checked, again.sent) == (0, 0)
        assert len(sent) == 1

    def test_not_yet_due_is_left_for_later(self, subs):
        subscriptions.upsert(stored(Browser()))  # Chicago, 9 AM = 15:00 UTC
        result = reminders.send_due(KEYS, DAY, now=at(14), sender=lambda s, p: PushResult(201))
        assert (result.checked, result.due, result.sent) == (1, 0, 0)

    def test_gone_subscriptions_are_deleted(self, subs):
        subscriptions.upsert(stored(Browser()))
        result = reminders.send_due(KEYS, DAY, now=at(16), sender=lambda s, p: PushResult(410))
        assert result.removed == 1 and subs.docs == {}

    def test_other_failures_retry_then_give_up(self, subs):
        subscriptions.upsert(stored(Browser()))
        for n in range(1, subscriptions.MAX_FAILURES):
            result = reminders.send_due(KEYS, DAY, now=at(16), sender=lambda s, p: PushResult(500))
            assert result.failed == 1
            assert list(subs.docs.values())[0]["failures"] == n
            assert list(subs.docs.values())[0]["lastSent"] is None
        result = reminders.send_due(KEYS, DAY, now=at(16), sender=lambda s, p: PushResult(500))
        assert result.removed == 1 and subs.docs == {}

    def test_a_crashing_send_doesnt_stop_the_rest(self, subs):
        subscriptions.upsert(stored(Browser("https://fcm.googleapis.com/fcm/send/a")))
        subscriptions.upsert(stored(Browser("https://fcm.googleapis.com/fcm/send/b")))

        def sender(sub, payload):
            if sub["endpoint"].endswith("/a"):
                raise RuntimeError("boom")
            return PushResult(201)

        result = reminders.send_due(KEYS, DAY, now=at(16), sender=sender)
        assert (result.sent, result.failed) == (1, 1)

    def test_resubscribing_keeps_last_sent(self, subs):
        browser = Browser()
        subscriptions.upsert(stored(browser))
        reminders.send_due(KEYS, DAY, now=at(16), sender=lambda s, p: PushResult(201))
        subscriptions.upsert(stored(browser, hour=10))
        doc = list(subs.docs.values())[0]
        assert doc["lastSent"] == DAY and doc["hour"] == 10

    def test_overlapping_runs(self, subs):
        assert reminders._run_lock.acquire()
        try:
            assert reminders.send_due(KEYS, DAY, now=at(16)).skipped_busy
        finally:
            reminders._run_lock.release()


# --- configuration ---------------------------------------------------------

class TestConfig:
    def test_off_by_default(self):
        s = load_settings({})
        assert not s.push_enabled and s.vapid_public_key is None

    def test_on_with_both_keys(self):
        s = load_settings({"VAPID_PUBLIC_KEY": PUBLIC, "VAPID_PRIVATE_KEY": PRIVATE,
                           "FRONTEND_URL": "https://wheredid.pages.dev,https://x.example"})
        assert s.push_enabled
        assert s.vapid_subject == "https://wheredid.pages.dev"

    def test_private_key_and_token_not_in_repr(self):
        s = load_settings({"VAPID_PUBLIC_KEY": PUBLIC, "VAPID_PRIVATE_KEY": PRIVATE,
                           "VAPID_SUBJECT": "mailto:x@y.z", "PUSH_CRON_TOKEN": CRON})
        assert PRIVATE not in repr(s) and CRON not in repr(s)

    def test_one_key_alone_is_an_error(self):
        with pytest.raises(ConfigError, match="both"):
            load_settings({"VAPID_PUBLIC_KEY": PUBLIC})

    def test_mismatched_keys(self):
        other, _ = webpush.generate_vapid_keys()
        with pytest.raises(ConfigError, match="invalid"):
            load_settings({"VAPID_PUBLIC_KEY": other, "VAPID_PRIVATE_KEY": PRIVATE, "VAPID_SUBJECT": "mailto:a@b.c"})

    def test_subject_needed_without_https_origin(self):
        with pytest.raises(ConfigError, match="VAPID_SUBJECT"):
            load_settings({"VAPID_PUBLIC_KEY": PUBLIC, "VAPID_PRIVATE_KEY": PRIVATE})
        with pytest.raises(ConfigError, match="mailto"):
            load_settings({"VAPID_PUBLIC_KEY": PUBLIC, "VAPID_PRIVATE_KEY": PRIVATE, "VAPID_SUBJECT": "me"})

    def test_short_cron_token_refused_in_production(self):
        env = {"APP_ENV": "production", "MONGODB_URL": "mongodb://x", "ROUND_TOKEN_SECRET": "r" * 40,
               "FRONTEND_URL": "https://wheredid.pages.dev", "PUSH_CRON_TOKEN": "short"}
        with pytest.raises(ConfigError, match="PUSH_CRON_TOKEN"):
            load_settings(env)


# --- HTTP routes ----------------------------------------------------------

class TestRoutesWhenOff:
    def test_config_says_disabled(self):
        assert client.get("/push/config").json() == {"enabled": False, "publicKey": None}

    @pytest.mark.parametrize("path", ["/push/subscribe", "/push/unsubscribe", "/push/test", "/push/send-due"])
    def test_everything_else_404s(self, path):
        assert client.post(path, json={}).status_code == 404


class TestRoutes:
    def test_config(self, push_env):
        assert client.get("/push/config").json() == {"enabled": True, "publicKey": PUBLIC}

    def test_subscribe_update_unsubscribe(self, push_env, subs):
        browser = Browser()
        body = {"subscription": browser.subscription(), "timeZone": "America/Denver", "hour": 9,
                "streak": {"count": 1, "lastWonDate": "2026-12-19"}}
        assert client.post("/push/subscribe", json=body).status_code == 204
        doc = subscriptions.find(browser.endpoint)
        assert doc["tz"] == "America/Denver" and doc["streak"]["count"] == 1
        # The app re-sends after each Daily with the new streak / played date.
        body.update(streak={"count": 2, "lastWonDate": "2026-12-20"}, lastPlayedDate="2026-12-20")
        assert client.post("/push/subscribe", json=body).status_code == 204
        assert len(subs.docs) == 1
        assert subscriptions.find(browser.endpoint)["lastPlayed"] == "2026-12-20"
        assert client.post("/push/unsubscribe", json={"endpoint": browser.endpoint}).status_code == 204
        assert subs.docs == {}

    def test_endpoint_is_not_the_stored_id(self, push_env, subs):
        browser = Browser()
        client.post("/push/subscribe", json={"subscription": browser.subscription(), "timeZone": "UTC"})
        assert browser.endpoint not in subs.docs
        assert subscriptions.subscription_id(browser.endpoint) in subs.docs

    @pytest.mark.parametrize("body", [
        {"subscription": {"endpoint": "https://evil.example/x", "keys": {}}, "timeZone": "UTC"},
        {"timeZone": "UTC"},
        [],
    ])
    def test_subscribe_rejects_bad_bodies(self, push_env, subs, body):
        assert client.post("/push/subscribe", json=body).status_code == 400
        assert subs.docs == {}

    def test_subscribe_rejects_non_json_and_huge_bodies(self, push_env, subs):
        assert client.post("/push/subscribe", content=b"nope").status_code == 400
        assert client.post("/push/subscribe", content=b"{" + b" " * 5000 + b"}").status_code == 413

    def test_subscribe_rate_limited(self, push_env, subs):
        body = {"subscription": Browser().subscription(), "timeZone": "UTC"}
        codes = [client.post("/push/subscribe", json=body).status_code for _ in range(12)]
        assert codes[:10] == [204] * 10 and 429 in codes[10:]

    def test_new_subscriptions_stop_at_the_cap(self, push_env, subs, monkeypatch):
        existing = Browser("https://fcm.googleapis.com/fcm/send/old")
        client.post("/push/subscribe", json={"subscription": existing.subscription(), "timeZone": "UTC"})
        monkeypatch.setattr(subscriptions, "MAX_SUBSCRIPTIONS", 1)
        res = client.post("/push/subscribe", json={"subscription": Browser().subscription(), "timeZone": "UTC"})
        assert res.status_code == 503 and len(subs.docs) == 1
        # Someone already subscribed can still update theirs.
        again = client.post("/push/subscribe", json={"subscription": existing.subscription(), "timeZone": "UTC", "hour": 8})
        assert again.status_code == 204

    def test_subscribe_limit_can_be_turned_off(self, push_env, subs, monkeypatch):
        monkeypatch.setenv("PUSH_WRITE_RATE_LIMIT_PER_MINUTE", "0")
        config.reset_settings()
        body = {"subscription": Browser().subscription(), "timeZone": "UTC"}
        assert {client.post("/push/subscribe", json=body).status_code for _ in range(15)} == {204}

    def test_test_notification(self, push_env, subs):
        browser = Browser()
        client.post("/push/subscribe", json={"subscription": browser.subscription(), "timeZone": "UTC"})
        captured = {}

        def fake_send(endpoint, p256dh, auth, payload, keys, **kw):
            captured.update(endpoint=endpoint, payload=payload)
            return PushResult(201)

        with patch.object(push_routes, "send", fake_send):
            res = client.post("/push/test", json={"endpoint": browser.endpoint})
        assert res.status_code == 200 and res.json() == {"sent": True}
        assert captured["endpoint"] == browser.endpoint
        assert captured["payload"]["tag"] == "test"
        # Doesn't count as today's reminder.
        assert subscriptions.find(browser.endpoint)["lastSent"] is None

    def test_test_notification_needs_a_stored_subscription(self, push_env, subs):
        assert client.post("/push/test", json={"endpoint": FCM}).status_code == 404

    def test_test_notification_reports_push_service_errors(self, push_env, subs):
        browser = Browser()
        client.post("/push/subscribe", json={"subscription": browser.subscription(), "timeZone": "UTC"})
        with patch.object(push_routes, "send", lambda *a, **k: PushResult(410)):
            res = client.post("/push/test", json={"endpoint": browser.endpoint})
        assert res.status_code == 502
        assert subs.docs == {}  # gone, so forgotten

    def test_test_notification_rate_limited(self, push_env, subs):
        with patch.object(push_routes, "send", lambda *a, **k: PushResult(201)):
            codes = [client.post("/push/test", json={"endpoint": FCM}).status_code for _ in range(5)]
        assert codes[:3] == [404] * 3 and codes[3:] == [429, 429]

    def test_send_due_needs_the_token(self, push_env, subs):
        assert client.post("/push/send-due").status_code == 401
        assert client.post("/push/send-due", headers={"Authorization": "Bearer wrong"}).status_code == 401

    def test_send_due_locks_out_token_guessers(self, push_env, subs):
        for _ in range(10):
            client.post("/push/send-due", headers={"Authorization": "Bearer wrong"})
        res = client.post("/push/send-due", headers={"Authorization": f"Bearer {CRON}"})
        assert res.status_code == 429

    def test_send_due(self, push_env, subs):
        browser = Browser()
        client.post("/push/subscribe", json={"subscription": browser.subscription(), "timeZone": "UTC", "hour": 6})
        calls = []
        with patch.object(reminders, "send", lambda *a, **k: calls.append(a) or PushResult(201)), \
             patch.object(push_routes, "game_today", lambda: DAY), \
             patch.object(reminders, "datetime") as fake_dt:
            fake_dt.now.return_value = at(12)
            res = client.post("/push/send-due", headers={"Authorization": f"Bearer {CRON}"})
        assert res.status_code == 200
        assert res.json()["gameDate"] == DAY
        assert res.json()["sent"] == 1 and res.json()["statuses"] == {"201": 1}
        assert calls[0][0] == browser.endpoint

    def test_send_due_404_without_cron_token(self, push_env, subs, monkeypatch):
        monkeypatch.delenv("PUSH_CRON_TOKEN")
        config.reset_settings()
        assert client.post("/push/send-due", headers={"Authorization": f"Bearer {CRON}"}).status_code == 404

    def test_stats(self, push_env, subs):
        client.post("/push/subscribe", json={"subscription": Browser().subscription(), "timeZone": "UTC"})
        res = client.get("/push/stats", headers={"Authorization": f"Bearer {CRON}"})
        assert res.json() == {"subscriptions": 1}
