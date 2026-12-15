import random
import json, os, random, signal, time
from datetime import datetime, timezone

SOIL_RAIN_ABSORPTION = 0.03
SOIL_DRAINAGE_RATE = 0.0004
RUNOFF_RATE_PER_RAIN_MM = 0.010
WATER_DRAINAGE_RATE = 0.003
STATION_IDS = [s.strip() for s in os.getenv("SIM_STATIONS", "station2,station3,station4").split(",") if s.strip()]
WATER_PUBLISH_PERIOD_S = float(os.getenv("SIM_WATER_EVERY_S", "10"))
SOIL_PUBLISH_PERIOD_S = float(os.getenv("SIM_SOIL_EVERY_S", "30"))
STORM_GAP_MIN = float(os.getenv("SIM_STORM_GAP_MIN", "15"))
STORM_LENGTH_MIN = float(os.getenv("SIM_STORM_LEN_MIN", "10"))
GLITCH_PROBABILITY = float(os.getenv("SIM_GLITCH_PROB", "0.003"))

UNIT_BY_SENSOR_TYPE = {"water_level": "cm", "rainfall": "mm/h", "soil_m": "%"}

def utc_timestamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Station:
    def __init__(self, station_id, start_time):
        self.station_id = station_id
        self.baseline_water_level_cm = random.uniform(15, 25)
        self.water_level_cm = self.baseline_water_level_cm
        self.soil_moisture_pct = random.uniform(30, 40)
        self.rainfall_mm_per_hour = 0.0
        self.random_generator = random.Random()
        self.storm = None                      # (start_time, duration_s, peak_mm_per_hour)
        self.next_storm_time = start_time + self.random_generator.uniform(60, 240)
        self.next_water_publish_time = start_time + self.random_generator.uniform(0, WATER_PUBLISH_PERIOD_S)
        self.next_soil_publish_time = start_time + self.random_generator.uniform(0, SOIL_PUBLISH_PERIOD_S)

    def step(self, elapsed_seconds):
        soil_change_pct = (
            SOIL_RAIN_ABSORPTION
            * self.rainfall_mm_per_hour
            * (100 - self.soil_moisture_pct)
            / 100
            - SOIL_DRAINAGE_RATE * (self.soil_moisture_pct - 30)
        )
        self.soil_moisture_pct += elapsed_seconds * soil_change_pct
        self.soil_moisture_pct = min(100.0, max(0.0, self.soil_moisture_pct))

        runoff_inflow_cm = (
            RUNOFF_RATE_PER_RAIN_MM
            * self.rainfall_mm_per_hour
            * (0.3 + 0.7 * self.soil_moisture_pct / 100)
        )
        water_level_change_cm = (
            runoff_inflow_cm
            - WATER_DRAINAGE_RATE
            * (self.water_level_cm - self.baseline_water_level_cm)
        )
        self.water_level_cm += elapsed_seconds * water_level_change_cm
        self.water_level_cm = max(0.0, self.water_level_cm)

 # storm       

    def start_storm(self, now):
        duration_s = STORM_LENGTH_MIN * 60 * self.random_generator.uniform(0.7, 1.4)
        draw = self.random_generator.random()
        if draw < 0.30:
            peak_mm_per_hour = self.random_generator.uniform(10, 19)    # light
        elif draw < 0.65:
            peak_mm_per_hour = self.random_generator.uniform(25, 45)    # medium
        else:
            peak_mm_per_hour = self.random_generator.uniform(50, 90)    # heavy
        self.storm = (now, duration_s, peak_mm_per_hour)

    def update_rain(self, now):
        if self.storm is None and now >= self.next_storm_time:
            self.start_storm(now)
        target_rain = 0.0
        if self.storm is not None:
            start_time, duration_s, peak_mm_per_hour = self.storm
            progress = (now - start_time) / duration_s              # 0 -> 1 during the storm
            if progress >= 1:                                        # storm is over
                self.storm = None
                quiet_s = self.random_generator.uniform(0.5, 1.5) * STORM_GAP_MIN * 60
                self.next_storm_time = now + quiet_s
            else:
                target_rain = peak_mm_per_hour * (1 - abs(2 * progress - 1))   # triangle: 0, peak, 0
        self.rainfall_mm_per_hour = target_rain

# error simulations

    def read_sensor(self, sensor_type):
        noise = self.random_generator.gauss
        if sensor_type == "water_level":
            value = round(self.water_level_cm + noise(0, 0.4), 1)
        elif sensor_type == "rainfall":
            if self.rainfall_mm_per_hour > 0:
                value = round(max(0.0, self.rainfall_mm_per_hour + noise(0, 0.3)), 1)
            else:
                value = 0.0
        else:                                                        # soil_m
            value = round(min(100.0, max(0.0, self.soil_moisture_pct + noise(0, 0.3))), 1)
        return self.maybe_corrupt(value)

    def maybe_corrupt(self, value):
        if self.random_generator.random() < GLITCH_PROBABILITY:
            return self.random_generator.choice([-999, 9999, "NaN"])   # simulated sensor fault
        return value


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


# TEST

station = Station("test", 0.0)
station.next_storm_time = 0                     # force a storm right away
for second in range(0, 1200):
    station.update_rain(float(second))
    station.step(1)
    if second % 120 == 0:
        print(f"{second//60:2d} min  rain={station.rainfall_mm_per_hour:5.1f}  "
              f"level={station.water_level_cm:6.1f}  soil={station.soil_moisture_pct:5.1f}")

        print(station.build_message("water_level"))