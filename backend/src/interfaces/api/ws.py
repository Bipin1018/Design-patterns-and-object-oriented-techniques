"""WS /api/ws: the dashboard's live channel.

Browsers only. Devices never connect here: they use HTTP (Phase 12 device
routes) or MQTT. This route only keeps the socket open. Messages come from
the DashboardSocketSubscriber on the event bus, never from this file.

Course mode: every connection is accepted, with no login.
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from src.interfaces.api.event_bus import dashboard_clients

router = APIRouter(tags=["realtime"])


@router.websocket("/api/ws")
async def dashboard_socket(websocket: WebSocket) -> None:
    await dashboard_clients.connect(websocket)
    try:
        # We do not expect messages from the browser. Waiting for one is how
        # we notice the tab closed: it raises WebSocketDisconnect.
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        dashboard_clients.disconnect(websocket)