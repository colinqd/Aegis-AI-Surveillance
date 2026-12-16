#pragma once

#include <Arduino.h>

// Network transport configuration.
//
// Every value is a build flag so that no credential is ever committed. The transport
// stays disabled unless the Edge URL, the device token and the TLS CA are all supplied;
// see ptz::EdgeClient. A missing CA is not a reason to fall back to an unverified
// connection, so the firmware refuses to enable the network instead.
#ifndef AEGIS_WIFI_SSID
#define AEGIS_WIFI_SSID ""
#endif
#ifndef AEGIS_WIFI_PASSWORD
#define AEGIS_WIFI_PASSWORD ""
#endif
#ifndef AEGIS_EDGE_BASE_URL
#define AEGIS_EDGE_BASE_URL ""
#endif
#ifndef AEGIS_SITE_ID
#define AEGIS_SITE_ID ""
#endif
#ifndef AEGIS_DEVICE_ID
#define AEGIS_DEVICE_ID ""
#endif
#ifndef AEGIS_DEVICE_TOKEN
#define AEGIS_DEVICE_TOKEN ""
#endif
#ifndef AEGIS_TLS_CA_PEM
#define AEGIS_TLS_CA_PEM ""
#endif

// Servo pins are overridable per target: the classic ESP32 breaks GPIO18/19 out, but
// the ESP32-S3 spends GPIO19 on its native USB pair, so that target moves the tilt
// servo to another pin from the build flags.
#ifndef AEGIS_PAN_PIN
#define AEGIS_PAN_PIN 18
#endif
#ifndef AEGIS_TILT_PIN
#define AEGIS_TILT_PIN 19
#endif

namespace cfg {
constexpr int PAN_PIN = AEGIS_PAN_PIN;
constexpr int TILT_PIN = AEGIS_TILT_PIN;

constexpr float PAN_MIN_DEG = 8.0f;
constexpr float PAN_MAX_DEG = 172.0f;
constexpr float TILT_MIN_DEG = 35.0f;
constexpr float TILT_MAX_DEG = 145.0f;
constexpr float HOME_PAN_DEG = 90.0f;
constexpr float HOME_TILT_DEG = 90.0f;

constexpr float MAX_SLEW_DEG_PER_SEC = 20.0f;
constexpr uint32_t COMMAND_TTL_MAX_MS = 1000;
constexpr uint32_t DEADMAN_MS = 1500;
constexpr uint32_t TARGET_LOST_GRACE_MS = 1500;
constexpr uint32_t CONTROL_PERIOD_MS = 20;

// Network transport timing.
constexpr uint32_t POLL_INTERVAL_MS = 250;
constexpr uint16_t HTTP_TIMEOUT_MS = 3000;
constexpr uint32_t WIFI_RETRY_MS = 5000;
constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 15000;

// Calibrate these pulse widths for the exact servo and linkage before use.
constexpr int SERVO_MIN_US = 600;
constexpr int SERVO_MAX_US = 2400;
} // namespace cfg
