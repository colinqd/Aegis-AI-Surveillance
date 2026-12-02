#include <Arduino.h>
#include <ArduinoJson.h>
#include <ESP32Servo.h>
#include <cmath>
#include "config.h"
#include "ptz_client.h"

enum class Mode { STOP, TRACK, MANUAL, HOME };
enum class State { IDLE, TRACKING, TARGET_LOST, RETURNING, HOME };

Servo panServo;
Servo tiltServo;
float panNow = cfg::HOME_PAN_DEG;
float tiltNow = cfg::HOME_TILT_DEG;
float panTarget = cfg::HOME_PAN_DEG;
float tiltTarget = cfg::HOME_TILT_DEG;
Mode mode = Mode::STOP;
State state = State::IDLE;
uint32_t lastCommandMs = 0;
uint32_t commandExpiresMs = 0;
uint32_t targetLostAtMs = 0;
uint32_t lastUpdateMs = 0;
String inputLine;
ptz::EdgeClient edgeClient;

float clampf(float v, float lo, float hi) { return fminf(hi, fmaxf(lo, v)); }
bool finiteRange(float v, float lo, float hi) { return std::isfinite(v) && v >= lo && v <= hi; }

const char* modeName() {
  switch (mode) {
    case Mode::TRACK: return "TRACK";
    case Mode::MANUAL: return "MANUAL";
    case Mode::HOME: return "HOME";
    default: return "STOP";
  }
}

void writeServos() {
  panServo.write((int)lroundf(panNow));
  tiltServo.write((int)lroundf(tiltNow));
}

void setHome() {
  panTarget = cfg::HOME_PAN_DEG;
  tiltTarget = cfg::HOME_TILT_DEG;
  mode = Mode::HOME;
  state = State::RETURNING;
  lastCommandMs = millis();
  commandExpiresMs = millis() + cfg::COMMAND_TTL_MAX_MS;
}

/**
 * Validates and applies a command document.
 *
 * Both the serial bench interface and the network transport call this, so the safety rules
 * cannot drift between them: range checks, TTL bounds and mode semantics live in one place.
 */
bool applyCommand(JsonVariantConst doc, String& error) {
  const char* modeText = doc["mode"] | "";
  const uint32_t ttl = doc["valid_for_ms"] | 0U;

  if (strcmp(modeText, "STOP") == 0) {
    mode = Mode::STOP;
    state = State::IDLE;
    panTarget = panNow;
    tiltTarget = tiltNow;
    return true;
  }
  if (strcmp(modeText, "HOME") == 0) {
    setHome();
    return true;
  }
  if (ttl == 0 || ttl > cfg::COMMAND_TTL_MAX_MS) {
    error = "invalid_ttl";
    return false;
  }

  const float pan = doc["pan_target_deg"] | NAN;
  const float tilt = doc["tilt_target_deg"] | NAN;
  if (!finiteRange(pan, cfg::PAN_MIN_DEG, cfg::PAN_MAX_DEG) ||
      !finiteRange(tilt, cfg::TILT_MIN_DEG, cfg::TILT_MAX_DEG)) {
    error = "target_out_of_range";
    return false;
  }

  if (strcmp(modeText, "TRACK") == 0) {
    mode = Mode::TRACK;
    state = State::TRACKING;
  } else if (strcmp(modeText, "MANUAL") == 0) {
    mode = Mode::MANUAL;
    state = State::IDLE;
  } else {
    error = "unsupported_mode";
    return false;
  }

  panTarget = pan;
  tiltTarget = tilt;
  lastCommandMs = millis();
  commandExpiresMs = lastCommandMs + ttl;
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
    Serial.printf("{\"ok\":true,\"mode\":\"%s\"}\n", modeName());
  } else {
    Serial.printf("{\"ok\":false,\"error\":\"%s\"}\n", error.c_str());
  }
}

void moveAxis(float& current, float target, float maxStep) {
  const float delta = target - current;
  if (fabsf(delta) <= maxStep) current = target;
  else current += copysignf(maxStep, delta);
}

void setup() {
  Serial.begin(115200);
  panServo.setPeriodHertz(50);
  tiltServo.setPeriodHertz(50);
  panServo.attach(cfg::PAN_PIN, cfg::SERVO_MIN_US, cfg::SERVO_MAX_US);
  tiltServo.attach(cfg::TILT_PIN, cfg::SERVO_MIN_US, cfg::SERVO_MAX_US);
  // Safe bench baseline: command calibrated Home at a limited slew rate.
  panNow = cfg::HOME_PAN_DEG;
  tiltNow = cfg::HOME_TILT_DEG;
  writeServos();
  lastUpdateMs = millis();
  Serial.println("Aegis PTZ firmware ready; serial bench and HTTPS control channels available.");
  Serial.println("Commands: {\"mode\":\"TRACK\",\"pan_target_deg\":100,\"tilt_target_deg\":95,\"valid_for_ms\":500}");
  edgeClient.begin();
}

void loop() {
  while (Serial.available()) {
    const char c = (char)Serial.read();
    if (c == '\n') { handleSerialLine(inputLine); inputLine = ""; }
    else if (c != '\r' && inputLine.length() < 512) inputLine += c;
    else if (inputLine.length() >= 512) inputLine = "";
  }

  const uint32_t now = millis();

  edgeClient.poll(
      now, applyCommand,
      [](JsonObject& stateDoc) {
        stateDoc["mode"] = modeName();
        stateDoc["pan_deg"] = panNow;
        stateDoc["tilt_deg"] = tiltNow;
      });

  if (mode == Mode::TRACK && (int32_t)(now - commandExpiresMs) >= 0) {
    mode = Mode::STOP;
    state = State::TARGET_LOST;
    targetLostAtMs = now;
    panTarget = panNow;
    tiltTarget = tiltNow;
  }
  if (mode == Mode::STOP && state == State::TARGET_LOST &&
      (uint32_t)(now - targetLostAtMs) >= cfg::TARGET_LOST_GRACE_MS) {
    setHome();
  }
  if ((mode == Mode::TRACK || mode == Mode::MANUAL) &&
      (uint32_t)(now - lastCommandMs) > cfg::DEADMAN_MS) {
    mode = Mode::STOP;
    state = State::TARGET_LOST;
    targetLostAtMs = now;
    panTarget = panNow;
    tiltTarget = tiltNow;
  }

  if ((uint32_t)(now - lastUpdateMs) >= cfg::CONTROL_PERIOD_MS) {
    const float dt = (now - lastUpdateMs) / 1000.0f;
    lastUpdateMs = now;
    const float step = cfg::MAX_SLEW_DEG_PER_SEC * dt;
    moveAxis(panNow, panTarget, step);
    moveAxis(tiltNow, tiltTarget, step);
    writeServos();
    if (mode == Mode::HOME && fabsf(panNow - cfg::HOME_PAN_DEG) < 0.5f &&
        fabsf(tiltNow - cfg::HOME_TILT_DEG) < 0.5f) {
      mode = Mode::STOP;
      state = State::HOME;
    }
  }
}
