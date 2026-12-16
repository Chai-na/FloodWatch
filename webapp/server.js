const express = require("express");
const http = require("http");
const path = require("path");
const WebSocket = require("ws");
const mqtt = require("mqtt");

const PORT = process.env.PORT || 8080;
const MQTT_URL = `mqtt://${process.env.MQTT_HOST || "mosquitto"}:${process.env.MQTT_PORT || 1884}`;
const INFLUX_URL = process.env.INFLUX_URL || "http://influxdb:8086";
const ORG = process.env.INFLUX_ORG || "floodwatch";
const BUCKET = process.env.INFLUX_BUCKET || "floodwatch";
const TOKEN = process.env.INFLUX_TOKEN || "";
const TYPES = ["water_level", "rainfall", "soil_m"];

const app = express();
const server = http.createServer(app);
const wss = new WebSocket.Server({ server, path: "/ws" });
const stations = {}; // id -> latest state
const alerts = []; // last 50 risk changes

function broadcast(obj) {
  const s = JSON.stringify(obj);
  wss.clients.forEach((c) => {
    if (c.readyState === WebSocket.OPEN) c.send(s);
  });
}
const st = (id) =>
  (stations[id] = stations[id] || {
    id,
    source: "real",
    risk: "NORMAL",
    rule: "NONE",
    updated: null,
  });

// ---- MQTT -> memory -> WebSocket ----
const client = mqtt.connect(MQTT_URL);
client.on("connect", () =>
  client.subscribe(["floodwatch/+/+", "floodwatch/alerts"], { qos: 1 }),
);
client.on("error", (e) => console.error("mqtt", e.message));
client.on("message", (topic, buf) => {
  let data;
  try {
    data = JSON.parse(buf.toString());
  } catch {
    return;
  }
  const parts = topic.split("/");
  if (parts.length === 2 && parts[1] === "alerts") {
    alerts.unshift(data);
    alerts.length = Math.min(alerts.length, 50);
    return broadcast({ kind: "alert", data });
  }
  const [, id, type] = parts;
  if (TYPES.includes(type) && typeof data.value === "number") {
    const s = st(id);
    s[type] = data.value;
    s.source = data.source || s.source;
    s.updated = data.ts;
    broadcast({ kind: "station", data: s });
  } else if (type === "risk") {
    const s = st(id);
    Object.assign(s, {
      risk: data.risk,
      rule: data.rule,
      variation: data.variation,
    });
    broadcast({ kind: "station", data: s });
  }
});

// ---- InfluxDB history ----
function parseFluxCsv(text) {
  const rows = [];
  let header = null;
  for (const line of text.split("\n")) {
    const l = line.trim();
    if (!l) {
      header = null;
      continue;
    }
    const cols = l.split(",");
    if (!header) {
      header = cols;
      continue;
    }
    const o = {};
    header.forEach((h, i) => {
      o[h] = cols[i];
    });
    rows.push(o);
  }
  return rows;
}
async function flux(query) {
  const r = await fetch(
    `${INFLUX_URL}/api/v2/query?org=${encodeURIComponent(ORG)}`,
    {
      method: "POST",
      headers: {
        Authorization: `Token ${TOKEN}`,
        "Content-Type": "application/json",
        Accept: "application/csv",
      },
      body: JSON.stringify({
        query,
        type: "flux",
        dialect: { header: true, annotations: [] },
      }),
    },
  );
  if (!r.ok) throw new Error(`influx ${r.status}: ${await r.text()}`);
  return parseFluxCsv(await r.text());
}

// ---- REST ----
app.get("/api/stations", (_req, res) => res.json(Object.values(stations)));
app.get("/api/alerts", (_req, res) => res.json(alerts));
app.get("/api/stations/:id/history", async (req, res) => {
  const id = req.params.id;
  const type = String(req.query.type || "water_level");
  const minutes = Math.min(
    1440,
    Math.max(1, parseInt(req.query.minutes || "60", 10)),
  );
  if (!/^[A-Za-z0-9_-]+$/.test(id) || !TYPES.includes(type))
    return res.status(400).json({ error: "bad parameters" });
  const every = Math.max(10, Math.floor((minutes * 60) / 300));
  const q = `from(bucket: "${BUCKET}") |> range(start: -${minutes}m)
    |> filter(fn: (r) => r._measurement == "floodwatch" and r.station == "${id}" and r._field == "${type}")
    |> aggregateWindow(every: ${every}s, fn: last, createEmpty: false)
    |> keep(columns: ["_time", "_value"])`;
  try {
    const rows = await flux(q);
    res.json(rows.map((r) => ({ t: r._time, v: Number(r._value) })));
  } catch (e) {
    res.status(502).json({ error: e.message });
  }
});

app.use(express.static(path.join(__dirname, "public")));
server.listen(PORT, () => console.log(`webapp on :${PORT}`));
