"""schema hardening

Phase 12. No new tables.

1. Three indexes for the live dashboard.
2. A demo sensor that the sampler reads every 5 seconds, so the dashboard
   moves with no hardware. Fixed ids + ON CONFLICT DO NOTHING = safe to run twice.

The zone's low threshold is 0.20 because simulated moisture is always
0.20-0.60. So the demo sensor never creates a "too dry" alert every 5 seconds.

Revision ID: e12f0a5b7c31
Revises: c9094216d95c
Create Date: 2026-12-01 15:00:00

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e12f0a5b7c31"
down_revision: Union[str, Sequence[str], None] = "c9094216d95c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEMO_LOCATION_ID = "12000000-0000-4000-8000-000000000001"
DEMO_ZONE_ID = "12000000-0000-4000-8000-000000000002"
DEMO_SENSOR_ID = "12000000-0000-4000-8000-000000000003"
DEMO_READING_ID = "12000000-0000-4000-8000-000000000004"


def upgrade() -> None:
    """Upgrade schema."""
    # -- indexes ---------------------------------------------------------------
    op.create_index(
        "ix_alerts_status_created_at", "alerts", ["status", "created_at"], unique=False
    )
    op.create_index(
        "ix_alerts_location_created_at", "alerts", ["location_id", "created_at"], unique=False
    )
    op.drop_index("ix_alerts_location_id", table_name="alerts")
    op.create_index("ix_devices_location_id", "devices", ["location_id"], unique=False)

    # -- demo seed -------------------------------------------------------------
    op.execute(
        f"""
        INSERT INTO locations (id, name)
        VALUES ('{DEMO_LOCATION_ID}', 'Demo Greenhouse')
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        f"""
        INSERT INTO zones (id, location_id, name,
                           moisture_threshold_low, moisture_threshold_high)
        VALUES ('{DEMO_ZONE_ID}', '{DEMO_LOCATION_ID}', 'Demo Bench', 0.20, 0.60)
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        f"""
        INSERT INTO devices (id, device_type, role, device_family, display_name,
                             default_config, zone_id, location_id,
                             sampling_interval_seconds, tracking_enabled)
        VALUES ('{DEMO_SENSOR_ID}', 'moisture_sensor', 'sensor', 'simulation',
                'Live demo moisture sensor',
                '{{"unit": "vwc", "protocol": "simulation", "sampling_interval_seconds": 5, "moisture_threshold_percent": 35}}'::jsonb,
                '{DEMO_ZONE_ID}', '{DEMO_LOCATION_ID}', 5, true)
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        f"""
        INSERT INTO sensor_readings (id, device_id, value, unit, source, recorded_at)
        VALUES ('{DEMO_READING_ID}', '{DEMO_SENSOR_ID}', 0.35, 'vwc', 'simulation', now())
        ON CONFLICT (id) DO NOTHING
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Deleting the device also deletes its readings (ON DELETE CASCADE).
    op.execute(f"DELETE FROM devices WHERE id = '{DEMO_SENSOR_ID}'")
    op.execute(f"DELETE FROM zones WHERE id = '{DEMO_ZONE_ID}'")
    op.execute(f"DELETE FROM locations WHERE id = '{DEMO_LOCATION_ID}'")

    op.drop_index("ix_devices_location_id", table_name="devices")
    op.create_index("ix_alerts_location_id", "alerts", ["location_id"], unique=False)
    op.drop_index("ix_alerts_location_created_at", table_name="alerts")
    op.drop_index("ix_alerts_status_created_at", table_name="alerts")