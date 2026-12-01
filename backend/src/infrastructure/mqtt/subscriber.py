"""The optional MQTT connection (Phase 12).

Started only when MQTT_BROKER_URL is set. Without it, nothing here runs, and
the course demo works the same.

It does two jobs, and both are transport only:

1. Listen on greenhouse/devices/{device_id}/reading. For each message it reads
   the device id from the topic, turns the body into a dict and calls
   on_reading(device_id, payload). main.py supplies on_reading, which runs the
   Phase 5 translator and ReadingIngest. Nothing here parses a reading or
   publishes a domain event.

2. Publish the retained greenhouse/devices/{device_id}/config message when the
   sampling settings of an mqtt device change. "Retained" means the broker
   keeps the last one, so a device that connects later still receives it.

paho runs its own network thread (loop_start), so on_reading is called from
that thread, the same way the sampler runs in a worker thread.
"""

import json
import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import paho.mqtt.client as mqtt

logger = logging.getLogger(__name__)

TOPIC_PREFIX = "greenhouse/devices"
READING_TOPICS = f"{TOPIC_PREFIX}/+/reading"  # + matches one device id

ReadingHandler = Callable[[UUID, dict[str, Any]], None]


def reading_topic(device_id: UUID | str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/reading"


def config_topic(device_id: UUID | str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/config"


def parse_broker_url(url: str) -> tuple[str, int]:
    """mqtt://mosquitto:1883 -> ("mosquitto", 1883). The port defaults to 1883."""
    parsed = urlparse(url if "://" in url else f"mqtt://{url}")
    if not parsed.hostname:
        raise ValueError(f"MQTT_BROKER_URL has no host: {url!r}")
    return parsed.hostname, parsed.port or 1883


def device_id_from_topic(topic: str) -> UUID | None:
    """greenhouse/devices/<uuid>/reading -> the UUID, or None if it is not one."""
    parts = topic.split("/")
    if len(parts) != 4 or parts[:2] != ["greenhouse", "devices"] or parts[3] != "reading":
        return None
    try:
        return UUID(parts[2])
    except ValueError:
        return None


class MqttBridge:
    def __init__(self, broker_url: str, on_reading: ReadingHandler) -> None:
        self._host, self._port = parse_broker_url(broker_url)
        self._on_reading = on_reading
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self._client.on_connect = self._handle_connect
        self._client.on_message = self._handle_message

    def start(self) -> None:
        """Connect in the background. If the broker is down, paho keeps retrying."""
        self._client.connect_async(self._host, self._port)
        self._client.loop_start()
        logger.info("MQTT bridge connecting to %s:%s", self._host, self._port)

    def stop(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()
        logger.info("MQTT bridge stopped")

    def publish_sampling_config(
        self, device_id: UUID, sampling_interval_seconds: int, tracking_enabled: bool
    ) -> None:
        """Retained, so a device that connects later still gets its settings."""
        body = json.dumps(
            {
                "sampling_interval_seconds": sampling_interval_seconds,
                "tracking_enabled": tracking_enabled,
            }
        )
        self._client.publish(config_topic(device_id), body, qos=1, retain=True)
        logger.info("Published retained config for %s: %s", device_id, body)

    # -- paho callbacks (run on paho's thread) ---------------------------------

    def _handle_connect(self, client, userdata, flags, reason_code, properties) -> None:
        # Subscribe on every (re)connect, so a broker restart does not lose it.
        client.subscribe(READING_TOPICS, qos=1)
        logger.info("MQTT connected (%s), listening on %s", reason_code, READING_TOPICS)

    def _handle_message(self, client, userdata, message) -> None:
        device_id = device_id_from_topic(message.topic)
        if device_id is None:
            logger.warning("Dropped MQTT message on unexpected topic %s", message.topic)
            return

        try:
            payload = json.loads(message.payload)
        except (ValueError, UnicodeDecodeError):
            logger.warning("Dropped MQTT message for %s: body is not JSON", device_id)
            return
        if not isinstance(payload, dict):
            logger.warning("Dropped MQTT message for %s: body is not an object", device_id)
            return

        try:
            self._on_reading(device_id, payload)
        except Exception:
            # One bad message must not stop the listener.
            logger.exception("MQTT reading for %s failed", device_id)