# FloodWatch: early flood detection and alerting (IoT Data Streams, Path A)

**Group:** Mame Diarra WADE, Chaïna ABDALLAH  
**Course:** IoT Data Streams, Master 1, Université Marie et Louis Pasteur, 2026–2027

## 1. Problem
Residents and local authorities near small rivers need to be warned *before* a flood becomes dangerous. FloodWatch collects water level, rainfall and soil moisture from several stations, evaluates risk rules (not only a single threshold) and sends a command back to a physical alarm device.

## 2. Architecture
```mermaid
flowchart LR
  ESP[ESP32 station1<br/>DHT11 + LED + buzzer + button] -- MQTT 1883 auth --> MQ[Mosquitto]
  SIM[Python simulator<br/>9 simulated sensors, stations 2-4] -- MQTT 1884 internal --> MQ
  MQ --> NR[Node-RED<br/>validation + risk rules]
  NR -- HTTP write API --> DB[(InfluxDB)]
  NR -- command cmd/alert --> MQ
  MQ -- command --> ESP
  DB --> GF[Grafana dashboards + alert]
  WEB[Web app :8080] --> MQ
  WEB --> DB
```
All six services (Mosquitto, Node-RED, InfluxDB, Grafana, simulator, web app) run in one Docker Compose file on a Raspberry Pi 4 (8 GB, Raspberry Pi OS Lite 64-bit, headless over SSH). The ESP32 connects over Wi-Fi.

## 3. Devices
| Device | Real / simulated | Measures | Rate |
|---|---|---|---|
| ESP32 + DHT11 (station1) | real | temperature, humidity | 1 msg / 10 s each |
| Python simulator, stations 2–4 | simulated | water level (cm) | 1 msg / 10 s |
| Python simulator, stations 2–4 | simulated | rainfall (mm/h) | 1 msg / 10 s |
| Python simulator, stations 2–4 | simulated | soil moisture (%) | 1 msg / 30 s |
| LED + buzzer + button on the ESP32 | real actuator | alarm, mute | on command |

That makes 9 simulated sensors (3 stations × 3 types) + 2 real sensor channels (DHT11) + 1 real actuator (LED, buzzer and button), i.e. 12 devices and 5 measurement types. The simulator uses a physical model (storms → soil absorption → run-off → river level) with noise and injected faults (invalid values, stored in the `rejected` measurement). The real water, rain and soil sensors were not available, so the flood measurements are simulated. For the demo, `scripts/inject_test.sh` publishes test readings for `station1` through the same MQTT path, so the real buzzer is driven by the real decision chain. The ESP32 provides the real temperature/humidity and the real alarm.

## 3b. Hardware
![Breadboard overview: ESP32, DHT11, button, RGB LED, transistor and buzzer](docs/images/wiring-overview.jpg)

![Close-up: LED lit on a CRITICAL command, resistors, 2N2222 transistor, diode and buzzer](docs/images/wiring-led-buzzer-closeup.jpg)

The DHT11 data pin is on GPIO4, the LED on GPIO2, the push button on GPIO18 (`INPUT_PULLUP`). The buzzer is driven by a 2N2222 transistor on GPIO5, with a flyback diode across it, because a GPIO pin cannot supply the buzzer current directly.

## 4. Communication
- **MQTT** (Mosquitto): all devices ↔ system. QoS 1 for the simulator, for Node-RED (subscription `floodwatch/+/+`, alerts, risk and command) and for the ESP32 command subscription and Last Will, so that an alert is not lost. The ESP32 publishes its periodic measurements at QoS 0 (a PubSubClient limitation): a lost reading is replaced by the next one 10 s later. Retained messages for device status, risk and commands, Last Will `{"event":"offline"}` for devices. Port 1883 requires user/password; port 1884 is only reachable inside Docker.
- **HTTP**: Node-RED writes to InfluxDB through its HTTP API; the web app (port 8080) is served over HTTP. The web app (Node.js, Express) shows one card per station coloured by risk and a 60-minute chart. It pushes live updates to the browser through a **WebSocket** and exposes a REST API (`/api/stations`, `/api/alerts`, `/api/stations/:id/history`), the history being read from InfluxDB.

