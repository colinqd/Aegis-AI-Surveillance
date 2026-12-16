#include <Arduino.h>
#include <ArduinoJson.h>
#include <ESP32Servo.h>
#include <cmath>
#include "config.h"
#include "ptz_client.h"
#include "ptz_control.h"

Servo panServo;
Servo tiltServo;
uint32_t lastUpdateMs = 0;
String inputLine;
ptz::Controller controller;
ptz::EdgeClient edgeClient;

void writeServos() {
  panServo.write((int)lroundf(controller.panDeg()));
  tiltServo.write((int)lroundf(controller.tiltDeg()));
}

bool parseMode(const char* text, ptz::Mode& mode) {
  if (strcmp(text, "STOP") == 0) { mode = ptz::Mode::STOP; return true; }
  if (strcmp(text, "TRACK") == 0) { mode = ptz::Mode::TRACK; return true; }
  if (strcmp(text, "MANUAL") == 0) { mode = ptz::Mode::MANUAL; return true; }
  if (strcmp(text, "HOME") == 0) { mode = ptz::Mode::HOME; return true; }
  return false;
}

/**
 * Validates and applies a command document.
 *
 * Both the serial bench interface and the network transport call this, so the safety rules
 * cannot drift between them. The rules themselves live in ptz::Controller, which is also
 * compiled and exercised by the host test suite.
 */
bool applyCommand(JsonVariantConst doc, String& error) {
  ptz::Mode mode;
  if (!parseMode(doc["mode"] | "", mode)) {
    error = "unsupported_mode";
    return false;
  }

  const uint32_t ttlMs = doc["valid_for_ms"] | 0U;
  const float panDeg = doc["pan_target_deg"] | NAN;
  const float tiltDeg = doc["tilt_target_deg"] | NAN;
  const char* reason = nullptr;
  if (!controller.applyCommand(mode, panDeg, tiltDeg, ttlMs, millis(), &reason)) {
    error = reason != nullptr ? reason : "rejected";
    return false;
  }
  return true;
}

void handleSerialLine(const String& line) {
  JsonDocument doc;
  if (deserializeJson(doc, line) != DeserializationError::Ok) {
    Serial.println("{\"ok\":false,\"error\":\"invalid_json\"}");
    return;
  }
  String error;
  if (applyCommand(doc.as<JsonVariantConst>(), error)) {
    Serial.printf("{\"ok\":true,\"mode\":\"%s\"}\n", ptz::modeName(controller.mode()));
  } else {
    Serial.printf("{\"ok\":false,\"error\":\"%s\"}\n", error.c_str());
  }
}

void setup() {
  Serial.begin(115200);
  panServo.setPeriodHertz(50);
  tiltServo.setPeriodHertz(50);
  panServo.attach(cfg::PAN_PIN, cfg::SERVO_MIN_US, cfg::SERVO_MAX_US);
  tiltServo.attach(cfg::TILT_PIN, cfg::SERVO_MIN_US, cfg::SERVO_MAX_US);
  // Safe bench baseline: command calibrated Home at a limited slew rate.
  writeServos();
  lastUpdateMs = millis();
  Serial.println("Aegis PTZ firmware ready; serial bench and HTTPS control channels available.");
  Serial.println("Commands: {\"mode\":\"TRACK\",\"pan_target_deg\":100,\"tilt_target_deg\":95,\"valid_for_ms\":500}");
  edgeClient.begin();
}

void loop() {
  while (Serial.available()) {
    const char c = (char)Serial.read();
    if (c == '\n') {
      handleSerialLine(inputLine);
      inputLine = "";
    } else if (c != '\r' && inputLine.length() < 512) {
      inputLine += c;
    } else if (inputLine.length() >= 512) {
      inputLine = "";
    }
  }

  const uint32_t now = millis();

  edgeClient.poll(
      now, applyCommand, [](JsonObject& stateDoc) {
        stateDoc["mode"] = ptz::modeName(controller.mode());
        stateDoc["pan_deg"] = controller.panDeg();
        stateDoc["tilt_deg"] = controller.tiltDeg();
      });

  if ((uint32_t)(now - lastUpdateMs) >= cfg::CONTROL_PERIOD_MS) {
    const float dt = (now - lastUpdateMs) / 1000.0f;
    lastUpdateMs = now;
    controller.tick(now, dt);
    writeServos();
  }
}
