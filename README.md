# Smart Greenhouse

A monitoring and control system for a smart greenhouse, built as a series of
design-pattern phases. The backend is a FastAPI application over PostgreSQL,
the frontend is a React dashboard, and the three tiers run together under
Docker Compose.

Each phase introduces one design pattern and the feature that needs it. The
patterns are applied to real parts of the system — sensors, devices,
locations, automation and actuators — rather than shown as isolated examples.

## Contents

- [Technology](#technology)
- [Architecture](#architecture)
- [Getting started](#getting-started)
- [URLs](#urls)
- [Live updates, device HTTP and MQTT](#live-updates-device-http-and-mqtt)
- [Phases](#phases)
- [Database](#database)
- [API overview](#api-overview)
- [Quality checks](#quality-checks)
- [Project layout](#project-layout)
- [Troubleshooting](#troubleshooting)

## Technology

| Layer | Stack |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic |
| Database | PostgreSQL 16 |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, React Router |
| API reference | Scalar (Swagger and ReDoc are disabled) |
| Tooling | Docker Compose, pytest, ruff, oxlint |

## Architecture

The backend follows a layered structure. Dependencies point inwards only.

| Layer | Responsibility | Depends on |
|---|---|---|
| `domain` | Entities, rules and ports. Plain Python with no framework code | Nothing |
| `application` | Use cases, DTOs and mappers | `domain` |
| `infrastructure` | Database models, repositories, adapters, settings | `domain` |
| `interfaces/api` | HTTP routers that map errors to status codes | `application` |

Business rules live in the domain. Routers stay thin: they call a service and
translate domain errors into HTTP responses. The frontend never decides what is
legal; it displays what the API returns. All backend calls from the frontend
go through `frontend/src/services/api.ts`.

Since Phase 11, services that change something publish an event on one
in-process event bus. Reactions such as alerts are subscribers on that bus, so
the services that do the work never import them. The bus and its subscribers
are wired in one place, `interfaces/api/event_bus.py`.

Since Phase 12, the dashboard WebSocket is one more subscriber on that same
bus. It forwards events to open browsers and never saves or decides anything.
Devices never connect to it: they send readings over HTTP or, optionally, MQTT,
and both paths go through the same translator and `ReadingIngest` as the
simulator.

## Getting started

### Prerequisites

| Tool | Version |
|---|---|
| Docker Desktop | Current |
| Git | Any |
| Python | 3.11+ (only for running the backend outside Docker) |
| Node.js | 20 LTS (only for running the frontend outside Docker) |

### First-time setup

From the repository root:

```powershell
copy .env.example .env
docker compose up -d --build
docker compose exec backend alembic upgrade head
```

`.env` is gitignored and holds the database credentials. The host port for
PostgreSQL comes from `POSTGRES_PORT`. Change it if another PostgreSQL already
uses 5432 on your machine.

Check that all three containers are running and the database is healthy:

```powershell
docker compose ps
docker compose exec backend alembic current
```

`alembic current` should end with `(head)`.

The last migration also seeds a **Demo Greenhouse** with a **Demo Bench** zone
and a **Live demo moisture sensor** (simulation, sampled every 5 seconds,
tracking on). Open the dashboard and its value changes by itself. No hardware
and no broker are needed.

### Sample data

To get a set of devices to work with, provision a simulation kit (two sensors
and two actuators):

```powershell
Invoke-RestMethod -Uri "http://localhost:8000/api/devices/provision?family=simulation" -Method Post
```

Locations and zones can then be created from the Configuration section of the
dashboard, or with `POST /api/locations/config`. Place a moisture sensor in a
zone and take a few readings to see alerts in the Events section. Simulated
moisture is always between 0.20 and 0.60, so a zone only raises alerts if its
low threshold is above some of those values.

### Daily use

```powershell
docker compose up -d      # start
docker compose down       # stop, data is kept
```

The backend runs with `--reload` and the source folders are bind-mounted, so
code changes are picked up without rebuilding. `docker compose down -v` also
deletes the database volume; run `alembic upgrade head` again afterwards.

## URLs

| What | Where |
|---|---|
| Dashboard | http://localhost:5173/dashboard |
| API reference (Scalar) | http://localhost:8000/scalar |
| Health check | http://localhost:8000/health |
| OpenAPI schema | http://localhost:8000/openapi.json |
| Dashboard WebSocket | ws://localhost:8000/api/ws |

## Live updates, device HTTP and MQTT

REST lives under `/api` (plus `/health`). Live updates and devices use three
separate channels:

| Channel | Who uses it | Needed for the demo? |
|---|---|---|
| `WS /api/ws` | The dashboard only | Yes |
| `GET/POST /api/devices/{id}/...` | An HTTP device, e.g. an ESP32 | No |
| MQTT `greenhouse/devices/{id}/...` | An MQTT device, with the broker profile | No |

### Dashboard WebSocket

`ws://localhost:8000/api/ws` (built from `VITE_API_BASE_URL` in
`services/realtime.ts`). Every message is JSON with a `type` and a `payload`:

| `type` | Payload |
|---|---|
| `reading.created` | `device_id`, `value`, `unit`, `source`, `recorded_at`, and `location_id`/`zone_id` when the device is placed |
| `alert.created` | `id`, `severity`, `message`, `event_type`, `status`, `created_at`, `device_id`, and `location_id`/`zone_id` when known |
| `actuator.state_changed` | `device_id`, `previous_state`, `state`, and `location_id`/`zone_id` when placed |

Only tracked devices produce `reading.created`. The header badge shows
**Live**, **Connecting…** or **Live down · retrying**. While the socket is
connected, sensor cards and the Events feed do not poll. When it is down, they
fall back to polling every 5 seconds, and the socket reconnects by itself
(1 s, 2 s, 4 s… up to 10 s).

### Device HTTP (no broker needed)

An HTTP device has `protocol: http`. It reads its settings, then posts on its
own clock. The backend never polls it and never pushes to it.

```powershell
$id = "<sensor id>"
Invoke-RestMethod "http://localhost:8000/api/devices/$id/sampling"
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/devices/$id/readings" -ContentType "application/json" -Body '{"value":0.41,"unit":"vwc"}'
```

The GET returns `{ sampling_interval_seconds, tracking_enabled }`. The POST
stores a reading with `source` `http`, and if tracking is on, the dashboard
gets a `reading.created` frame. An unknown id answers 404 and is logged.
To make a sensor an HTTP device:

```powershell
docker compose exec postgres psql -U greenhouse -d greenhouse -c "UPDATE devices SET default_config = jsonb_set(default_config, '{protocol}', to_jsonb('http'::text)) WHERE id = '$id';"
```

### MQTT (optional)

Mosquitto is a Compose **profile**, so a normal `docker compose up` does not
start it, and the backend only subscribes when `MQTT_BROKER_URL` is set.

| Topic | Direction | Body |
|---|---|---|
| `greenhouse/devices/{device_id}/reading` | device → backend | `{"value": 0.37, "unit": "vwc"}` |
| `greenhouse/devices/{device_id}/config` | backend → device, **retained** | `{"sampling_interval_seconds": 30, "tracking_enabled": true}` |

The config message is published when the sampling of a `protocol: mqtt` device
changes, and only while a broker is configured. A device that connects later
still receives it, because it is retained. An `http` device uses
`GET .../sampling` instead.

Smoke test:

1. Add `MQTT_BROKER_URL=mqtt://mosquitto:1883` to `.env`.
2. Start the broker and the backend with it:
   ```powershell
   docker compose --profile mqtt up -d
   ```
3. Pick an edge moisture sensor (edge devices have `protocol: mqtt`) and
   publish one reading as if the device sent it:
   ```powershell
   $mq = (Invoke-RestMethod "http://localhost:8000/api/devices?family=edge&role=sensor" | Where-Object device_type -eq "moisture_sensor" | Select-Object -First 1).id
   docker compose exec backend python -m src.infrastructure.mqtt.send_test_reading $mq 0.37
   ```
   A `sensor_readings` row with `source` `mqtt` appears, and the card updates.
4. Change its sampling, then read the retained config:
   ```powershell
   Invoke-RestMethod -Method Patch -Uri "http://localhost:8000/api/devices/$mq/sampling" -ContentType "application/json" -Body '{"sampling_interval_seconds":30,"tracking_enabled":true}'
   docker compose exec mosquitto mosquitto_sub -t "greenhouse/devices/$mq/config" -v -C 1 -W 5
   ```

To go back to no broker: remove the line from `.env`, then run
`docker compose --profile mqtt stop mosquitto` and `docker compose up -d`.

## Phases

| Phase | Pattern | Feature |
|---|---|---|
| 1 | — | Three-tier skeleton and health check |
| 2 | Factory Method | Sensor creation |
| 3 | Abstract Factory | Matching device families |
| 4 | Builder | Locations, zones and device placement |
| 5 | Adapter | Sensor readings from different sources |
| 6 | Strategy | Pluggable watering decisions |
| 7 | Facade | Single location overview |
| 8 | State | Actuator lifecycle |
| 9 | Decorator | Actuator policies and execution log |
| 10 | Command | Actuator commands with a history |
| 11 | Observer | Event bus, alerts and the event feed |
| 12 | — (Observer as a WebSocket subscriber) | Live dashboard, device HTTP, optional MQTT, schema hardening |

Each pattern has a short write-up in [`docs/patterns/`](docs/patterns/), and the
answers to each phase's questions are in [`Questions_Phases/`](Questions_Phases/).

### Phase 1 — Skeleton

Sets up all three tiers and proves each one can reach the next. The backend
exposes `GET /health`, which reports whether the API can reach PostgreSQL.
When the database is down it returns `{"status": "degraded", "db": "fail"}`
with HTTP 200 instead of failing, and it recovers by itself. The dashboard
header shows API and database status side by side. Alembic is configured with
an empty baseline migration.

### Phase 2 — Factory Method

**Problem:** moisture and light sensors need different units, sampling
intervals and thresholds. Without a pattern, that choice becomes a chain of
`if` statements in the route.

**Solution:** `SensorCreator` defines one method, `create_sensor`. Each
concrete creator builds one kind of sensor with its own defaults. Callers ask
`get_creator` for a creator by name and never choose a class themselves. An
unknown type returns 400 and nothing is saved.

- **Adds:** the `devices` table, `GET` and `POST /api/sensors`, and the sensor
  list on the dashboard.
- **Key files:** `domain/sensors/creators.py`, `application/sensors/service.py`.
- **Doc:** [`factory-method.md`](docs/patterns/factory-method.md)

### Phase 3 — Abstract Factory

**Problem:** the greenhouse runs either on simulated devices or on real
hardware. Devices must come as a matching set; a simulated pump cannot be
paired with a real sensor.

**Solution:** `DeviceFamilyFactory` creates a complete kit of two sensors and
two actuators. `SimulationDeviceFactory` and `EdgeHardwareFactory` decide what
goes into their kit. The family factories reuse the Phase 2 creators for the
sensors. The domain `Device` entity is kept separate from the `DeviceDto` JSON
shape, with a mapper between them.

- **Adds:** the `device_family` column, `GET /api/devices` with family and role
  filters, `POST /api/devices/provision?family=...`, and the device list with a
  family switcher.
- **Key files:** `domain/devices/family_factory.py`,
  `application/devices/family_service.py`.
- **Doc:** [`abstract-factory.md`](docs/patterns/abstract-factory.md)

### Phase 4 — Builder

**Problem:** a location has a name and any number of zones, each with
thresholds and a schedule. Some rules, such as unique zone names, can only be
checked once every part is present.

**Solution:** `LocationConfigBuilder` collects the parts through chained calls
and validates everything in `build()`. An invalid configuration raises
`ConfigurationError` before anything is written. Device placement is a separate
update through `ZoneAssignmentService`. The client sends only `zone_id`, and
`location_id` is copied from the zone so the two cannot disagree.

- **Adds:** the `locations` and `zones` tables, `zone_id` and `location_id` on
  devices, location and zone endpoints, `PATCH /api/devices/{id}/zone`, and the
  configuration wizard.
- **Key files:** `domain/locations/config_builder.py`,
  `application/locations/config_service.py`.
- **Doc:** [`builder.md`](docs/patterns/builder.md)

### Phase 5 — Adapter

**Problem:** every sensor source reports in its own format. A simulated sensor
has no protocol, a vendor reports moisture as an integer out of 1000 with
millisecond timestamps, and an MQTT device publishes on its own schedule.

**Solution:** `SensorPort` promises one `Reading` for a device. The simulation,
vendor and MQTT adapters each translate their source into that same shape, and
`get_sensor_port` picks the right one. Adapters translate only; they do not
make decisions. `ActuatorPort` and `SimulationActuatorAdapter` are defined here
as the actuator side of the same idea. A background sampler records readings
for each device on its own interval.

- **Adds:** the `sensor_readings` table, sampling columns on devices,
  `POST /api/sensors/{id}/read`, `GET /api/sensors/{id}/readings`,
  `PATCH /api/devices/{id}/sampling`, and Read now, source badges and interval
  controls on the sensor cards.
- **Key files:** `infrastructure/adapters/sensors/`,
  `application/readings/service.py`, `application/readings/sampler.py`.
- **Doc:** [`adapter.md`](docs/patterns/adapter.md)

### Phase 6 — Strategy

**Problem:** when to water is a matter of policy. Watering late saves water,
watering early keeps plants safer, and each site should be able to choose and
change its approach.

**Solution:** each algorithm implements one interface: given a zone's
readings and thresholds, return an action and a reason. The conservative
strategy waters at the low threshold. The aggressive strategy waters from the
middle of the band, and sooner in strong light. A location stores only the
strategy key. The service loads the facts and asks the strategy; it contains
no threshold logic itself.

- **Adds:** the `automation_rules` table, `GET /api/automation/strategies`,
  `GET` and `PUT /api/locations/{id}/automation`,
  `POST /api/locations/{id}/automation/evaluate`, and the strategy panel.
- **Key files:** `domain/automation/strategy.py`,
  `application/automation/service.py`.
- **Doc:** [`strategy.md`](docs/patterns/strategy.md)

### Phase 7 — Facade

**Problem:** the dashboard overview needs a location, its zones, assigned
devices, latest readings, the saved strategy and a recommendation. Collecting
these piece by piece spreads the knowledge across the router and the frontend.

**Solution:** `LocationOverviewFacade.get_overview` is the single entry point.
It gathers everything with a fixed number of queries and reuses the Phase 6
evaluate service for the recommendation. No new table is needed.

- **Adds:** `GET /api/locations/{id}/overview` and the overview panel.
- **Key files:** `application/overview/facade.py`,
  `infrastructure/persistence/overview_repository.py`.
- **Doc:** [`facade.md`](docs/patterns/facade.md)

### Phase 8 — State

**Problem:** what an actuator may do depends on what it is doing now. A running
pump cannot be started again, and a faulted one must be reset first. Boolean
flags and scattered `if` checks let these rules drift apart.

**Solution:** `ActuatorContext` holds the current state and checks every move
against one transition table. The five states are off, idle, running, error
and maintenance. An illegal move raises `IllegalTransitionError`, the API
returns 409, and the stored state is unchanged. Each device response carries
`allowed_commands`, so the UI never has to work out the rules itself. State is
persisted, so it survives a restart.

- **Adds:** the `actuator_states` table, `state` and `allowed_commands` on
  devices, `GET /api/devices/{id}/state`, `POST /api/devices/{id}/transition`,
  and state badges on the device list.
- **Key files:** `domain/actuators/state.py`, `domain/actuators/context.py`,
  `application/devices/state_service.py`.
- **Doc:** [`state.md`](docs/patterns/state.md)

### Phase 9 — Decorator

**Problem:** commands to an actuator need rules around them: every attempt
should be recorded, and a command should be refused once an actuator has been
running too long. Putting these checks in the router or inside the adapter
mixes concerns and is easy to bypass.

**Solution:** each rule is a wrapper that implements `ActuatorPort` and holds
another `ActuatorPort`. The chain is built in one place,
`ActuatorExecutionService.port_for`:

    LoggingActuatorDecorator
      → MaxRunTimeActuatorDecorator
        → SimulationActuatorAdapter

Max run time blocks a command when the actuator's stored state is `running`
and `updated_at` is at least 30 minutes old. In that case the adapter is never
called. Logging is outermost, so it records blocked attempts as well as
successful ones.

| Outcome | success | policy_applied | message |
|---|---|---|---|
| Applied | true | `["logging"]` | null |
| Blocked | false | `["maxRunTime", "logging"]` | Max run time exceeded |

- **Adds:** the `actuator_execution_log` table,
  `GET /api/actuators/executions`, and the execution log in the Controls
  section. Phase 9 also had a demo `POST /api/actuators/{id}/apply`; Phase 10
  removed it, so every command now goes through `POST /api/commands`.
- **Key files:** `infrastructure/adapters/actuators/logging_decorator.py`,
  `infrastructure/adapters/actuators/max_runtime_decorator.py`,
  `application/actuators/execution_service.py`.
- **Doc:** [`decorator.md`](docs/patterns/decorator.md)

### Phase 10 — Command

**Problem:** sending a word like `"start_pump"` straight to an actuator gave
no single place to check whether the command is allowed right now, update the
state, and keep a history of what was asked.

**Solution:** each command is an object with a `device_id`, a payload, the
state it should leave the actuator in, and one `execute(port)` method.
`StartPumpCommand`, `StopPumpCommand` and `SetLightLevelCommand` are looked up
by name in a registry, so there is no `if command_type == ...` anywhere.
`CommandService` runs every command the same way:

1. Not an actuator: 404, nothing saved.
2. Unknown command or bad payload: 400, nothing saved.
3. Not allowed in the current state: saved as `rejected`, 409.
4. Sent through the Phase 9 decorators. If max run time blocks it: saved as
   `failed`, state unchanged.
5. Otherwise the state moves (only if it actually changes) and the command is
   saved as `success`.

`set_light_level` takes `{"level": 0-100}` and defaults to 1. Setting the level
on a light that is already on does not count as a state change.

- **Adds:** the `command_log` table, `POST /api/commands`,
  `GET /api/commands`, and command buttons with a history table in the
  Controls section. Buttons are disabled when the command is not in
  `allowed_commands`.
- **Key files:** `domain/commands/`, `application/commands/service.py`,
  `frontend/src/components/commands/CommandPanel.tsx`.
- **Doc:** [`command.md`](docs/patterns/command.md)

### Phase 11 — Observer

**Problem:** a dry bench, a failed command or a broken actuator should raise an
alert. Writing alerts from the reading, command and state code would tie all
three to the alerts table, and every new reaction would mean editing them again.

**Solution:** those services publish events on an `EventBus` and don't know
who is listening. Two subscribers react:

- `MoistureThresholdSubscriber` checks each `reading.created`. A moisture
  reading from a sensor in a zone, strictly below that zone's low threshold,
  becomes `threshold.crossed`.
- `AlertPersistenceSubscriber` is the only code that writes to `alerts`.

| Event | Severity | Message |
|---|---|---|
| `threshold.crossed` | warning | Moisture below zone low |
| `command.failed` | warning | the failure, e.g. Max run time exceeded |
| `state.changed` (only into `error`) | critical | Actuator entered error |

A manual read, the sampler and MQTT all go through `ReadingIngest`, which saves
the reading and then publishes. If `tracking_enabled` is off, the reading is
saved but nothing is published. Each event copies `location_id` and `zone_id`
from the device; a device with no zone stores null for both. If one subscriber
fails, the bus logs it and still calls the others.

- **Adds:** the `alerts` table, `GET /api/alerts`, the Events section on the
  dashboard (polls every 5 seconds, filters by location, zone and status), and
  a `services/realtime.ts` stub that Phase 12 replaces with a WebSocket.
- **Key files:** `domain/events/bus.py`, `domain/events/events.py`,
  `application/alerts/subscribers.py`, `interfaces/api/event_bus.py`,
  `frontend/src/components/alerts/EventFeed.tsx`.
- **Doc:** [`observer.md`](docs/patterns/observer.md)

### Phase 12 — API, WebSocket and schema hardening

**Problem:** the dashboard only learned about new readings and alerts by
polling every few seconds, devices had no way to send readings in, and an
empty database had nothing on screen that moved.

**Solution:** no new domain logic. The dashboard socket is one more subscriber
on the Phase 11 bus, and the device paths reuse the Phase 5 translator.

```text
sampler ───────────────────────────┐
POST /api/sensors/{id}/read ───────┤
POST /api/devices/{id}/readings ───┼──► ReadingIngest ──► sensor_readings
MQTT .../reading (optional) ───────┘          │ tracking on
                                              ▼
           EventBus ──► DashboardSocketSubscriber ──► WS /api/ws ──► browser
```

- `ConnectionManager` keeps the open browser sockets. The bus calls handlers
  on worker threads (the sampler, sync routes, MQTT), so each message is
  handed to the event loop with `asyncio.run_coroutine_threadsafe`.
- `DashboardSocketSubscriber` turns `ReadingCreated`, `AlertCreated` and
  `ActuatorStateChanged` into `{type, payload}` messages. It is subscribed in
  `event_bus.py`, next to the alert subscribers.
- `DeviceReadingIngest` runs the translator, then `ReadingIngest`, for both
  device HTTP (`source` `http`) and MQTT (`source` `mqtt`). Neither the route
  nor the MQTT subscriber parses a reading or publishes an event.
- `MqttBridge` starts only when `MQTT_BROKER_URL` is set, and also publishes the
  retained config message.
- The `schema_hardening` migration adds indexes and the demo seed. It adds no
  tables.

- **Adds:** `WS /api/ws`, `GET /api/devices/{id}/sampling`,
  `POST /api/devices/{id}/readings`, the `mqtt` Compose profile, the header
  connection badge, live sensor cards, a live Events feed and live zone cards.
- **Key files:** `application/realtime/connection_manager.py`,
  `application/realtime/ws_subscriber.py`, `application/readings/device_ingest.py`,
  `infrastructure/mqtt/subscriber.py`, `interfaces/api/ws.py`,
  `frontend/src/services/realtime.ts`, `frontend/src/components/LiveStatus.tsx`.
- **More:** [Live updates, device HTTP and MQTT](#live-updates-device-http-and-mqtt)

## Database

All schema changes are Alembic migrations in `backend/alembic/versions/`.

| Table | Phase | Purpose |
|---|---|---|
| `devices` | 2, extended in 3–5 | Sensors and actuators, family, placement, sampling |
| `locations` | 4 | Sites |
| `zones` | 4 | Areas within a location, with moisture thresholds |
| `sensor_readings` | 5 | Every recorded reading and its source |
| `automation_rules` | 6 | The chosen strategy per location |
| `actuator_states` | 8 | Current lifecycle state per actuator |
| `actuator_execution_log` | 9 | Every attempt to apply an actuator command |
| `command_log` | 10 | Every command sent: success, failed or rejected |
| `alerts` | 11 | Alerts saved by the alert subscriber |

Phase 12 adds no tables. Its `schema_hardening` revision (`e12f0a5b7c31`) adds
the indexes the live dashboard relies on, and an idempotent demo seed:

| Index | Why |
|---|---|
| `sensor_readings (device_id, recorded_at)` | "Latest reading for this device" (since Phase 5) |
| `alerts (status, created_at)` | The feed: active alerts, newest first |
| `alerts (location_id, created_at)` | The feed filtered by location. Replaces `ix_alerts_location_id` |
| `devices (location_id)` | A `SET NULL` foreign key that PostgreSQL does not index by itself |
| `command_log (created_at)` | Command history, newest first (since Phase 10) |

The seed uses fixed ids and `ON CONFLICT DO NOTHING`, so it is safe to run
again. `alembic upgrade head` on an empty database builds everything through
this revision.

Foreign keys from readings, states, execution rows and commands to `devices`
use `ON DELETE CASCADE`. Zones and automation rules cascade from their
location. A device's `zone_id` and `location_id` use `ON DELETE SET NULL`, so
deleting a zone leaves the device unplaced. The `alerts` foreign keys to devices, locations and
zones are nullable and use `ON DELETE SET NULL`, so an alert stays after the
thing it was about is deleted.

## API overview

The full reference, with request and response schemas, is at
http://localhost:8000/scalar.

| Area | Endpoints |
|---|---|
| Health | `GET /health` |
| Sensors | `GET`, `POST /api/sensors` · `POST /api/sensors/{id}/read` · `GET /api/sensors/{id}/readings` |
| Devices | `GET /api/devices` · `POST /api/devices/provision` · `PATCH /api/devices/{id}/zone` · `PATCH /api/devices/{id}/sampling` |
| Device HTTP | `GET /api/devices/{id}/sampling` · `POST /api/devices/{id}/readings` |
| Actuator state | `GET /api/devices/{id}/state` · `POST /api/devices/{id}/transition` |
| Locations | `GET /api/locations` · `POST /api/locations/config` · `GET /api/locations/{id}/config` · `DELETE /api/locations/{id}` |
| Zones | `POST /api/locations/{id}/zones` · `PATCH`, `DELETE /api/locations/{id}/zones/{zone_id}` · `GET .../zones/{zone_id}/devices` |
| Automation | `GET /api/automation/strategies` · `GET`, `PUT /api/locations/{id}/automation` · `POST /api/locations/{id}/automation/evaluate` |
| Overview | `GET /api/locations/{id}/overview` |
| Actuators | `GET /api/actuators/executions` |
| Commands | `POST /api/commands` · `GET /api/commands` |
| Alerts | `GET /api/alerts?status=&location_id=&zone_id=&since=&limit=` |
| Realtime | `WS /api/ws` (dashboard only, described above, not in Scalar) |

Error conventions: 400 for invalid input, 404 for a missing resource, 409 for
a request that conflicts with the current state (an illegal transition or a
rejected command). A rejected command still returns its `command_log` row with
the 409. `GET /api/alerts` returns 400 for a `status` other than `active`,
`resolved` or `all`.

## Quality checks

Run these before every commit:

```powershell
docker compose exec backend ruff check src/ tests/
docker compose exec backend pytest tests -q
docker compose exec backend alembic check
docker compose exec frontend npx tsc --noEmit
docker compose exec frontend npm run lint
```

Unit tests for the domain (creators, factories, builder, adapters, strategies,
state machine, decorators, commands, event bus) run without a database. The
API tests need the stack running. They create their own devices and delete
them afterwards, together with any alerts they caused. The MQTT tests use a
fake publisher, so no broker is needed to run the suite.

## Project layout

```text
├── docker-compose.yml          PostgreSQL, backend, frontend, and Mosquitto (mqtt profile)
├── .env.example                Copy to .env; never commit .env
├── docs/patterns/              One write-up per pattern
├── Questions_Phases/           Answers to each phase's questions
├── backend/
│   ├── alembic/versions/       Migrations
│   ├── tests/                  Unit and API tests
│   └── src/
│       ├── domain/             Entities, rules and ports
│       │   ├── sensors/        Creators, readings, sensor port
│       │   ├── devices/        Device entity, family factories, sampling
│       │   ├── locations/      Location config builder
│       │   ├── automation/     Strategies
│       │   ├── actuators/      Ports, states, policies
│       │   ├── commands/       Command classes, registry, invoker
│       │   └── events/         Domain events and the event bus
│       ├── application/        Services, DTOs, mappers, facade, alert subscribers
│       │   └── realtime/       Connection manager and the dashboard subscriber
│       ├── infrastructure/
│       │   ├── adapters/       Sensor adapters, actuator adapter and decorators
│       │   ├── mqtt/           Optional MQTT bridge and a smoke-test publisher
│       │   └── persistence/    ORM models and repositories
│       ├── interfaces/api/     HTTP routers, ws.py, and event_bus.py which wires the bus
│       └── main.py             App, CORS, sampler, optional MQTT, Scalar
└── frontend/src/
    ├── services/api.ts         The only place that calls the backend
    ├── services/realtime.ts    The dashboard WebSocket: one socket, reconnects
    ├── components/             Devices, configuration, overview, actuators,
    │                           commands, alerts, LiveStatus (header badge)
    ├── features/               Sensors and automation
    └── pages/                  Home and dashboard
```

## Troubleshooting

**The dashboard shows the database as down.** Run `docker compose ps` and
check that `greenhouse-postgres` is healthy. Check that `DATABASE_URL` uses the
`postgresql+psycopg://` prefix.

**Port 5432 is already in use.** Another PostgreSQL is running locally. Set
`POSTGRES_PORT` in `.env` to a free port, such as 5433, and restart with
`docker compose up -d`.

**A table is missing after a reset.** Run
`docker compose exec backend alembic upgrade head`.

**`alembic check` reports new operations.** A model in `models.py` changed
without a migration. Generate one with
`docker compose exec backend alembic revision --autogenerate -m "<name>"`,
review it, then upgrade.

**The Events section stays empty.** Check that Status is set to Active. Check
that the sensor is placed in a zone and has tracking on, because untracked
readings are not published. Simulated moisture never goes below 0.20, so a
zone with a low threshold of 0.20 never raises an alert from the simulator.

**The header badge says "Live down".** The backend is not reachable on
port 8000. Run `docker compose ps`. The badge turns green by itself within
about 10 seconds of the backend coming back, and the cards poll until then.

**The demo value never changes.** The sensor must be `protocol: simulation`
with tracking on. Check that the backend log shows `Simulation sampler
started`, and that `alembic current` is at head so the demo sensor exists.

**MQTT readings do not arrive.** Check that `.env` has `MQTT_BROKER_URL`, that
`docker compose --profile mqtt up -d` was used, and that the backend log shows
`MQTT connected`. The device id in the topic must exist, or the message is
logged and dropped.

**`ModuleNotFoundError: No module named 'src'` outside Docker.** Run Uvicorn
from `backend/`, or install the backend with `pip install -e ".[dev]"`.