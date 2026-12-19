#include <WiFi.h>
#include <HTTPClient.h>
#include "DHT.h"

#include "secrets.h"
#define SERVER_PORT 8050
#define DEVICE_NAME "wemos1"

// DHT sensor config
#define DHTPIN         4                   // GPIO4
#define DHTTYPE        DHT22

// Relay pins
#define FAN_PIN        16                  // relay → fan
#define HUMID_PIN      17                  // relay → humidifier
#define LED_PIN        2                   // relay or indicator LED
// =================================================

DHT dht(DHTPIN, DHTTYPE);

unsigned long lastSend = 0;
const unsigned long SEND_INTERVAL_MS = 5000;   // send every 5 s

// -------------- Wi-Fi helper --------------
void connectWiFi() {
  Serial.print("Connecting to WiFi: ");


  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  int retries = 0;
  while (WiFi.status() != WL_CONNECTED && retries < 40) {
    delay(500);
    Serial.print(".");
    retries++;
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("\n✅ WiFi connected");
    Serial.print("ESP32 IP: ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("\n❌ WiFi connect failed");
  }
}

// -------------- HTTP send helper --------------
void sendToServer(const String &feed, float value) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi not connected, skipping POST");
    return;
  }

  HTTPClient http;

  String url = "http://" + String(SERVER_IP) + ":" + String(SERVER_PORT) +
               "/api/feeds/" + DEVICE_NAME + "/" + feed;

  String body = "value=" + String(value, 2);

  Serial.print("POST ");
  Serial.print(url);
  Serial.print("  body=");
  Serial.println(body);

  http.begin(url);
  http.addHeader("X-Device-Key", DEVICE_KEY);
  http.addHeader("Content-Type", "application/x-www-form-urlencoded");

  int code = http.POST(body);

  if (code > 0) {
    Serial.printf("✅ POST %s -> HTTP %d\n", feed.c_str(), code);
  } else {
    Serial.printf("❌ POST %s failed: %s\n",
                  feed.c_str(),
                  http.errorToString(code).c_str());
  }

  http.end();
}

// -------------- setup() --------------
void setup() {
  Serial.begin(115200);
  delay(500);

  pinMode(FAN_PIN, OUTPUT);
  pinMode(HUMID_PIN, OUTPUT);
  pinMode(LED_PIN, OUTPUT);

  // Assume active-LOW relays: HIGH = OFF, LOW = ON
  digitalWrite(FAN_PIN, HIGH);
  digitalWrite(HUMID_PIN, HIGH);
  digitalWrite(LED_PIN, LOW);

  dht.begin();
  connectWiFi();
}

// -------------- loop() --------------
void loop() {
  // Reconnect Wi-Fi if dropped
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi disconnected, reconnecting...");
    connectWiFi();
  }

  float h = dht.readHumidity();
  float t = dht.readTemperature();   // °C

  if (isnan(h) || isnan(t)) {
    Serial.println("❌ Failed to read from DHT22");
    delay(2000);
    return;
  }

  Serial.printf("🌡 Temp: %.1f °C   💧 Humidity: %.1f %%\n", t, h);

  // ---------------- CONTROL LOGIC ----------------
  bool fanOn = false;
  bool humidOn = false;

  // Simple rule set like before:
  // hot + dry  → humidifier ON
  // hot + humid → fan ON
  // cold + dry  → humidifier ON
  // cold + humid → fan ON
  if (t > 27 && h < 40) {
    humidOn = true;
  } else if (t > 27 && h > 60) {
    fanOn = true;
  } else if (t < 25 && h < 40) {
    humidOn = true;
  } else if (t < 25 && h > 60) {
    fanOn = true;
  }
  // else both remain OFF

  // Apply to relays (active-LOW)
  digitalWrite(FAN_PIN,   fanOn   ? LOW : HIGH);
  digitalWrite(HUMID_PIN, humidOn ? LOW : HIGH);

  // LED alert if too hot
  digitalWrite(LED_PIN, (t > 30.0) ? HIGH : LOW);

  // ---------------- SEND TO SERVER ----------------
  unsigned long now = millis();
  if (now - lastSend >= SEND_INTERVAL_MS) {
    sendToServer("temperature", t);
    sendToServer("humidity", h);
    lastSend = now;
  }

  delay(2000);
}