### Topics
| Topic | Publisher | Payload |
|---|---|---|
| `floodwatch/<station>/water_level`, `rainfall`, `soil_m` | simulator | JSON measurement |
| `floodwatch/station1/temperature`, `humidity` | ESP32 | JSON measurement |
| `floodwatch/<station>/status`, `status_dht` | devices | `{"event":"online"}`, Last Will `offline`, command acknowledgements |
| `floodwatch/<station>/cmd/alert` | Node-RED | `{"risk","buzzer","led","ts"}`, retained |
| `floodwatch/<station>/risk` | Node-RED | retained last risk |
| `floodwatch/alerts` | Node-RED | every risk change |

Measurement payload: `{"ts":"2026-12-12T10:03:10Z","station":"station1","type":"water_level","value":42.5,"unit":"cm","source":"real|simulated"}`. Full contract: `MQTT-CONTRACT.md`.

## 5. Decisions (Node-RED)
Thresholds are configurable in `.env` (`WATCH_CM=50`, `CRITICAL_CM=100`, `RISE_CM_PER_MIN=5` over `RISE_WINDOW_S=120`, `RAIN_HEAVY_MM_H=20`, `SOIL_SAT_PCT=85`, `HOLD_S=30`).
1. **WATCH**: water level ≥ `WATCH_CM`.
2. **WARNING (rapid rise)**: rise over a 2-minute sliding window ≥ `RISE_CM_PER_MIN`, threshold halved under heavy rain. *(uses a time window)*
3. **CRITICAL**: level ≥ `CRITICAL_CM` → **command sent to the physical ESP32** (blinking LED + buzzer).
4. **WARNING (soil + rain)**: soil saturated AND heavy rain, even if the level is still low. *(combination of sensors)*

The highest severity wins; a downgrade is delayed by `HOLD_S` seconds to avoid flapping. Values older than 120 s are ignored. Out-of-range readings are rejected and counted.  
**Notification:** a Grafana alert rule (`FloodWatch CRITICAL`) evaluates the last `risk/level` of each station every minute and sends a message to a Discord channel through a contact point (webhook). The webhook URL is a secret and is not in the repository.  
The push button on the ESP32 mutes the buzzer and the acknowledgement is published on `status_dht`.

## 6. Storage and dashboards
![Grafana dashboard: water level, rainfall, soil moisture and risk level per station](docs/images/grafana-dashboard.png)

![Discord notification: the Grafana alert FloodWatch CRITICAL fires for station1 (B=3)](docs/images/discord-alert.png)

InfluxDB measurements: `floodwatch` (tags `station`, `source`; fields `water_level`, `rainfall`, `soil_m`, `temperature`, `humidity`), `risk` (fields `label`, `level` 0–3, `variation`, `rule`), `device_status`, `rejected`. Tags hold what we filter by; fields hold the numeric values. Retention is unlimited so that the dataset can be exported. The Grafana dashboard answers: what is the water level of each station (with the WATCH threshold line), is it raining, how saturated is the soil, and what is the risk of each station over time. The real DHT11 temperature and humidity are stored in the same `floodwatch` measurement.. As a result of the supervisor's remark, the dashboard is meant to tell the operator what to do: the risk-per-station panel is the decision panel, and the alert rule pushes the decision without anyone watching the screen.

## 7. How to run
```bash
git clone <repo-url> && cd <repo>
cp .env.example .env            # then edit the passwords and the token
bash scripts/create_mqtt_user.sh   # creates the Mosquitto user
docker compose up -d --build
```
- Set `SIM_STATIONS=station2,station3,station4` in `.env` (station1 is the real ESP32 station).
- Demo scenarios on station1: `bash scripts/inject_test.sh watch|rapid|critical|soil_rain|glitch|reset station1`.
- Grafana: `http://<ip>:3000` · Node-RED: `http://<ip>:1880` · Web app: `http://<ip>:8080`
- ESP32: copy `secrets.example.h` to `secrets.h`, fill in Wi-Fi and the broker IP, upload with the Arduino IDE (libraries: PubSubClient, DHT sensor library, Adafruit Unified Sensor).

