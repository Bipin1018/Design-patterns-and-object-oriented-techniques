"""Phase 12: the dashboard WebSocket, WS /api/ws.

These use the app's real bus. The socket is only a subscriber: it forwards
what the bus publishes and never writes to the database.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from src.application.realtime.connection_manager import ConnectionManager
from src.domain.events.events import ActuatorStateChanged, AlertCreated, ReadingCreated
from src.infrastructure.db import SessionLocal
from src.infrastructure.persistence.models import DeviceRow
from src.interfaces.api.event_bus import dashboard_clients, event_bus
from src.main import app

client = TestClient(app)


@pytest.fixture
def two_sensors() -> Iterator[tuple[str, str]]:
    """Two simulation sensors. Deleted afterwards with their readings."""
    ids = [client.post("/api/sensors", json={"type": "moisture"}).json()["id"] for _ in range(2)]
    yield ids[0], ids[1]
    with SessionLocal() as session:
        session.execute(delete(DeviceRow).where(DeviceRow.id.in_([UUID(i) for i in ids])))
        session.commit()


def test_the_dashboard_socket_is_a_subscriber_on_the_bus() -> None:
    assert event_bus.handler_count(ReadingCreated) == 2  # threshold + dashboard
    assert event_bus.handler_count(AlertCreated) == 1  # dashboard
    assert event_bus.handler_count(ActuatorStateChanged) == 2  # alerts + dashboard


def test_a_read_pushes_reading_created(two_sensors: tuple[str, str]) -> None:
    sensor, _ = two_sensors

    with client.websocket_connect("/api/ws") as ws:
        value = client.post(f"/api/sensors/{sensor}/read").json()["value"]
        frame = ws.receive_json()

    assert frame["type"] == "reading.created"
    assert frame["payload"]["device_id"] == sensor
    assert frame["payload"]["value"] == pytest.approx(value)
    assert frame["payload"]["source"] == "simulation"
    assert "zone_id" not in frame["payload"]  # this sensor has no zone


def test_tracking_off_pushes_nothing(two_sensors: tuple[str, str]) -> None:
    untracked, tracked = two_sensors
    client.patch(
        f"/api/devices/{untracked}/sampling",
        json={"sampling_interval_seconds": 300, "tracking_enabled": False},
    )

    with client.websocket_connect("/api/ws") as ws:
        client.post(f"/api/sensors/{untracked}/read")  # stored, not published
        client.post(f"/api/sensors/{tracked}/read")
        frame = ws.receive_json()

    # The first frame is the tracked one: the untracked read sent nothing.
    assert frame["payload"]["device_id"] == tracked


def test_alert_and_state_events_are_forwarded() -> None:
    zone = uuid4()

    with client.websocket_connect("/api/ws") as ws:
        event_bus.publish(
            AlertCreated(
                alert_id=uuid4(),
                device_id=None,
                location_id=None,
                zone_id=zone,
                severity="warning",
                message="Moisture below zone low",
                alert_event_type="threshold.crossed",
                status="active",
                created_at=datetime.now(UTC),
            )
        )
        alert = ws.receive_json()
        event_bus.publish(
            ActuatorStateChanged(
                device_id=None, location_id=None, zone_id=None, previous_state="idle", state="off"
            )
        )
        state = ws.receive_json()

    assert alert["type"] == "alert.created"
    assert (alert["payload"]["severity"], alert["payload"]["zone_id"]) == ("warning", str(zone))
    assert state["type"] == "actuator.state_changed"
    assert (state["payload"]["previous_state"], state["payload"]["state"]) == ("idle", "off")


def test_a_closed_tab_is_forgotten() -> None:
    before = dashboard_clients.client_count
    with client.websocket_connect("/api/ws"):
        assert dashboard_clients.client_count == before + 1
    # Starlette's test client closes the socket; the route's finally removes it.
    client.get("/health")
    assert dashboard_clients.client_count == before


def test_no_browser_means_nothing_to_send() -> None:
    """Under pytest, or before any tab opens, broadcasting is a no-op."""
    ConnectionManager().send_from_any_thread({"type": "reading.created", "payload": {}})