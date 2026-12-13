import random

SOIL_RAIN_ABSORPTION = 0.03
SOIL_DRAINAGE_RATE = 0.0004
RUNOFF_RATE_PER_RAIN_MM = 0.010
WATER_DRAINAGE_RATE = 0.003

class Station:
    def __init__(self, station_id):
        self.station_id = station_id
        self.baseline_water_level_cm = random.uniform(15, 25)
        self.water_level_cm = self.baseline_water_level_cm
        self.soil_moisture_pct = random.uniform(30, 40)
        self.rainfall_mm_per_hour = 0.0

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


# TEST

station = Station("test")
station.rainfall_mm_per_hour = 0
station.soil_moisture_pct = 90
station.water_level_cm = 80

print(
    f"start: baseline={station.baseline_water_level_cm:.1f} cm, "
    f"level={station.water_level_cm:.1f} cm, "
    f"soil={station.soil_moisture_pct:.1f} %"
)
for elapsed_seconds in range(1, 601):
    station.step(1)
    if elapsed_seconds % 60 == 0:
        elapsed_minutes = elapsed_seconds // 60
        print(
            f"after {elapsed_minutes:2d} min: "
            f"level={station.water_level_cm:6.1f} cm   "
            f"soil={station.soil_moisture_pct:5.1f} %"
        )