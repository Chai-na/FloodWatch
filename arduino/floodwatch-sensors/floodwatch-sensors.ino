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


#include <WiFi.h>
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
}
