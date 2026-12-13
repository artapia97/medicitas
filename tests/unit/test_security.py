"""Unit tests for app.security.

Covers password hashing (bcrypt), JWT creation, `_parse_networks` and
the private `_is_internal` network check. `get_current_admin_id` and
`require_internal_network` depend on FastAPI Request/HTTPAuthorization
objects and are covered in integration tests (test_access_control.py and
test_public_schedule.py respectively).

The autouse `frozen_time` fixture (2026-01-07T15:15:00+00:00) makes
JWT `iat`/`exp` deterministic and independent of the real system clock.
"""
from __future__ import annotations

from datetime import datetime, timezone
from ipaddress import ip_network

import jwt
import pytest

from app.config import settings
from app.security import (
    ALGORITHM,
    _is_internal,
    _parse_networks,
    create_access_token,
    hash_password,
    verify_password,
)


# ===========================================================================
# hash_password (RNF-01: "La contraseña se guarda con hash bcrypt")
# ===========================================================================
def test_hash_password_returns_bcrypt_string():
    h = hash_password("SuperSecret123")
    assert h.startswith("$2"), f"not bcrypt format: {h!r}"
    # Default bcrypt hashes are exactly 60 characters long.
    assert len(h) == 60


def test_hash_password_produces_different_hashes_for_same_input():
    """bcrypt uses a random salt, so hashing the same password twice differs."""
    h1 = hash_password("SuperSecret123")
    h2 = hash_password("SuperSecret123")
    assert h1 != h2


def test_hash_password_does_not_include_plaintext():
    password = "VeryUniquePlaintext-XYZ"
    h = hash_password(password)
    assert password not in h


def test_hash_password_accepts_empty_string():
    """bcrypt accepts an empty password; the 72-byte limit is enforced by
    schemas.LoginRequest, not by hash_password."""
    h = hash_password("")
    assert h.startswith("$2")
    assert verify_password("", h) is True


# ===========================================================================
# verify_password (RNF-01: "compara el hash y no recupera la contraseña")
# ===========================================================================
def test_verify_password_correct_returns_true():
    h = hash_password("SuperSecret123")
    assert verify_password("SuperSecret123", h) is True


def test_verify_password_wrong_returns_false():
    h = hash_password("SuperSecret123")
    assert verify_password("WrongPassword", h) is False


def test_verify_password_against_other_hash_fails():
    h1 = hash_password("password1")
    h2 = hash_password("password2")
    assert verify_password("password2", h1) is False
    assert verify_password("password1", h2) is False


def test_verify_password_empty_string_roundtrip():
    h = hash_password("")
    assert verify_password("", h) is True
    assert verify_password("x", h) is False


# ===========================================================================
# create_access_token (RNF-02: JWT firmado con HS256, sub + iat + exp)
# ===========================================================================
def test_create_access_token_returns_three_segment_jwt():
    token = create_access_token(1)
    assert isinstance(token, str)
    assert token.count(".") == 2


def test_create_access_token_contains_expected_claims():
    token = create_access_token(1)
    payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    assert set(payload.keys()) == {"sub", "iat", "exp"}


def test_create_access_token_sub_is_string_of_admin_id():
    token = create_access_token(42)
    payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    assert payload["sub"] == "42"
    assert isinstance(payload["sub"], str)


def test_create_access_token_uses_hs256():
    token = create_access_token(1)
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "HS256"
    assert header["typ"] == "JWT"


def test_create_access_token_signature_verifiable_with_secret():
    token = create_access_token(1)
    # Does not raise.
    jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])


def test_create_access_token_signature_fails_with_wrong_secret():
    token = create_access_token(1)
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(token, "wrong-secret", algorithms=[ALGORITHM])


def test_create_access_token_exp_matches_settings():
    """exp - iat must equal JWT_EXPIRATION_MINUTES * 60 seconds."""
    token = create_access_token(1)
    payload = jwt.decode(
        token, settings.secret_key, algorithms=[ALGORITHM],
        options={"verify_exp": False},
    )
    assert payload["exp"] - payload["iat"] == settings.jwt_expiration_minutes * 60


def test_create_access_token_exp_is_in_future():
    token = create_access_token(1)
    payload = jwt.decode(
        token, settings.secret_key, algorithms=[ALGORITHM],
        options={"verify_exp": False},
    )
    now = int(datetime.now(timezone.utc).timestamp())
    assert payload["exp"] > now
    # And no more than expiration + a small epsilon ahead of `now`.
    assert payload["exp"] <= now + settings.jwt_expiration_minutes * 60 + 5


# ===========================================================================
# _parse_networks (RNF-02: "redes configuradas como internas")
#
# `strict=False` is what lets an operator write `10.0.0.1/8` in the
# `INTERNAL_NETWORKS` env var (with host bits set) and have it normalized
# to `10.0.0.0/8`. `strict=True` would raise `ValueError`. This is the
# behavior the app relies on to parse the setting without crashing on a
# plausible operator typo.
# ===========================================================================
def test_parse_networks_accepts_canonical_cidr():
    networks = _parse_networks(["10.0.0.0/8"])
    assert len(networks) == 1
    assert networks[0] == ip_network("10.0.0.0/8")


def test_parse_networks_normalizes_host_bits():
    """A network with host bits set must be accepted and normalized.

    With `strict=True`, `ip_network("10.0.0.1/8", strict=True)` raises
    `ValueError: 10.0.0.1/8 has host bits set`. `strict=False` normalizes
    it to `10.0.0.0/8`. This test pins that behavior.
    """
    networks = _parse_networks(["10.0.0.1/8"])
    assert len(networks) == 1
    assert networks[0] == ip_network("10.0.0.0/8")


def test_parse_networks_mixed_canonical_and_host_bits():
    networks = _parse_networks(["192.168.5.5/16", "172.16.0.0/12"])
    assert len(networks) == 2
    assert networks[0] == ip_network("192.168.0.0/16")
    assert networks[1] == ip_network("172.16.0.0/12")


# ===========================================================================
# _is_internal (RNF-02: "agenda pública solo responde a redes internas")
#
# Private on purpose: the design's defaults are 127.0.0.1, ::1, 10/8,
# 172.16/12 and 192.168/16, and the function is the only place where the
# matching logic lives. Testing it directly pins the boundary behaviour
# without having to spin up a fake Request.
# ===========================================================================
@pytest.mark.parametrize("ip", [
    "127.0.0.1",         # IPv4 loopback
    "::1",               # IPv6 loopback
    "10.1.2.3",          # 10.0.0.0/8
    "172.20.0.1",        # 172.16.0.0/12
    "192.168.1.10",      # 192.168.0.0/16
    "::ffff:127.0.0.1",  # IPv4-mapped IPv6 loopback
])
def test_is_internal_accepts_internal_ips(ip):
    assert _is_internal(ip) is True


@pytest.mark.parametrize("ip", [
    "8.8.8.8",
    "11.0.0.1",          # just outside 10.0.0.0/8
    "172.32.0.1",        # just outside 172.16.0.0/12
    "192.169.0.1",       # just outside 192.168.0.0/16
    "2001:db8::1",       # public IPv6
])
def test_is_internal_rejects_external_ips(ip):
    assert _is_internal(ip) is False


@pytest.mark.parametrize("bad", [
    "",
    "not-an-ip",
    "127.0.0.1 ",        # trailing space; ipaddress rejects it
])
def test_is_internal_rejects_invalid_strings(bad):
    assert _is_internal(bad) is False