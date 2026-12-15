#!/usr/bin/env python3
"""FloodWatch simulator: simulated stations publishing water level, rainfall and soil moisture over MQTT.

Run on the laptop without a broker:   DRY_RUN=1 python simulator/simulator.py
Run inside Docker (compose service):  environment variables come from .env
"""
import json
import os
import random
import signal
import time
from datetime import datetime, timezone

# ---------------------------------------------------------------- configuration
MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1884"))        # 1884 = internal Docker listener (no password)
MQTT_USERNAME = os.getenv("MQTT_USER") or None          # only needed from the laptop on port 1883
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD") or None

STATION_IDS = [s.strip() for s in os.getenv("SIM_STATIONS", "station2,station3,station4").split(",") if s.strip()]
WATER_PUBLISH_PERIOD_S = float(os.getenv("SIM_WATER_EVERY_S", "10"))   # water level + rainfall
SOIL_PUBLISH_PERIOD_S = float(os.getenv("SIM_SOIL_EVERY_S", "30"))
STORM_GAP_MIN = float(os.getenv("SIM_STORM_GAP_MIN", "15"))             # average quiet time between storms
STORM_LENGTH_MIN = float(os.getenv("SIM_STORM_LEN_MIN", "10"))          # average storm duration
GLITCH_PROBABILITY = float(os.getenv("SIM_GLITCH_PROB", "0.003"))       # chance of a faulty reading
RANDOM_SEED = os.getenv("SIM_SEED")
DRY_RUN = os.getenv("DRY_RUN", "0") == "1"                              # print instead of publishing

# ---------------------------------------------------------------- physical model constants
SOIL_RAIN_ABSORPTION = 0.03
SOIL_DRAINAGE_RATE = 0.0004
RUNOFF_RATE_PER_RAIN_MM = 0.010
WATER_DRAINAGE_RATE = 0.003

# Sensor type names are part of the MQTT contract (topics): do not rename these strings.
UNIT_BY_SENSOR_TYPE = {"water_level": "cm", "rainfall": "mm/h", "soil_m": "%"}


