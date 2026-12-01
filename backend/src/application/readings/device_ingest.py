"""Phase 12. Readings a device sends to us: device HTTP and MQTT.

Both paths do exactly the same two things:

    1. the Phase 5 translator turns the body into a Reading
    2. ReadingIngest.record saves it, and publishes reading.created if tracked

This class does not parse anything itself and does not publish anything
itself. That keeps one translator and one publish point for every reading.
"""

import logging
from typing import Any
from uuid import UUID

from src.application.readings.dto import ReadingDto
from src.application.readings.service import DeviceNotFoundError, ReadingIngest
from src.domain.sensors.errors import AdapterError
from src.infrastructure.adapters.sensors.mqtt import MqttSensorAdapter
from src.infrastructure.persistence.device_repository import DeviceRepository

logger = logging.getLogger(__name__)


class DeviceReadingIngest:
    def __init__(
        self,
        devices: DeviceRepository,
        ingest: ReadingIngest,
        translator: MqttSensorAdapter,
    ) -> None:
        self._devices = devices
        self._ingest = ingest
        self._translator = translator

    def receive(self, device_id: UUID, payload: dict[str, Any], source: str) -> ReadingDto:
        """Translate, then ingest. source is "http" or "mqtt".

        Unknown device: logged and dropped (the HTTP route answers 404).
        Bad payload or an actuator id: AdapterError (the HTTP route answers 400).
        """
        device = self._devices.get_device(device_id)
        if device is None or device.id is None:
            logger.warning("Dropped a %s reading for unknown device %s", source, device_id)
            raise DeviceNotFoundError(f"No device with id {device_id}.")

        if device.role != "sensor":
            raise AdapterError(f"Device {device_id} is an actuator, not a sensor.")

        reading = self._translator.translate(device, payload, source=source)
        return self._ingest.record(device.id, reading)