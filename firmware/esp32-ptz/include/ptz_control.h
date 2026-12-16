#pragma once

#include <cmath>
#include <cstdint>

namespace ptz {

/** Mechanical travel, timing and safety limits for the two-axis mount. */
struct Limits {
  float panMinDeg;
  float panMaxDeg;
  float tiltMinDeg;
  float tiltMaxDeg;
  float homePanDeg;
  float homeTiltDeg;
  float maxSlewDegPerSec;
  uint32_t commandTtlMaxMs;
  uint32_t deadmanMs;
  uint32_t targetLostGraceMs;
};

// The deadman is the only liveness rule. A controller that stops sending ages out through it,
// and HOME needs no further commands to finish, so a separate link timeout would be a second
// clock that can never fire first.
constexpr Limits kDefaultLimits{8.0f, 172.0f, 35.0f, 145.0f, 90.0f, 90.0f, 20.0f, 1000u, 1500u, 1500u};

enum class Mode { STOP, TRACK, MANUAL, HOME };
enum class State { IDLE, TRACKING, TARGET_LOST, RETURNING, HOME };

inline const char* modeName(Mode mode) {
  switch (mode) {
    case Mode::TRACK: return "TRACK";
    case Mode::MANUAL: return "MANUAL";
    case Mode::HOME: return "HOME";
    default: return "STOP";
  }
}

/**
 * Pan/tilt state machine and safety rules.
 *
 * Deliberately free of Arduino dependencies so the same code that runs on the ESP32 can be
 * compiled and executed by the host test suite. The firmware must never reimplement these
 * rules: a target that is expired, non-finite, out of travel or older than the deadman has to
 * be refused identically in both environments.
 *
 * Time is supplied by the caller in milliseconds, matching `millis()` rollover semantics.
 */
class Controller {
 public:
  explicit Controller(const Limits& limits = kDefaultLimits) : limits_(limits) {
    panDeg_ = limits_.homePanDeg;
    tiltDeg_ = limits_.homeTiltDeg;
    panTargetDeg_ = limits_.homePanDeg;
    tiltTargetDeg_ = limits_.homeTiltDeg;
  }

  const Limits& limits() const { return limits_; }
  Mode mode() const { return mode_; }
  State state() const { return state_; }
  float panDeg() const { return panDeg_; }
  float tiltDeg() const { return tiltDeg_; }
  float panTargetDeg() const { return panTargetDeg_; }
  float tiltTargetDeg() const { return tiltTargetDeg_; }

  /**
   * Applies a command. Returns false and sets `error` when the command is refused; a refused
   * command must never move the mount.
   */
  bool applyCommand(Mode mode, float panDeg, float tiltDeg, uint32_t ttlMs, uint32_t nowMs,
                    const char** error) {
    // A command proves the controller is alive even when the command itself is refused. Resetting
    // the deadman here means a configuration mistake - a target outside travel, say - keeps the
    // current position instead of being mistaken for a stalled controller and parking the mount.
    lastCommandMs_ = nowMs;
    if (mode == Mode::STOP) {
      mode_ = Mode::STOP;
      state_ = State::IDLE;
      panTargetDeg_ = panDeg_;
      tiltTargetDeg_ = tiltDeg_;
      return true;
    }
    if (mode == Mode::HOME) {
      setHome(nowMs);
      return true;
    }
    if (ttlMs == 0 || ttlMs > limits_.commandTtlMaxMs) {
      *error = "invalid_ttl";
      return false;
    }
    if (!inRange(panDeg, limits_.panMinDeg, limits_.panMaxDeg) ||
        !inRange(tiltDeg, limits_.tiltMinDeg, limits_.tiltMaxDeg)) {
      *error = "target_out_of_range";
      return false;
    }

    mode_ = mode;
    state_ = (mode == Mode::TRACK) ? State::TRACKING : State::IDLE;
    panTargetDeg_ = panDeg;
    tiltTargetDeg_ = tiltDeg;
    lastCommandMs_ = nowMs;
    commandExpiresMs_ = nowMs + ttlMs;
    return true;
  }

  void setHome(uint32_t nowMs) {
    panTargetDeg_ = limits_.homePanDeg;
    tiltTargetDeg_ = limits_.homeTiltDeg;
    mode_ = Mode::HOME;
    state_ = State::RETURNING;
    lastCommandMs_ = nowMs;
    commandExpiresMs_ = nowMs + limits_.commandTtlMaxMs;
  }

  /**
   * Advances the deadman, target-loss and slew logic. `dtSeconds` is the elapsed control
   * period; the mount always moves toward the target by at most `maxSlewDegPerSec * dt`.
   */
  void tick(uint32_t nowMs, float dtSeconds) {
    // A blocked HTTP call may resume several control periods later. Integrate at most one
    // bounded control period instead of turning the whole stall into one large servo jump.
    if (!std::isfinite(dtSeconds) || dtSeconds < 0.0f) dtSeconds = 0.0f;
    if (dtSeconds > kMaxIntegratedDtSeconds) dtSeconds = kMaxIntegratedDtSeconds;
    if (mode_ == Mode::TRACK && static_cast<int32_t>(nowMs - commandExpiresMs_) >= 0) {
      stopWithTargetLost(nowMs);
    }
    if (mode_ == Mode::STOP && state_ == State::TARGET_LOST &&
        static_cast<uint32_t>(nowMs - targetLostAtMs_) >= limits_.targetLostGraceMs) {
      setHome(nowMs);
    }
    if ((mode_ == Mode::TRACK || mode_ == Mode::MANUAL) &&
        static_cast<uint32_t>(nowMs - lastCommandMs_) > limits_.deadmanMs) {
      stopWithTargetLost(nowMs);
    }
    const float step = limits_.maxSlewDegPerSec * dtSeconds;
    moveAxis(panDeg_, panTargetDeg_, step);
    moveAxis(tiltDeg_, tiltTargetDeg_, step);

    if (mode_ == Mode::HOME && std::fabs(panDeg_ - limits_.homePanDeg) < 0.5f &&
        std::fabs(tiltDeg_ - limits_.homeTiltDeg) < 0.5f) {
      mode_ = Mode::STOP;
      state_ = State::HOME;
    }
  }

  /** Whether the mount is currently following something, for diagnostics. */
  bool tracking() const { return mode_ == Mode::TRACK; }

 private:
  static bool inRange(float value, float low, float high) {
    return std::isfinite(value) && value >= low && value <= high;
  }

  static void moveAxis(float& current, float target, float maxStep) {
    const float delta = target - current;
    if (std::fabs(delta) <= maxStep) {
      current = target;
      return;
    }
    current += std::copysign(maxStep, delta);
  }

  void stopWithTargetLost(uint32_t nowMs) {
    mode_ = Mode::STOP;
    state_ = State::TARGET_LOST;
    targetLostAtMs_ = nowMs;
    panTargetDeg_ = panDeg_;
    tiltTargetDeg_ = tiltDeg_;
  }

  Limits limits_;
  Mode mode_ = Mode::STOP;
  State state_ = State::IDLE;
  float panDeg_ = 0.0f;
  float tiltDeg_ = 0.0f;
  float panTargetDeg_ = 0.0f;
  float tiltTargetDeg_ = 0.0f;
  uint32_t lastCommandMs_ = 0;
  uint32_t commandExpiresMs_ = 0;
  uint32_t targetLostAtMs_ = 0;
  static constexpr float kMaxIntegratedDtSeconds = 0.05f;
};

}  // namespace ptz