def utc_timestamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Station:
    def __init__(self, station_id, start_time):
        self.station_id = station_id
        self.random_generator = random.Random(f"{RANDOM_SEED}-{station_id}") if RANDOM_SEED else random.Random()

        # physical state
        self.baseline_water_level_cm = self.random_generator.uniform(15, 25)
        self.water_level_cm = self.baseline_water_level_cm
        self.soil_moisture_pct = self.random_generator.uniform(30, 40)
        self.rainfall_mm_per_hour = 0.0

        # storm scheduling: storm = (start_time, duration_s, peak_mm_per_hour) or None
        self.storm = None
        self.next_storm_time = start_time + self.random_generator.uniform(60, 240)   # first storm soon

        # publishing timers (random offsets so stations do not all publish at the same instant)
        self.next_water_publish_time = start_time + self.random_generator.uniform(0, WATER_PUBLISH_PERIOD_S)
        self.next_soil_publish_time = start_time + self.random_generator.uniform(0, SOIL_PUBLISH_PERIOD_S)

    # ---- step 2: physical model ------------------------------------------------
    def step(self, elapsed_seconds):
        soil_change_pct = (
            SOIL_RAIN_ABSORPTION * self.rainfall_mm_per_hour * (100 - self.soil_moisture_pct) / 100
            - SOIL_DRAINAGE_RATE * (self.soil_moisture_pct - 30)
        )
        self.soil_moisture_pct += elapsed_seconds * soil_change_pct
        self.soil_moisture_pct = min(100.0, max(0.0, self.soil_moisture_pct))

        runoff_inflow_cm = (
            RUNOFF_RATE_PER_RAIN_MM * self.rainfall_mm_per_hour * (0.3 + 0.7 * self.soil_moisture_pct / 100)
        )
        water_level_change_cm = (
            runoff_inflow_cm - WATER_DRAINAGE_RATE * (self.water_level_cm - self.baseline_water_level_cm)
        )
        self.water_level_cm += elapsed_seconds * water_level_change_cm
        self.water_level_cm = max(0.0, self.water_level_cm)

    # ---- step 3: storms ---------------------------------------------------------
    def start_storm(self, now):
        duration_s = STORM_LENGTH_MIN * 60 * self.random_generator.uniform(0.7, 1.4)
        draw = self.random_generator.random()
        if draw < 0.30:
            peak_mm_per_hour = self.random_generator.uniform(10, 19)     # light
        elif draw < 0.65:
            peak_mm_per_hour = self.random_generator.uniform(25, 45)     # medium
        else:
            peak_mm_per_hour = self.random_generator.uniform(50, 90)     # heavy
        self.storm = (now, duration_s, peak_mm_per_hour)

    def update_rain(self, now):
        if self.storm is None and now >= self.next_storm_time:
            self.start_storm(now)
        target_rain = 0.0
        if self.storm is not None:
            start_time, duration_s, peak_mm_per_hour = self.storm
            progress = (now - start_time) / duration_s                  # 0 -> 1 during the storm
            if progress >= 1:
                self.storm = None
                quiet_s = self.random_generator.uniform(0.5, 1.5) * STORM_GAP_MIN * 60
                self.next_storm_time = now + quiet_s
            else:
                target_rain = peak_mm_per_hour * (1 - abs(2 * progress - 1))   # triangle: 0 -> peak -> 0
        self.rainfall_mm_per_hour = target_rain

    # ---- step 4: sensor readings (noise + glitches) --------------------------------
    def read_sensor(self, sensor_type):
        noise = self.random_generator.gauss
        if sensor_type == "water_level":
            value = round(self.water_level_cm + noise(0, 0.4), 1)
        elif sensor_type == "rainfall":
            if self.rainfall_mm_per_hour > 0:
                value = round(max(0.0, self.rainfall_mm_per_hour + noise(0, 0.3)), 1)
            else:
                value = 0.0
        else:  # soil_m
            value = round(min(100.0, max(0.0, self.soil_moisture_pct + noise(0, 0.3))), 1)
        return self.maybe_corrupt(value)

    def maybe_corrupt(self, value):
        if self.random_generator.random() < GLITCH_PROBABILITY:
            return self.random_generator.choice([-999, 9999, "NaN"])      # simulated sensor fault
        return value

    # ---- step 5: MQTT message ------------------------------------------------------
    def build_message(self, sensor_type):
        topic = f"floodwatch/{self.station_id}/{sensor_type}"
        payload = {
            "ts": utc_timestamp(),
            "station": self.station_id,
            "type": sensor_type,
            "value": self.read_sensor(sensor_type),
            "unit": UNIT_BY_SENSOR_TYPE[sensor_type],
            "source": "simulated",
        }
        return topic, json.dumps(payload)


# ---------------------------------------------------------------- main loop (step 6)
def main():
    keep_running = True

    def stop(*_):
        nonlocal keep_running
        keep_running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    client = None
    if not DRY_RUN:
        import paho.mqtt.client as mqtt
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="floodwatch-simulator")
        if MQTT_USERNAME:
            client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
        while keep_running:
            try:
                client.connect(MQTT_HOST, MQTT_PORT, 30)
                break
            except OSError as error:
                print(f"broker not ready ({error}), retrying...", flush=True)
                time.sleep(3)
        client.loop_start()

    def publish(topic, message, retain=False):
        if DRY_RUN:
            print(topic, message, flush=True)
        else:
            client.publish(topic, message, qos=1, retain=retain)

    start_time = time.time()
    stations = [Station(station_id, start_time) for station_id in STATION_IDS]
    for station in stations:
        publish(f"floodwatch/{station.station_id}/status",
                json.dumps({"event": "online", "ts": utc_timestamp(), "source": "simulated"}), retain=True)
    print(f"simulating {STATION_IDS} -> {'DRY RUN' if DRY_RUN else f'{MQTT_HOST}:{MQTT_PORT}'}", flush=True)

    previous_time = time.time()
    while keep_running:
        now = time.time()
        elapsed_seconds = now - previous_time
        previous_time = now
        for station in stations:
            station.update_rain(now)
            station.step(elapsed_seconds)
            if now >= station.next_water_publish_time:
                station.next_water_publish_time += WATER_PUBLISH_PERIOD_S
                for sensor_type in ("water_level", "rainfall"):
                    publish(*station.build_message(sensor_type))
            if now >= station.next_soil_publish_time:
                station.next_soil_publish_time += SOIL_PUBLISH_PERIOD_S
                publish(*station.build_message("soil_m"))
        time.sleep(max(0.0, 1.0 - (time.time() - now)))

    if client is not None:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()