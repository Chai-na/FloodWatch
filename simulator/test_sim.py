import json, time
from datetime import datetime, timezone
import paho.mqtt.client as mqtt

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="sim-test")
client.username_pw_set("floodwatch", "floodwatch2026")
client.connect("localhost", 1883, 30)
client.loop_start()

payload = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "station": "station2", "type": "water_level", "value": 21.3,
           "unit": "cm", "source": "simulated"}
client.publish("floodwatch/station2/water_level", json.dumps(payload), qos=1)
time.sleep(1)