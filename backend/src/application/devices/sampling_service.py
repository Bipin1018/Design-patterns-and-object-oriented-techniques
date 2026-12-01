"""Use case for the sampling settings.

Small on purpose. The rule it enforces lives in the domain, so this class only
loads, validates and saves. Putting the 5 second floor here instead would mean
a second caller could quietly skip it.
"""

from typing import Protocol
from uuid import UUID

from src.application.devices.dto import DeviceDto
from src.application.devices.mappers import device_to_dto
from src.application.readings.dto import SamplingConfigDto, UpdateSamplingRequestDto
from src.domain.devices.sampling import validate_sampling_interval
from src.infrastructure.persistence.device_repository import DeviceRepository

PROTOCOL_MQTT = "mqtt"


class DeviceNotFoundError(LookupError):
    """No device with that id. The router turns this into a 404."""


class SamplingConfigPublisher(Protocol):
    """Phase 12. Something that can tell an MQTT device its new settings.

    The MQTT bridge implements it. With no broker configured there is none, and
    a sampling change only updates the columns.
    """

    def publish_sampling_config(
        self, device_id: UUID, sampling_interval_seconds: int, tracking_enabled: bool
    ) -> None: ...


class SamplingService:
    def __init__(
        self,
        repository: DeviceRepository,
        config_publisher: SamplingConfigPublisher | None = None,
    ) -> None:
        self._repository = repository
        self._config_publisher = config_publisher

    def update_sampling(self, device_id: UUID, request: UpdateSamplingRequestDto) -> DeviceDto:
        """Write both sampling columns.

        Validated before the write, so a rejected interval leaves the row
        exactly as it was. Same order as update_zone in Phase 4.
        """
        validate_sampling_interval(request.sampling_interval_seconds)  # ValueError -> 400

        device = self._repository.update_sampling(
            device_id,
            sampling_interval_seconds=request.sampling_interval_seconds,
            tracking_enabled=request.tracking_enabled,
        )
        if device is None:
            raise DeviceNotFoundError(f"No device with id {device_id}.")

        # Phase 12. An mqtt device learns its settings from a retained message,
        # sent only when a broker is configured. An http device reads them with
        # GET .../sampling instead, so for it the columns above are enough.
        if (
            self._config_publisher is not None
            and device.default_config.get("protocol") == PROTOCOL_MQTT
        ):
            self._config_publisher.publish_sampling_config(
                device_id, device.sampling_interval_seconds, device.tracking_enabled
            )

        return device_to_dto(device)

    def get_sampling(self, device_id: UUID) -> SamplingConfigDto:
        """Phase 12. The two columns an HTTP device reads before it posts."""
        device = self._repository.get_device(device_id)
        if device is None:
            raise DeviceNotFoundError(f"No device with id {device_id}.")

        return SamplingConfigDto(
            sampling_interval_seconds=device.sampling_interval_seconds,
            tracking_enabled=device.tracking_enabled,
        )