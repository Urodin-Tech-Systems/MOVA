from __future__ import annotations

import pytest


@pytest.mark.django_db
def test_live_health_is_public(client):
    response = client.get("/api/v1/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "mova-api"}


@pytest.mark.django_db
def test_ready_health_checks_database(client):
    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


@pytest.mark.django_db
def test_sites_endpoint_denies_anonymous(client):
    response = client.get("/api/v1/sites")

    assert response.status_code in {401, 403}