## 8. Dataset (for the Machine Learning for IoT course)
Exported with `INFLUX_TOKEN=... python3 dataset/export.py` → `dataset/floodwatch.csv`. UTC timestamps, one row per reading, duplicates removed.

| Column | Description |
|---|---|
| `timestamp_utc` | ISO-8601 UTC time of the reading |
| `measurement` | `floodwatch` (sensor value), `risk` (decision / label), `rejected` (faulty reading filtered out) |
| `station` | `station1`…`station4` |
| `source` | `real` (ESP32 DHT11), `simulated` (Python model) or `test` (readings injected by `scripts/inject_test.sh` for the demo) |
| `field` | `water_level` (cm, 0–500), `rainfall` (mm/h, 0–300), `soil_m` (%, 0–100), `temperature` (°C), `humidity` (%), or for risk: `label`, `level`, `variation` (cm/min), `rule` |
| `value` | the value |

Labels: `risk/label` (NORMAL, WATCH, WARNING, CRITICAL) and the `rejected` rows (injected sensor faults). Missing values: faulty readings are removed and not interpolated; silent periods remain gaps.  
Volume: **7,935 rows** over about **2 h 17 min** (from 2026-12-16T07:01:41Z to 2026-12-16T09:18:27Z), collected on the Raspberry Pi 4 with the full stack running. That is about 1 row per second.  
Possible ML questions: forecast the water level 5–10 min ahead; classify the risk level from rain, soil and level; detect faulty sensors.

## 9. Measurements and placement
Measured on the Raspberry Pi 4 with the full stack running (`docker stats --no-stream`):

| Measure | Result |
|---|---|
| CPU per container (`docker stats --no-stream`) | nodered 2.5 %, webapp 1.0 %, influxdb 1.0 %, simulator 0.3 %, grafana 0.2 %, mosquitto 0.1 % |
| RAM, whole stack (`free -h`) | 705 MiB used of 7.6 GiB (per-container memory is not reported: cgroup memory accounting is disabled by default on Raspberry Pi OS) |
| Messages per second | about 1 msg/s on average (estimated from the dataset: 7,935 rows in 2 h 17 min) |
| Delay from an injected CRITICAL reading to the ESP32 acknowledgement | under 1 s (reading, risk decision, command and `alert_ack` all carry the same second in `mosquitto_sub -F '%I'`) |

Why a Raspberry Pi: low power, always on, data kept locally, a realistic edge gateway. Docker Compose makes the same stack run identically on a PC.

## 10. Risks and limitations
- No real water-level, rain or soil sensor: simulated; only temperature/humidity and the actuator are real.
- Broker credentials are shared by all devices; no TLS or per-device ACLs.
- Thresholds are demonstration values, not calibrated on a real river; prototype, not a certified warning system.
- Wi-Fi is not available along a real river: a field deployment would use a long-range protocol such as LoRa/LoRaWAN, with a gateway in front of the broker. This was pointed out during the defence.
- The modelling could be improved: the rules look at the water level at one point, whereas a real river model would use upstream stations and flow direction.
- No local buffering on the ESP32 if Wi-Fi drops.

## 11. Use of AI assistants
Claude (Anthropic) helped with the dataset export script, the debugging of the setup, and the drafting of some of programs.

## 12. Team
- **Mame Diarra WADE:** hardware (ESP32, DHT11, RGB LED, buzzer with 2N2222 transistor and diode, push button), ESP32 firmware, Raspberry Pi 4 setup (OS image, SSH, Docker) and deployment of the stack, Grafana alert rule and Discord contact point, dataset export, measurements, README and presentation.
- **Chaïna ABDALLAH:** Docker Compose stack, Mosquitto, Node-RED flows and rules, InfluxDB, Grafana, simulator, web app, dataset export, measurements, README and presentation.

See the Git history: each member commits under her own account.