#!/usr/bin/env bash
# Creates mosquitto/config/passwd from MQTT_USER / MQTT_PASSWORD in .env
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a
: "${MQTT_USER:?missing in .env}"; : "${MQTT_PASSWORD:?missing in .env}"
rm -f mosquitto/config/passwd
touch mosquitto/config/passwd
docker run --rm -v "$PWD/mosquitto/config:/mosquitto/config" eclipse-mosquitto:2 \
  mosquitto_passwd -b /mosquitto/config/passwd "$MQTT_USER" "$MQTT_PASSWORD"
chmod 644 mosquitto/config/passwd
echo "OK: user '$MQTT_USER' created in mosquitto/config/passwd"
