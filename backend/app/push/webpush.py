"""Web Push delivery: VAPID signing and payload encryption, standard library
plus ``cryptography``.

A push message is an HTTPS POST to the subscription's endpoint (a URL on the
browser vendor's push service: Google FCM, Mozilla autopush, Apple, Microsoft
WNS). Two standards are involved:

- RFC 8292 (VAPID): the request carries a short-lived JWT signed with our
  P-256 private key, so the push service knows the message comes from the
  server whose public key the browser subscribed with.
- RFC 8291 + RFC 8188 (aes128gcm): the payload is encrypted to the
  subscription's own P-256 key (``p256dh``) and auth secret, so the push
  service can't read it.

This is the same work the ``pywebpush`` package does, written out here so
the image needs only ``cryptography`` (no requests/aiohttp stack). It is
checked against an independent implementation (``http_ece``) in
tests/test_push.py.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# One record holds the whole payload. Push services accept at least 4096
# bytes of body; our payloads are a few hundred.
RECORD_SIZE = 4096
MAX_PAYLOAD_BYTES = 3000
# How long the push service keeps an undelivered message (phone off). A day
# old reminder is worthless, so 12 hours.
DEFAULT_TTL = 12 * 60 * 60
VAPID_TOKEN_LIFETIME = 12 * 60 * 60


class WebPushError(ValueError):
    """Bad key material or payload (a bug or a bad subscription, not the network)."""


def b64url_decode(value: str) -> bytes:
    value = value.strip()
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def _public_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def load_public_key(raw: bytes) -> ec.EllipticCurvePublicKey:
    if len(raw) != 65 or raw[0] != 0x04:
        raise WebPushError("P-256 public key must be 65 bytes, uncompressed")
    try:
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    except ValueError as exc:
        raise WebPushError("not a point on P-256") from exc


@dataclass(frozen=True)
class VapidKeys:
    """Our application server key pair, as base64url strings.

    ``public_key`` is the 65-byte uncompressed point the browser needs as
    ``applicationServerKey``; ``private_key`` the 32-byte private scalar.
    This is the format ``npx web-push generate-vapid-keys`` and
    scripts/generate_vapid_keys.py print.
    """

    public_key: str
    private_key: str
    subject: str

    def private(self) -> ec.EllipticCurvePrivateKey:
        try:
            scalar = int.from_bytes(b64url_decode(self.private_key), "big")
            key = ec.derive_private_key(scalar, ec.SECP256R1())
        except (ValueError, TypeError) as exc:
            raise WebPushError("VAPID private key is not a base64url P-256 key") from exc
        return key

    def validate(self) -> None:
        """Raise WebPushError unless the two keys are a matching P-256 pair."""
        try:
            raw_private = b64url_decode(self.private_key)
            raw_public = b64url_decode(self.public_key)
        except (ValueError, TypeError) as exc:
            raise WebPushError("VAPID keys must be base64url") from exc
        if len(raw_private) != 32:
            raise WebPushError("VAPID private key must be 32 bytes")
        load_public_key(raw_public)
        if _public_bytes(self.private().public_key()) != raw_public:
            raise WebPushError("VAPID public key doesn't match the private key")

    def authorization(self, endpoint: str, now: Optional[float] = None) -> str:
        """The ``Authorization: vapid t=..., k=...`` header for one endpoint."""
        parsed = urllib.parse.urlsplit(endpoint)
        now = time.time() if now is None else now
        header = b64url_encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        claims = {
            "aud": f"{parsed.scheme}://{parsed.netloc}",
            "exp": int(now) + VAPID_TOKEN_LIFETIME,
            "sub": self.subject,
        }
        body = b64url_encode(json.dumps(claims, separators=(",", ":")).encode())
        signing_input = f"{header}.{body}".encode("ascii")
        der = self.private().sign(signing_input, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        signature = b64url_encode(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        return f"vapid t={header}.{body}.{signature}, k={self.public_key}"


def generate_vapid_keys() -> tuple[str, str]:
    """A fresh (public, private) pair in base64url."""
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, "big")
    return b64url_encode(_public_bytes(key.public_key())), b64url_encode(private)


def encrypt(
    payload: bytes,
    p256dh: str,
    auth: str,
    *,
    salt: Optional[bytes] = None,
    server_key: Optional[ec.EllipticCurvePrivateKey] = None,
) -> bytes:
    """Encrypt ``payload`` for one subscription (RFC 8291, aes128gcm).

    Returns the request body: the RFC 8188 header (salt, record size, our
    ephemeral public key) followed by the single encrypted record. ``salt``
    and ``server_key`` are random unless given (tests pin them).
    """
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise WebPushError("payload too large")
    try:
        ua_public_raw = b64url_decode(p256dh)
        auth_secret = b64url_decode(auth)
    except (ValueError, TypeError) as exc:
        raise WebPushError("subscription keys must be base64url") from exc
    if len(auth_secret) != 16:
        raise WebPushError("auth secret must be 16 bytes")
    ua_public = load_public_key(ua_public_raw)

    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_public_raw = _public_bytes(server_key.public_key())
    salt = salt if salt is not None else os.urandom(16)
    ecdh_secret = server_key.exchange(ec.ECDH(), ua_public)

    # RFC 8291 section 3.4: mix in the auth secret and both public keys.
    prk_key = _hmac(auth_secret, ecdh_secret)
    key_info = b"WebPush: info\x00" + ua_public_raw + as_public_raw
    ikm = _hmac(prk_key, key_info + b"\x01")
    # RFC 8188 section 2.2/2.3: content key and nonce from the salt.
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]

    # One record, so it is also the last one: padding delimiter 0x02.
    ciphertext = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    header = salt + struct.pack("!IB", RECORD_SIZE, len(as_public_raw)) + as_public_raw
    return header + ciphertext


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Push services answer directly; a redirect would point our POST at a
    host that isn't on the allow-list (app/push/subscriptions.py)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


@dataclass(frozen=True)
class PushResult:
    status: int  # HTTP status from the push service, 0 for a network error

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def gone(self) -> bool:
        """The subscription no longer exists (unsubscribed, app removed):
        delete it and never send to it again."""
        return self.status in (404, 410)


def send(
    endpoint: str,
    p256dh: str,
    auth: str,
    payload: dict,
    keys: VapidKeys,
    *,
    ttl: int = DEFAULT_TTL,
    urgency: str = "normal",
    topic: Optional[str] = None,
    timeout: float = 10.0,
) -> PushResult:
    """Encrypt ``payload`` (as JSON) and POST it to the push service."""
    body = encrypt(json.dumps(payload, separators=(",", ":")).encode(), p256dh, auth)
    headers = {
        "Authorization": keys.authorization(endpoint),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(ttl),
        "Urgency": urgency,
    }
    if topic:
        # A newer message with the same topic replaces an undelivered one,
        # so a phone that was off gets one reminder, not a pile.
        headers["Topic"] = topic
    request = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    try:
        with _opener.open(request, timeout=timeout) as response:
            return PushResult(response.status)
    except urllib.error.HTTPError as exc:
        return PushResult(exc.code)
    except (urllib.error.URLError, OSError):
        return PushResult(0)
