"""Phase 12: the optional MQTT path. No broker is needed for these tests.

The bridge's helpers are pure functions. The ingest handler and the retained
config are tested with the database and a fake publisher.
"""

from collections.abc import Iterator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from src.infrastructure.db import SessionLocal
from src.infrastructure.mqtt.subscriber import (
    config_topic,
    device_id_from_topic,
    parse_broker_url,
    reading_topic,
)
from src.infrastructure.persistence.models import DeviceRow, ReadingRow
from src.main import _ingest_mqtt_reading, app

client = TestClient(app)

MISSING_ID = UUID("00000000-0000-0000-0000-000000000000")


class FakePublisher:
    """Records what would have been published as a retained config message."""

    def __init__(self) -> None:
        self.sent: list[tuple[UUID, int, bool]] = []

    def publish_sampling_config(self, device_id: UUID, interval: int, tracking: bool) -> None:
        self.sent.append((device_id, interval, tracking))


@pytest.fixture
def edge_kit() -> Iterator[dict[str, dict]]:
    """An edge kit: its sensors have protocol mqtt."""
    response = client.post("/api/devices/provision?family=edge")
    assert response.status_code == 201
    devices = {device["device_type"]: device for device in response.json()}
    yield devices
    with SessionLocal() as session:
        ids = [UUID(device["id"]) for device in devices.values()]
        session.execute(delete(DeviceRow).where(DeviceRow.id.in_(ids)))
        session.commit()


@pytest.fixture
def fake_broker() -> Iterator[FakePublisher]:
    publisher = FakePublisher()
    app.state.mqtt = publisher
    yield publisher
    app.state.mqtt = None


def _readings(device_id: UUID) -> list[ReadingRow]:
    with SessionLocal() as session:
        return list(session.scalars(select(ReadingRow).where(ReadingRow.device_id == device_id)))


# -- topics and URL ---------------------------------------------------------------


def test_topics_use_the_greenhouse_prefix() -> None:
    assert reading_topic(MISSING_ID) == f"greenhouse/devices/{MISSING_ID}/reading"
    assert config_topic(MISSING_ID) == f"greenhouse/devices/{MISSING_ID}/config"


def test_device_id_is_read_from_the_topic() -> None:
    assert device_id_from_topic(reading_topic(MISSING_ID)) == MISSING_ID
    assert device_id_from_topic("greenhouse/devices/not-a-uuid/reading") is None
    assert device_id_from_topic(f"greenhouse/devices/{MISSING_ID}/config") is None


def test_broker_url_is_parsed() -> None:
    assert parse_broker_url("mqtt://mosquitto:1883") == ("mosquitto", 1883)
    assert parse_broker_url("mqtt://localhost") == ("localhost", 1883)


# -- ingest -------------------------------------------------------------------------


def test_mqtt_reading_goes_through_translator_and_ingest(edge_kit: dict[str, dict]) -> None:
    sensor = UUID(edge_kit["moisture_sensor"]["id"])

    _ingest_mqtt_reading(sensor, {"value": 0.37, "unit": "vwc"})

    [row] = _readings(sensor)
    assert (float(row.value), row.unit, row.source) == (0.37, "vwc", "mqtt")


def test_unknown_device_is_dropped() -> None:
    _ingest_mqtt_reading(MISSING_ID, {"value": 0.37, "unit": "vwc"})  # must not raise

    assert _readings(MISSING_ID) == []


def test_bad_payload_is_dropped(edge_kit: dict[str, dict]) -> None:
    sensor = UUID(edge_kit["moisture_sensor"]["id"])

    _ingest_mqtt_reading(sensor, {"unit": "vwc"})  # no value; must not raise

    assert _readings(sensor) == []


# -- retained config --------------------------------------------------------------


def test_sampling_patch_on_mqtt_device_publishes_retained_config(
    edge_kit: dict[str, dict], fake_broker: FakePublisher
) -> None:
    sensor = edge_kit["moisture_sensor"]["id"]

    client.patch(
        f"/api/devices/{sensor}/sampling",
        json={"sampling_interval_seconds": 30, "tracking_enabled": True},
    )

    assert fake_broker.sent == [(UUID(sensor), 30, True)]


def test_sampling_patch_on_other_protocols_publishes_nothing(fake_broker: FakePublisher) -> None:
    response = client.post("/api/sensors", json={"type": "moisture"})
    sensor = response.json()["id"]
    try:
        client.patch(
            f"/api/devices/{sensor}/sampling",
            json={"sampling_interval_seconds": 30, "tracking_enabled": True},
        )
        assert fake_broker.sent == []
    finally:
        with SessionLocal() as session:
            session.execute(delete(DeviceRow).where(DeviceRow.id == UUID(sensor)))
            session.commit()


def test_without_a_broker_the_patch_only_updates_columns(edge_kit: dict[str, dict]) -> None:
    sensor = edge_kit["moisture_sensor"]["id"]

    response = client.patch(
        f"/api/devices/{sensor}/sampling",
        json={"sampling_interval_seconds": 30, "tracking_enabled": True},
    )

    assert response.status_code == 200
    assert response.json()["sampling_interval_seconds"] == 30