# MQTT contract

## Topics

| Topic                                                                                              | Publisher         | Payload                                                                                                      |
| -------------------------------------------------------------------------------------------------- | ----------------- | ------------------------------------------------------------------------------------------------------------ |
| `floodwatch/<station>/water_level`                                                                 | ESP32 / simulator | measurement                                                                                                  |
| `floodwatch/<station>/rainfall`                                                                    | ESP32 / simulator | measurement                                                                                                  |
| `floodwatch/<station>/soil_m`                                                                      | ESP32 / simulator | measurement                                                                                                  |
| `floodwatch/<station>/status` (simulated) or `status_water` / `status_rain` / `status_soil` (real) | device            | `{"event":"online"}`, last-will `{"event":"offline"}`, ack `{"event":"alert_ack buzzer=1 led=red","ts":...}` |
| `floodwatch/<station>/cmd/alert`                                                                   | **Node-RED**      | command to the physical device (retained)                                                                    |
| `floodwatch/<station>/risk`                                                                        | Node-RED          | retained last risk of the station                                                                            |
| `floodwatch/alerts`                                                                                | Node-RED          | every risk change                                                                                            |

## Measurement payload (JSON, numbers only)

```json
{
  "ts": "2026-12-12T10:03:10Z",
  "station": "station1",
  "type": "water_level",
  "value": 42.5,
  "unit": "cm",
  "source": "real"
}
```

- `ts`: UTC ISO-8601 (ESP32 gets it from NTP). `source`: `real` | `simulated` | `test`.
- Units and valid ranges (outside = rejected by Node-RED): water level cm 0-500, rainfall mm/h 0-300, soil moisture % 0-100.
- Rates: water level + rainfall every 10 s, soil every 30 s.

## Command payload (Node-RED -> device)

```json
{
  "risk": "CRITICAL",
  "buzzer": true,
  "led": "red",
  "ts": "2026-12-12T10:05:00Z"
}
```

LED map: NORMAL green, WATCH yellow, WARNING red (silent), CRITICAL red + buzzer.

## Devices (12 + 1 actuator)

| Type                     | Real                           | Simulated                    |
| ------------------------ | ------------------------------ | ---------------------------- |
| Water level              | station1 (ESP32 + JSN-SR04T)   | station2, station3, station4 |
| Rainfall                 | station1 (ESP32 + rain gauge)  | station2, station3, station4 |
| Soil moisture            | station1 (ESP32 + soil sensor) | station2, station3, station4 |
| Actuator (buzzer + LEDs) | on the station1 water ESP32    | -                            |

## Decision rules (Node-RED, `nodered/src/process.js`)

1. **WATCH**: water level >= `WATCH_CM`.
2. **WARNING (rise)**: rise >= `RISE_CM_PER_MIN` over `RISE_WINDOW_S` (threshold halved under heavy rain, i.e. rain >= `RAIN_HEAVY_MM_H`).
3. **CRITICAL**: water level >= `CRITICAL_CM` -> command to device.
4. **WARNING (soil + rain, new)**: soil >= `SOIL_SAT_PCT` AND rain >= `RAIN_HEAVY_MM_H`, even if the level is still low.

- Highest severity wins; a downgrade is held for `HOLD_S` seconds (no flapping). Values older than 120 s are ignored.

## InfluxDB schema

- `floodwatch` (tags `station`, `source`; fields `water_level`, `rainfall`, `soil_m`)
- `risk` (tags `station`, `source`; fields `label`, `level` 0-3, `variation`, `rule`)
- `device_status` (event log), `rejected` (filtered sensor errors)
