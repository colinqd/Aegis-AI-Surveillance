#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <functional>

#include "config.h"

namespace ptz {

// Applies a delivered command document. Returns true when accepted; on false fills `error`.
using ApplyFn = std::function<bool(JsonVariantConst, String &)>;
// Fills the state document with the executor's current mode and angles.
using StateFn = std::function<void(JsonObject &)>;

/**
 * HTTPS client for the Edge PTZ control channel.
 *
 * The executor polls `GET .../ptz/commands/next` and reports `POST .../ptz/state`. It does
 * not decide *where* to look: the controller does. This class only transports commands and
 * state, and keeps the connection authenticated by the site CA.
 *
 * The transport fails closed. If the Edge URL, device identity or CA certificate is missing,
 * it stays disabled rather than falling back to an unverified connection, and the serial
 * bench interface remains the only way to command the mount.
 */
class EdgeClient {
 public:
  bool begin() {
    if (strlen(AEGIS_EDGE_BASE_URL) == 0 || strlen(AEGIS_DEVICE_ID) == 0 ||
        strlen(AEGIS_DEVICE_TOKEN) == 0) {
      Serial.println("{\"net\":\"disabled\",\"reason\":\"edge_not_configured\"}");
      return false;
    }
    if (strlen(AEGIS_TLS_CA_PEM) == 0) {
      // Never drive a mount over an unverified connection.
      Serial.println("{\"net\":\"disabled\",\"reason\":\"tls_ca_required\"}");
      return false;
    }
    caPem_ = AEGIS_TLS_CA_PEM;
    secure_.setCACert(caPem_.c_str());
    enabled_ = true;
    Serial.println("{\"net\":\"enabled\"}");
    return true;
  }

  bool enabled() const { return enabled_; }

  void poll(uint32_t nowMs, const ApplyFn &apply, const StateFn &stateFor) {
    if (!enabled_) return;
    if (WiFi.status() != WL_CONNECTED) {
      ensureWifi(nowMs);
      return;
    }
    if (!wifiReady_) {
      wifiReady_ = true;
      Serial.printf("{\"net\":\"wifi_connected\",\"ip\":\"%s\"}\n",
                    WiFi.localIP().toString().c_str());
    }
    if ((uint32_t)(nowMs - lastPollMs_) < cfg::POLL_INTERVAL_MS) return;
    lastPollMs_ = nowMs;

    HTTPClient http;
    http.setReuse(true);
    http.setTimeout(cfg::HTTP_TIMEOUT_MS);
    if (!http.begin(secure_, endpoint("/commands/next"))) {
      Serial.println("{\"net\":\"http_begin_failed\"}");
      return;
    }
    http.addHeader("Authorization", String("Bearer ") + AEGIS_DEVICE_TOKEN);
    http.addHeader("X-Device-ID", AEGIS_DEVICE_ID);

    const uint32_t requestStartedAtMs = millis();
    const int status = http.GET();
    if (status != 200) {
      // 204 means "no command": the normal idle path, not an error.
      if (status != 204) Serial.printf("{\"net\":\"poll_failed\",\"http\":%d}\n", status);
      http.end();
      return;
    }
    const String body = http.getString();
    http.end();

    JsonDocument doc;
    if (deserializeJson(doc, body) != DeserializationError::Ok) {
      Serial.println("{\"net\":\"invalid_command_json\"}");
      return;
    }

    const String commandId = doc["command_id"] | "";
    const String mode = doc["mode"] | "";
    if (commandId.isEmpty() || mode.isEmpty()) {
      Serial.println("{\"net\":\"command_missing_fields\"}");
      return;
    }

    // The Edge TTL already gated delivery; the executor re-checks the deadline it was given
    // so a slow poll cannot apply a target that has since become stale.
    const uint32_t validForMs = doc["valid_for_ms"] | 0U;
    if (validForMs == 0 || validForMs > cfg::COMMAND_TTL_MAX_MS) {
      reportState(commandId, "stale", stateFor);
      return;
    }

    // Edge checks expiry before delivery; this second check covers time spent reading the body,
    // deserializing and waiting for the control loop. Server epoch time is converted to a local
    // monotonic deadline, so no wall clock/NTP is required on the ESP32.
    const int64_t serverNowMs = doc["server_now_ms"] | 0LL;
    const int64_t expiresAtMs = doc["expires_at_ms"] | 0LL;
    const uint32_t elapsedMs = static_cast<uint32_t>(millis() - requestStartedAtMs);
    const int64_t remainingMs = expiresAtMs - serverNowMs - static_cast<int64_t>(elapsedMs);
    if (serverNowMs <= 0 || expiresAtMs <= serverNowMs || remainingMs <= 0) {
      reportState(commandId, "stale", stateFor);
      return;
    }
    JsonDocument boundedDoc;
    boundedDoc.set(doc);
    boundedDoc["valid_for_ms"] = static_cast<uint32_t>(
        remainingMs < static_cast<int64_t>(validForMs) ? remainingMs : validForMs);

    String error;
    if (!apply(boundedDoc.as<JsonVariantConst>(), error)) {
      Serial.printf("{\"net\":\"command_rejected\",\"error\":\"%s\"}\n", error.c_str());
      reportState(commandId, "rejected", stateFor);
      return;
    }
    Serial.printf("{\"net\":\"command_applied\",\"command_id\":\"%s\",\"mode\":\"%s\"}\n",
                  commandId.c_str(), mode.c_str());
    reportState(commandId, "applied", stateFor);
  }

 private:
  String endpoint(const char *suffix) const {
    return String(AEGIS_EDGE_BASE_URL) + "/api/v1/sites/" + AEGIS_SITE_ID + "/devices/" +
           AEGIS_DEVICE_ID + "/ptz" + suffix;
  }

  void ensureWifi(uint32_t nowMs) {
    if (wifiStarted_ && (uint32_t)(nowMs - lastWifiAttemptMs_) < cfg::WIFI_RETRY_MS) return;
    if (!wifiStarted_) {
      WiFi.mode(WIFI_STA);
      wifiStarted_ = true;
    }
    lastWifiAttemptMs_ = nowMs;
    Serial.println("{\"net\":\"wifi_connecting\"}");
    WiFi.begin(AEGIS_WIFI_SSID, AEGIS_WIFI_PASSWORD);
  }

  void reportState(const String &commandId, const char *status, const StateFn &stateFor) {
    HTTPClient http;
    http.setReuse(true);
    http.setTimeout(cfg::HTTP_TIMEOUT_MS);
    if (!http.begin(secure_, endpoint("/state"))) return;

    JsonDocument doc;
    JsonObject state = doc.to<JsonObject>();
    state["command_id"] = commandId;
    state["status"] = status;
    stateFor(state);
    String payload;
    serializeJson(doc, payload);

    http.addHeader("Content-Type", "application/json");
    http.addHeader("Authorization", String("Bearer ") + AEGIS_DEVICE_TOKEN);
    http.addHeader("X-Device-ID", AEGIS_DEVICE_ID);
    const int code = http.POST(payload);
    if (code < 200 || code >= 300) {
      Serial.printf("{\"net\":\"state_report_failed\",\"http\":%d}\n", code);
    }
    http.end();
  }

  WiFiClientSecure secure_;
  String caPem_;
  bool enabled_ = false;
  bool wifiStarted_ = false;
  bool wifiReady_ = false;
  uint32_t lastPollMs_ = 0;
  uint32_t lastWifiAttemptMs_ = 0;
};

} // namespace ptz
