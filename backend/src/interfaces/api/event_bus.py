"""Creates the one event bus for the app and connects the subscribers.

Routes get this bus through get_event_bus. The sampler in main.py uses
event_bus directly. Phase 12 adds the dashboard WebSocket here, as one more
subscriber. No publisher changed for it.
"""

from src.application.alerts.subscribers import (
    AlertPersistenceSubscriber,
    MoistureThresholdSubscriber,
    SessionFactory,
)
from src.application.realtime.connection_manager import ConnectionManager
from src.application.realtime.ws_subscriber import DashboardSocketSubscriber
from src.domain.events.bus import EventBus
from src.domain.events.events import (
    ActuatorStateChanged,
    AlertCreated,
    CommandFailed,
    ReadingCreated,
    ThresholdCrossed,
)
from src.infrastructure.db import SessionLocal


def build_event_bus(
    session_factory: SessionFactory = SessionLocal,
    dashboard_clients: ConnectionManager | None = None,
) -> EventBus:
    bus = EventBus()

    threshold = MoistureThresholdSubscriber(bus, session_factory)
    alerts = AlertPersistenceSubscriber(bus, session_factory)

    bus.subscribe(ReadingCreated, threshold.on_reading)
    bus.subscribe(ThresholdCrossed, alerts.on_threshold)
    bus.subscribe(CommandFailed, alerts.on_command)
    bus.subscribe(ActuatorStateChanged, alerts.on_state)

    # Phase 12: the dashboard socket is one more subscriber. It only forwards.
    # Tests that build their own bus can leave it out.
    if dashboard_clients is not None:
        dashboard = DashboardSocketSubscriber(dashboard_clients)
        bus.subscribe(ReadingCreated, dashboard.on_reading)
        bus.subscribe(AlertCreated, dashboard.on_alert)
        bus.subscribe(ActuatorStateChanged, dashboard.on_state)

    return bus


# The open dashboard sockets. ws.py adds and removes them.
dashboard_clients = ConnectionManager()

# One bus for the whole app.
event_bus = build_event_bus(dashboard_clients=dashboard_clients)


def get_event_bus() -> EventBus:
    """FastAPI dependency. Always returns the same bus."""
    return event_bus