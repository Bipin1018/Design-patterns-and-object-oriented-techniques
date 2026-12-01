"""Smoke test helper: publish one reading to the broker, like a device would.

    docker compose exec backend python -m src.infrastructure.mqtt.send_test_reading <device_id> 0.37

Uses MQTT_BROKER_URL. No JSON to type on the command line, so no quoting trouble.
"""

import json
import sys

import paho.mqtt.publish as publish

from src.infrastructure.mqtt.subscriber import parse_broker_url, reading_topic
from src.infrastructure.settings import get_settings


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit("Usage: python -m src.infrastructure.mqtt.send_test_reading <device_id> <value>")

    url = get_settings().mqtt_broker_url
    if not url:
        sys.exit("MQTT_BROKER_URL is not set, so there is no broker to publish to.")

    device_id, value = sys.argv[1], float(sys.argv[2])
    host, port = parse_broker_url(url)
    topic = reading_topic(device_id)
    publish.single(
        topic, json.dumps({"value": value, "unit": "vwc"}), qos=1, hostname=host, port=port
    )
    print(f"Published {value} vwc to {topic}")


if __name__ == "__main__":
    main()