#pragma once

#include <Arduino.h>

namespace cfg {
constexpr int PAN_PIN = 18;
constexpr int TILT_PIN = 19;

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

// Calibrate these pulse widths for the exact servo and linkage before use.
constexpr int SERVO_MIN_US = 600;
constexpr int SERVO_MAX_US = 2400;
} // namespace cfg