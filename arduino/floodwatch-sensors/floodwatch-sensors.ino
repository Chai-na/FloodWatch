/*#include <DHT_U.h>

#include <DHT.h>
DHT dht(4, DHT11);
const int LED = 2, BUZ = 5, BTN = 18;
bool mute = false, state = false;
unsigned long tBlink = 0, tDht = 0;

void setup() {
  Serial.begin(115200);
  pinMode(LED, OUTPUT);
  pinMode(BUZ, OUTPUT);
  pinMode(BTN, INPUT_PULLUP);   // appuyé = LOW
  dht.begin();
}

void loop() {
  if (!mute && digitalRead(BTN) == LOW) {
    mute = true;
    Serial.println("Buzzer muted");
  }
  if (millis() - tBlink > 500) {
    tBlink = millis();
    state = !state;
    digitalWrite(LED, state);
    digitalWrite(BUZ, state && !mute);
  }
  if (millis() - tDht > 2000) {
    tDht = millis();
    Serial.print(dht.readTemperature());
    Serial.print(" C  ");
    Serial.print(dht.readHumidity());
    Serial.println(" %");
  }
}*/


/*#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include "secrets.h"

#define DHT_PIN 4
#define DHT_TYPE DHT11      
#define LED_PIN 2           
#define BUZZER_PIN 5        
#define BUTTON_PIN 18       

DHT dht(DHT_PIN, DHT_TYPE);
WiFiClient wifi;
PubSubClient mqtt(wifi);
bool alarmOn = false, mute = false;
unsigned long lastSend = 0, lastBlink = 0, lastTry = 0;

void onCommand(char* topic, byte* payload, unsigned int len) {
  String msg;
  for (unsigned int i = 0; i < len; i++) msg += (char)payload[i];
  alarmOn = (msg == "ON");
  mute = false;
  if (!alarmOn) { digitalWrite(LED_PIN, LOW); digitalWrite(BUZZER_PIN, LOW); }
  mqtt.publish("floodwatch/station1/ack", alarmOn ? "ON" : "OFF");
}

void reconnect() {
  if (WiFi.status() != WL_CONNECTED || millis() - lastTry < 3000) return;
  lastTry = millis();
  
  if (mqtt.connect("esp32-station1", MQTT_USER, MQTT_PASS, "floodwatch/station1/weather/status", 1, true, "offline")) { 
    mqtt.publish("floodwatch/station1/weather/status", "online", true);
    mqtt.subscribe("floodwatch/station1/cmd", 1);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  dht.begin();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  mqtt.setServer(MQTT_HOST, 1883);
  mqtt.setCallback(onCommand);
}

void loop() {
  if (!mqtt.connected()) reconnect();
  mqtt.loop();
  if (alarmOn && millis() - lastBlink > 300) {
    lastBlink = millis();
    digitalWrite(LED_PIN, !digitalRead(LED_PIN));
    digitalWrite(BUZZER_PIN, digitalRead(LED_PIN) && !mute);
  }
  if (alarmOn && !mute && digitalRead(BUTTON_PIN) == LOW) {
    mute = true;
    digitalWrite(BUZZER_PIN, LOW);
    mqtt.publish("floodwatch/station1/ack", "MUTED");
  }
  if (mqtt.connected() && millis() - lastSend > 10000) {
    lastSend = millis();
    float h = dht.readHumidity(), t = dht.readTemperature();
    if (isnan(h) || isnan(t)) { Serial.println("reading error DHT"); return; }
    char json[64];
    snprintf(json, sizeof(json), "{\"temperature\":%.1f,\"humidity\":%.1f}", t, h);
    mqtt.publish("floodwatch/station1/weather", json);
    Serial.println(json);
  }
}*/


/*
 * FloodWatch - station1 (real device)
 *
 * Role of this ESP32:
 *   - SENSOR   : reads a DHT11 (air temperature + humidity) and publishes it over MQTT every 10 s.
 *   - ACTUATOR : receives alert commands from Node-RED and drives a LED and a buzzer.
 *   - BUTTON   : a push button mutes the buzzer during a CRITICAL alert.
 *
 * MQTT contract (see MQTT-CONTRACT.md):
 *   publishes  floodwatch/station1/temperature, floodwatch/station1/humidity  (JSON, source = "real")
 *   publishes  floodwatch/station1/status_dht   (online / offline Last Will / alert acknowledgements)
 *   subscribes floodwatch/station1/cmd/alert    (command sent by Node-RED, retained)
 *
 * Wiring: DHT11 data -> GPIO4, LED (+ resistor) -> GPIO2, buzzer (via 2N2222 transistor) -> GPIO5,
 *         push button between GPIO18 and GND (internal pull-up).
 * Credentials (Wi-Fi, broker address, MQTT user/password) are kept in secrets.h, which is NOT committed.
 */

#include <WiFi.h>
#include <PubSubClient.h>   // MQTT client
#include <DHT.h>
#include "secrets.h"        // WIFI_SSID, WIFI_PASS, MQTT_HOST, MQTT_USER, MQTT_PASS

