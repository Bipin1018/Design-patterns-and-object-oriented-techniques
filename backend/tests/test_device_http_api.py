"""Phase 12: device HTTP. GET sampling, POST readings.

Needs the database, like the other API tests:
    docker compose exec backend pytest tests -q
"""

from collections.abc import Iterator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from src.domain.events.events import ReadingCreated
from src.infrastructure.db import SessionLocal
from src.infrastructure.persistence.models import DeviceRow, ReadingRow
from src.interfaces.api.event_bus import build_event_bus, get_event_bus
from src.main import app

client = TestClient(app)

MISSING_ID = "00000000-0000-0000-0000-000000000000"


def _set_protocol(device_id: str, protocol: str) -> None:
    with SessionLocal() as session:
        row = session.get(DeviceRow, UUID(device_id))
        assert row is not None
        row.default_config = {**row.default_config, "protocol": protocol}
        session.commit()


@pytest.fixture
def http_sensor() -> Iterator[dict]:
    """A moisture sensor that reports over HTTP. Deleted afterwards."""
    response = client.post("/api/sensors", json={"type": "moisture", "display_name": "ESP32"})
    assert response.status_code == 201
    sensor = response.json()
    _set_protocol(sensor["id"], "http")

    yield sensor

    with SessionLocal() as session:
        session.execute(delete(DeviceRow).where(DeviceRow.id == UUID(sensor["id"])))
        session.commit()


@pytest.fixture
def spy_bus() -> Iterator[list[ReadingCreated]]:
    """The routes get a test bus that also records reading.created."""
    bus = build_event_bus(SessionLocal)
    heard: list[ReadingCreated] = []
    bus.subscribe(ReadingCreated, heard.append)
    app.dependency_overrides[get_event_bus] = lambda: bus
    yield heard
    app.dependency_overrides.pop(get_event_bus, None)


def _readings(device_id: str) -> list[ReadingRow]:
    with SessionLocal() as session:
        return list(
            session.scalars(select(ReadingRow).where(ReadingRow.device_id == UUID(device_id)))
        )


def test_get_sampling_returns_the_columns(http_sensor: dict) -> None:
    response = client.get(f"/api/devices/{http_sensor['id']}/sampling")

    assert response.status_code == 200
    assert response.json() == {"sampling_interval_seconds": 300, "tracking_enabled": True}


def test_get_sampling_follows_the_patch(http_sensor: dict) -> None:
    client.patch(
        f"/api/devices/{http_sensor['id']}/sampling",
        json={"sampling_interval_seconds": 30, "tracking_enabled": False},
    )

    response = client.get(f"/api/devices/{http_sensor['id']}/sampling")

    assert response.json() == {"sampling_interval_seconds": 30, "tracking_enabled": False}


def test_get_sampling_unknown_device_is_404() -> None:
    assert client.get(f"/api/devices/{MISSING_ID}/sampling").status_code == 404


def test_post_reading_stores_http_and_publishes(
    http_sensor: dict, spy_bus: list[ReadingCreated]
) -> None:
    response = client.post(
        f"/api/devices/{http_sensor['id']}/readings", json={"value": 0.41, "unit": "vwc"}
    )

    assert response.status_code == 201
    assert response.json()["source"] == "http"
    [row] = _readings(http_sensor["id"])
    assert (float(row.value), row.unit, row.source) == (0.41, "vwc", "http")
    # Published by ingest, not by the route.
    [event] = spy_bus
    assert (event.device_id, event.source) == (UUID(http_sensor["id"]), "http")


def test_post_reading_with_tracking_off_stores_but_does_not_publish(
    http_sensor: dict, spy_bus: list[ReadingCreated]
) -> None:
    client.patch(
        f"/api/devices/{http_sensor['id']}/sampling",
        json={"sampling_interval_seconds": 300, "tracking_enabled": False},
    )

    response = client.post(
        f"/api/devices/{http_sensor['id']}/readings", json={"value": 0.3, "unit": "vwc"}
    )

    assert response.status_code == 201
    assert len(_readings(http_sensor["id"])) == 1  # stored
    assert spy_bus == []  # but not published


def test_post_reading_unknown_device_is_404_and_stores_nothing() -> None:
    response = client.post(f"/api/devices/{MISSING_ID}/readings", json={"value": 1, "unit": "vwc"})

    assert response.status_code == 404
    assert _readings(MISSING_ID) == []


def test_post_reading_with_a_blank_unit_is_400(http_sensor: dict) -> None:
    response = client.post(
        f"/api/devices/{http_sensor['id']}/readings", json={"value": 0.4, "unit": "  "}
    )

    assert response.status_code == 400
    assert "no 'unit'" in response.json()["detail"]
    assert _readings(http_sensor["id"]) == []


def test_read_now_on_an_http_device_is_refused(http_sensor: dict) -> None:
    """The backend never asks an HTTP device. It waits for the device to post."""
    response = client.post(f"/api/sensors/{http_sensor['id']}/read")

    assert response.status_code == 400
    assert "over HTTP" in response.json()["detail"]