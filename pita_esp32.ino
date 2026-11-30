// Pita – ESP32 sensor node. Sends "connected" on WiFi, then readings every 15 s.
// Onboard LED (GPIO 2) blinks only while WiFi is up AND the server accepted the last message.
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>

const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* BASE_URL  = "https://peter-web-app-zzna.vercel.app";
const char* API_KEY   = "YOUR_API_KEY";   // same value as API_KEY in Vercel
const char* DEVICE_ID = "pita-1";
const char* FIRMWARE  = "0.1";

// Change these to match YOUR wiring. Use ADC1 pins (32-39): ADC2 doesn't work while WiFi is on.
const int MOISTURE_PIN = 34;
const int LDR_PIN      = 35;   // LDR in a voltage divider with ~10k resistor
const int LED_PIN      = 2;

const unsigned long SEND_EVERY_MS = 15000;

bool serverOk = false, announced = false;
unsigned long lastSend = 0, lastBlink = 0;
bool ledState = false;

int readAvg(int pin) {
  long sum = 0;
  for (int i = 0; i < 16; i++) { sum += analogRead(pin); delay(5); }
  return sum / 16;
}

bool postJson(const char* path, const char* body) {
  WiFiClientSecure client;
  client.setInsecure();  // fine for an MVP; pin the certificate later
  HTTPClient http;
  http.setTimeout(8000);
  if (!http.begin(client, String(BASE_URL) + path)) return false;
  http.addHeader("Content-Type", "application/json");
  http.addHeader("x-api-key", API_KEY);
  int code = http.POST(body);
  http.end();
  Serial.printf("POST %s -> %d\n", path, code);
  return code >= 200 && code < 300;
}

void announce() {
  char body[200];
  snprintf(body, sizeof(body), "{\"device_id\":\"%s\",\"firmware\":\"%s\",\"ip\":\"%s\",\"rssi\":%d}",
           DEVICE_ID, FIRMWARE, WiFi.localIP().toString().c_str(), WiFi.RSSI());
  announced = postJson("/device/connect", body);
  serverOk = announced;
}

void sendReading() {
  char body[160];
  snprintf(body, sizeof(body), "{\"device_id\":\"%s\",\"moisture_raw\":%d,\"light_raw\":%d,\"rssi\":%d}",
           DEVICE_ID, readAvg(MOISTURE_PIN), readAvg(LDR_PIN), WiFi.RSSI());
  Serial.println(body);
  serverOk = postJson("/device/readings", body);
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  analogSetPinAttenuation(MOISTURE_PIN, ADC_11db);
  analogSetPinAttenuation(LDR_PIN, ADC_11db);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

void loop() {
  unsigned long now = millis();

  if (WiFi.status() != WL_CONNECTED) {      // offline: LED off, re-announce after reconnect
    serverOk = false; announced = false;
    digitalWrite(LED_PIN, LOW);
    delay(250);
    return;
  }

  if (!announced) announce();

  if (now - lastSend >= SEND_EVERY_MS || lastSend == 0) {
    lastSend = now;
    sendReading();
    if (!serverOk) announced = false;       // retry the connect message next loop
  }

  if (serverOk) {                           // blink = connected to the internet and server is reachable
    if (now - lastBlink >= 500) { lastBlink = now; ledState = !ledState; digitalWrite(LED_PIN, ledState); }
  } else {
    digitalWrite(LED_PIN, LOW);
  }
}
