"""RF-02: specialty management.

Rules derived from the design:
- name required, unique after normalization (lowercase, no accents, trimmed);
- description optional;
- no deletion, no deactivation.
"""
from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------
def test_create_specialty_returns_201(client, auth_headers):
    payload = {"name": "Cardiología", "description": "Corazón"}
    r = client.post("/api/specialties", json=payload, headers=auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert isinstance(body["id"], int)
    assert body["name"] == "Cardiología"
    assert body["description"] == "Corazón"


def test_create_specialty_without_description(client, auth_headers):
    r = client.post(
        "/api/specialties",
        json={"name": "Dermatología"},
        headers=auth_headers,
    )
    assert r.status_code == 201
    assert r.json()["description"] is None


def test_create_specialty_strips_name_whitespace(client, auth_headers):
    r = client.post(
        "/api/specialties",
        json={"name": "  Medicina General  ", "description": None},
        headers=auth_headers,
    )
    assert r.status_code == 201
    assert r.json()["name"] == "Medicina General"


def test_create_specialty_strips_description_whitespace(client, auth_headers):
    r = client.post(
        "/api/specialties",
        json={"name": "Oftalmología", "description": "   "},
        headers=auth_headers,
    )
    assert r.status_code == 201
    assert r.json()["description"] is None


def test_create_specialty_trims_description(client, auth_headers):
    r = client.post(
        "/api/specialties",
        json={"name": "Traumatología", "description": "  Huesos  "},
        headers=auth_headers,
    )
    assert r.status_code == 201
    assert r.json()["description"] == "Huesos"


# ---------------------------------------------------------------------------
# Duplicate name: case-insensitive, accent-insensitive, whitespace-trimmed
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("variant", [
    "Pediatría",       # exact match
    "pediatria",       # lowercased + no accent
    "PEDIATRÍA",       # uppercased
    "Pediatria",       # no accent
    "  pediatría  ",   # surrounding whitespace
])
def test_create_duplicate_normalized_name_rejected(client, auth_headers, variant):
    assert client.post(
        "/api/specialties",
        json={"name": "Pediatría", "description": None},
        headers=auth_headers,
    ).status_code == 201

    r = client.post(
        "/api/specialties",
        json={"name": variant, "description": None},
        headers=auth_headers,
    )
    assert r.status_code == 409, f"variant={variant!r} → {r.status_code}"
    assert "detail" in r.json()


# ---------------------------------------------------------------------------
# Required name -> 422
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_name", ["", "   ", "\t\n"])
def test_create_empty_or_whitespace_name_rejected(client, auth_headers, bad_name):
    r = client.post(
        "/api/specialties",
        json={"name": bad_name, "description": None},
        headers=auth_headers,
    )
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------
def test_list_specialties_empty(client, auth_headers):
    r = client.get("/api/specialties", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == []


def test_list_specialties_returns_all(client, auth_headers):
    for name in ("Medicina", "Odontología", "Psicología"):
        assert client.post(
            "/api/specialties",
            json={"name": name, "description": None},
            headers=auth_headers,
        ).status_code == 201

    r = client.get("/api/specialties", headers=auth_headers)
    assert r.status_code == 200
    names = {s["name"] for s in r.json()}
    assert names == {"Medicina", "Odontología", "Psicología"}


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------
def _update(client, auth_headers, specialty, **overrides):
    payload = {"name": specialty["name"], "description": specialty["description"]}
    payload.update(overrides)
    return client.put(
        f"/api/specialties/{specialty['id']}", json=payload, headers=auth_headers,
    )


def test_update_name_and_description(
    client, auth_headers, make_specialty,
):
    specialty = make_specialty(name="Neumología", description="Pulmones")
    r = _update(
        client, auth_headers, specialty,
        name="Neumología Pediátrica", description="Pulmones infantiles",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "Neumología Pediátrica"
    assert body["description"] == "Pulmones infantiles"


def test_update_same_name_accepted(client, auth_headers, make_specialty):
    specialty = make_specialty(name="Geriatría")
    r = _update(client, auth_headers, specialty, name="Geriatría")
    assert r.status_code == 200, r.text


def test_update_to_existing_normalized_name_rejected(
    client, auth_headers, make_specialty,
):
    s1 = make_specialty(name="Alergología")
    s2 = make_specialty(name="Inmunología")

    # Try to rename s2 to s1's name (case + accent + whitespace variant).
    r = _update(client, auth_headers, s2, name="  ALERGOLOGIA  ")
    assert r.status_code == 409, r.text
    assert "detail" in r.json()


def test_update_nonexistent_returns_404(client, auth_headers):
    r = client.put(
        "/api/specialties/999999",
        json={"name": "X", "description": None},
        headers=auth_headers,
    )
    assert r.status_code == 404
    assert "detail" in r.json()


# ---------------------------------------------------------------------------
# No deletion (RF-02: "Las especialidades no se eliminan ni se desactivan")
# ---------------------------------------------------------------------------
def test_delete_endpoint_not_exposed(client, auth_headers, make_specialty):
    specialty = make_specialty()
    r = client.delete(
        f"/api/specialties/{specialty['id']}", headers=auth_headers,
    )
    # No DELETE handler exists (405 from the router or 404 from the static
    # mount at "/"); what matters is the record remains.
    assert r.status_code in (404, 405), r.text

    r2 = client.get("/api/specialties", headers=auth_headers)
    assert any(s["id"] == specialty["id"] for s in r2.json())