// ---- Pins and constants ----
#define DHT_PIN 4
#define DHT_TYPE DHT11
#define LED_PIN 2
#define BUZZER_PIN 5
#define BUTTON_PIN 18
#define STATUS_TOPIC "floodwatch/station1/status_dht"   // also used as Last Will topic
const unsigned long SEND_PERIOD_MS = 10000;   // one measurement every 10 s (rate announced in the contract)
const unsigned long BLINK_PERIOD_MS = 300;    // blink speed during a CRITICAL alert

DHT dht(DHT_PIN, DHT_TYPE);
WiFiClient wifi;
PubSubClient mqtt(wifi);

// ---- Actuator state, updated by commands from Node-RED ----
bool ledOn = false;       // steady red LED (WARNING)
bool blinkMode = false;   // blinking LED + buzzer (CRITICAL)
bool mute = false;        // buzzer muted by the push button

unsigned long lastSend = 0, lastTry = 0, tBlink = 0;
bool phase = false;       // current blink phase

// Called for every message received on the command topic.
// Payload example: {"risk":"CRITICAL","buzzer":true,"led":"red","ts":"..."}
// The fields are looked up with indexOf() to avoid an extra JSON library.
void onCommand(char* topic, byte* payload, unsigned int len) {
  String msg;
  for (unsigned int i = 0; i < len; i++) msg += (char)payload[i];

  bool crit = msg.indexOf("\"buzzer\":true") >= 0;
  ledOn = msg.indexOf("\"led\":\"red\"") >= 0;
  blinkMode = crit;
  mute = false;   // a new command re-arms the buzzer

  // Acknowledge the command so the loop "decision -> device" can be seen in the data
  mqtt.publish(STATUS_TOPIC, crit ? "{\"event\":\"alert_ack buzzer=1 led=red\"}"
                                  : ledOn ? "{\"event\":\"alert_ack buzzer=0 led=red\"}"
                                          : "{\"event\":\"alert_ack buzzer=0 led=off\"}");
}

// Non-blocking (re)connection to the broker, retried every 3 s.
void reconnect() {
  if (WiFi.status() != WL_CONNECTED || millis() - lastTry < 3000) return;
  lastTry = millis();
  // Last Will: the broker publishes "offline" (retained) if this device disappears abruptly
  if (mqtt.connect("esp32-station1", MQTT_USER, MQTT_PASS, STATUS_TOPIC, 1, true, "{\"event\":\"offline\"}")) {
    mqtt.publish(STATUS_TOPIC, "{\"event\":\"online\"}", true);   // retained birth message
    mqtt.subscribe("floodwatch/station1/cmd/alert", 1);           // QoS 1: the command must not be lost
  }
}

// Publishes one measurement as JSON, following the common payload format of the project.
void sendMeasure(const char* type, float v, const char* unit) {
  char topic[48], json[160];
  snprintf(topic, sizeof(topic), "floodwatch/station1/%s", type);
  snprintf(json, sizeof(json),
    "{\"station\":\"station1\",\"type\":\"%s\",\"value\":%.1f,\"unit\":\"%s\",\"source\":\"real\"}",
    type, v, unit);
  mqtt.publish(topic, json);   // the timestamp is added by Node-RED when "ts" is missing
  Serial.println(json);
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(BUTTON_PIN, INPUT_PULLUP);   // pressed = LOW
  dht.begin();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  mqtt.setServer(MQTT_HOST, 1883);     // authenticated listener of Mosquitto
  mqtt.setCallback(onCommand);
}

void loop() {
  if (!mqtt.connected()) reconnect();
  mqtt.loop();   // process incoming commands and keep-alive

  // Button: mute the buzzer while a CRITICAL alert is active
  if (blinkMode && !mute && digitalRead(BUTTON_PIN) == LOW) {
    mute = true;
    mqtt.publish(STATUS_TOPIC, "{\"event\":\"alert_muted\"}");
  }

  // Outputs: blinking LED + buzzer (CRITICAL), steady LED (WARNING) or everything off
  if (blinkMode) {
    if (millis() - tBlink > BLINK_PERIOD_MS) { tBlink = millis(); phase = !phase; }
    digitalWrite(LED_PIN, phase);
    digitalWrite(BUZZER_PIN, phase && !mute);
  } else {
    digitalWrite(LED_PIN, ledOn);
    digitalWrite(BUZZER_PIN, LOW);
  }

  // Periodic measurement (millis() instead of delay() so the loop never blocks)
  if (mqtt.connected() && millis() - lastSend > SEND_PERIOD_MS) {
    lastSend = millis();
    float h = dht.readHumidity(), t = dht.readTemperature();
    if (isnan(h) || isnan(t)) { Serial.println("DHT read error"); return; }   // skip faulty readings
    sendMeasure("temperature", t, "C");
    sendMeasure("humidity", h, "%");
  }
}
