"""Keeps the list of open dashboard WebSockets and sends to all of them.

This class does not know about events or the database. It only sends a dict
as JSON to every browser that is connected.

Why the event loop is saved:
    The bus calls its handlers in a worker thread (the sampler runs in
    asyncio.to_thread, and normal routes run in FastAPI's thread pool).
    Sending on a WebSocket must happen on the main event loop. So we save
    that loop when the first browser connects, and send_from_any_thread()
    hands each message over to it.
"""

import asyncio
import logging
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class DashboardClient(Protocol):
    """The two things we need from a WebSocket. FastAPI's WebSocket has both."""

    async def accept(self) -> None: ...

    async def send_json(self, data: Any) -> None: ...


class ConnectionManager:
    def __init__(self) -> None:
        self._clients: set[DashboardClient] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def connect(self, client: DashboardClient) -> None:
        """Accept the socket and remember it."""
        await client.accept()
        self._loop = asyncio.get_running_loop()
        self._clients.add(client)
        logger.info("Dashboard connected (%s open)", len(self._clients))

    def disconnect(self, client: DashboardClient) -> None:
        """Forget the socket. Safe to call twice."""
        self._clients.discard(client)
        logger.info("Dashboard disconnected (%s open)", len(self._clients))

    async def broadcast(self, message: dict[str, Any]) -> None:
        """Send one message to every open dashboard.

        A socket that fails is removed, so one closed tab never stops the
        message from reaching the others.
        """
        for client in list(self._clients):
            try:
                await client.send_json(message)
            except Exception:
                self.disconnect(client)

    def send_from_any_thread(self, message: dict[str, Any]) -> None:
        """Called by the bus subscriber. Works from any thread.

        If no browser has connected yet, there is nobody to tell, so it
        returns straight away. That is also what happens under pytest.
        """
        if self._loop is None or not self._clients:
            return
        asyncio.run_coroutine_threadsafe(self.broadcast(message), self._loop)