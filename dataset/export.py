#!/usr/bin/env python3
"""Export the FloodWatch data from InfluxDB to a CSV file for the Machine Learning course.

Usage:   INFLUX_TOKEN=<token from .env> python3 dataset/export.py
Output:  dataset/floodwatch.csv  (one row per reading, UTC timestamps, no duplicates)
"""
import csv, os, pathlib, urllib.request

URL = os.getenv("INFLUX_URL", "http://localhost:8086")
ORG = os.getenv("INFLUX_ORG", "floodwatch")
BUCKET = os.getenv("INFLUX_BUCKET", "floodwatch")
RANGE = os.getenv("EXPORT_RANGE", "-7d")
OUT = pathlib.Path(__file__).resolve().parent / "floodwatch.csv"

# measurements: floodwatch (sensor values), risk (labels), rejected (faulty readings filtered out)
flux = f'''from(bucket:"{BUCKET}") |> range(start:{RANGE})
 |> filter(fn:(r)=> r._measurement=="floodwatch" or r._measurement=="risk" or r._measurement=="rejected")
 |> group()'''
req = urllib.request.Request(
    f"{URL}/api/v2/query?org={ORG}", data=flux.encode(),
    headers={"Authorization": "Token " + os.environ["INFLUX_TOKEN"],
             "Content-Type": "application/vnd.flux", "Accept": "application/csv"})
text = urllib.request.urlopen(req).read().decode()

lines = [l for l in text.splitlines() if l and not l.startswith("#")]
rows = {}   # dict key = duplicates are removed automatically
for d in csv.DictReader(lines):
    if d.get("_time") and d["_time"] != "_time":
        key = (d["_time"], d["_measurement"], d.get("station", ""), d.get("source", ""), d["_field"])
        rows[key] = d["_value"]

with open(OUT, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["timestamp_utc", "measurement", "station", "source", "field", "value"])
    for key in sorted(rows):
        w.writerow(list(key) + [rows[key]])
print(len(rows), "rows written to", OUT)
