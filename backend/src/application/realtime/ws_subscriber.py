"""The dashboard subscriber: turns bus events into WebSocket messages.

It is one more Observer on the same EventBus as Phase 11. It does not save
anything, decide anything or check thresholds. It only translates an event
into { "type": ..., "payload": {...} } and passes it to the ConnectionManager.

Ids become strings and times become ISO-8601 text, because JSON has no UUID
or datetime type. zone_id and location_id are only added when the device has
them.
"""

from typing import Any
from uuid import UUID

from src.application.realtime.connection_manager import ConnectionManager
from src.domain.events.events import ActuatorStateChanged, AlertCreated, ReadingCreated


class DashboardSocketSubscriber:
    def __init__(self, clients: ConnectionManager) -> None:
        self._clients = clients

    def on_reading(self, event: ReadingCreated) -> None:
        payload: dict[str, Any] = {
            "device_id": str(event.device_id),
            "value": event.value,
            "unit": event.unit,
            "source": event.source,
            "recorded_at": event.recorded_at.isoformat(),
        }
        _add_place(payload, event.location_id, event.zone_id)
        self._send("reading.created", payload)

    def on_alert(self, event: AlertCreated) -> None:
        payload: dict[str, Any] = {
            "id": str(event.alert_id),
            "severity": event.severity,
            "message": event.message,
            "event_type": event.alert_event_type,
            "status": event.status,
            "created_at": event.created_at.isoformat(),
            "device_id": _text(event.device_id),
        }
        _add_place(payload, event.location_id, event.zone_id)
        self._send("alert.created", payload)

    def on_state(self, event: ActuatorStateChanged) -> None:
        payload: dict[str, Any] = {
            "device_id": _text(event.device_id),
            "previous_state": event.previous_state,
            "state": event.state,
        }
        _add_place(payload, event.location_id, event.zone_id)
        self._send("actuator.state_changed", payload)

    def _send(self, message_type: str, payload: dict[str, Any]) -> None:
        self._clients.send_from_any_thread({"type": message_type, "payload": payload})


def _text(value: UUID | None) -> str | None:
    return str(value) if value is not None else None


def _add_place(payload: dict[str, Any], location_id: UUID | None, zone_id: UUID | None) -> None:
    """Add location_id and zone_id only when the device has them."""
    if location_id is not None:
        payload["location_id"] = str(location_id)
    if zone_id is not None:
        payload["zone_id"] = str(zone_id)