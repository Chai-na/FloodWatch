#!/usr/bin/env bash
# Inject test readings to exercise the decision rules.
# Usage: ./scripts/inject_test.sh <scenario> [station]     (default station: stationtest)
#   scenarios: watch | rapid | critical | soil_rain | glitch | reset
# Use "station1" as 2nd argument to drive the REAL buzzer/LED through the rules.
set -euo pipefail
cd "$(dirname "$0")/.."
SCENARIO=${1:-help}; STATION=${2:-stationtest}
pub() { # type value
  docker compose exec -T mosquitto mosquitto_pub -h localhost -p 1884 -q 1 \
    -t "floodwatch/$STATION/$1" \
    -m "{\"ts\":\"$(date -u +%FT%TZ)\",\"station\":\"$STATION\",\"type\":\"$1\",\"value\":$2,\"unit\":\"\",\"source\":\"test\"}"
  echo "  -> $STATION/$1 = $2"
}
case "$SCENARIO" in
  watch)     echo "Expect WATCH (LEVEL_WATCH)";            pub water_level 55 ;;
  rapid)     echo "Expect WARNING (RAPID_RISE)"; pub water_level 20
             for i in 1 2 3 4 5 6 7 8; do pub water_level $((20 + 2*i)); sleep 5; done ;;
  critical)  echo "Expect CRITICAL + command to device";   pub water_level 120 ;;
  soil_rain) echo "Expect WARNING (SOIL_SATURATED_HEAVY_RAIN) with LOW water level"
             pub water_level 25; pub soil_m 92; pub rainfall 35 ;;
  glitch)    echo "Expect both values REJECTED (see 'rejected' in InfluxDB / Node-RED warnings)"
             pub water_level 9999; pub soil_m -5 ;;
  reset)     echo "Back to NORMAL (risk drops after HOLD_S seconds)"
             pub water_level 20; pub rainfall 0; pub soil_m 40; sleep 35
             pub water_level 20; pub rainfall 0; pub soil_m 40 ;;
  *) sed -n '2,6p' "$0" ;;
esac
