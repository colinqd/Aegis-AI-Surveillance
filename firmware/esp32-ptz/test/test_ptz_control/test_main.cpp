#include <unity.h>

#include <cmath>

#include "ptz_control.h"

namespace {

ptz::Controller makeController() { return ptz::Controller(); }

const char* kNoError = nullptr;

}  // namespace

void setUp(void) {}
void tearDown(void) {}

// --- command acceptance ------------------------------------------------------------

void test_accepts_manual_target_within_limits() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 120.0f, 70.0f, 800, 1000, &error));
  TEST_ASSERT_EQUAL(ptz::Mode::MANUAL, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::IDLE, controller.state());
  TEST_ASSERT_EQUAL_FLOAT(120.0f, controller.panTargetDeg());
  TEST_ASSERT_EQUAL_FLOAT(70.0f, controller.tiltTargetDeg());
}

void test_accepts_tracked_target_within_limits() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::TRACK, 8.0f, 145.0f, 1000, 0, &error));
  TEST_ASSERT_EQUAL(ptz::Mode::TRACK, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::TRACKING, controller.state());
}

void test_rejects_zero_and_excessive_ttl() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_FALSE(controller.applyCommand(ptz::Mode::MANUAL, 90.0f, 90.0f, 0, 0, &error));
  TEST_ASSERT_EQUAL_STRING("invalid_ttl", error);

  error = kNoError;
  TEST_ASSERT_FALSE(controller.applyCommand(ptz::Mode::MANUAL, 90.0f, 90.0f, 1001, 0, &error));
  TEST_ASSERT_EQUAL_STRING("invalid_ttl", error);
  // A refused command must not move the mount.
  TEST_ASSERT_EQUAL_FLOAT(90.0f, controller.panTargetDeg());
}

void test_rejects_out_of_range_and_non_finite_targets() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;

  TEST_ASSERT_FALSE(controller.applyCommand(ptz::Mode::MANUAL, 7.9f, 90.0f, 500, 0, &error));
  TEST_ASSERT_EQUAL_STRING("target_out_of_range", error);

  error = kNoError;
  TEST_ASSERT_FALSE(controller.applyCommand(ptz::Mode::MANUAL, 90.0f, 34.9f, 500, 0, &error));
  TEST_ASSERT_EQUAL_STRING("target_out_of_range", error);

  error = kNoError;
  TEST_ASSERT_FALSE(controller.applyCommand(ptz::Mode::MANUAL, NAN, 90.0f, 500, 0, &error));
  TEST_ASSERT_EQUAL_STRING("target_out_of_range", error);

  error = kNoError;
  TEST_ASSERT_FALSE(controller.applyCommand(ptz::Mode::TRACK, 90.0f, INFINITY, 500, 0, &error));
  TEST_ASSERT_EQUAL_STRING("target_out_of_range", error);
}

void test_stop_holds_position_without_needing_a_target() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::STOP, NAN, NAN, 0, 0, &error));
  TEST_ASSERT_EQUAL(ptz::Mode::STOP, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::IDLE, controller.state());
  TEST_ASSERT_EQUAL_FLOAT(controller.panDeg(), controller.panTargetDeg());
}

// --- deadman, expiry and return-to-home --------------------------------------------

void test_track_expiry_loses_target_then_returns_home() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::TRACK, 150.0f, 60.0f, 500, 1000, &error));

  // Expiry is inclusive: at the deadline the target is already stale.
  controller.tick(1500, 0.02f);
  TEST_ASSERT_EQUAL(ptz::Mode::STOP, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::TARGET_LOST, controller.state());

  // Within the grace period it must not start returning yet.
  controller.tick(2000, 0.02f);
  TEST_ASSERT_EQUAL(ptz::Mode::STOP, controller.mode());

  controller.tick(3000, 0.02f);
  // The mount was already at Home, so returning completes within this control period.
  TEST_ASSERT_EQUAL(ptz::State::HOME, controller.state());
  TEST_ASSERT_EQUAL(ptz::Mode::STOP, controller.mode());
  TEST_ASSERT_EQUAL_FLOAT(90.0f, controller.panTargetDeg());
  TEST_ASSERT_EQUAL_FLOAT(90.0f, controller.tiltTargetDeg());
}

void test_deadman_stops_a_manual_command_that_stops_arriving() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 150.0f, 60.0f, 1000, 1000, &error));

  // Still inside the deadman window.
  controller.tick(2000, 0.02f);
  TEST_ASSERT_EQUAL(ptz::Mode::MANUAL, controller.mode());

  controller.tick(2600, 0.02f);
  TEST_ASSERT_EQUAL(ptz::Mode::STOP, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::TARGET_LOST, controller.state());
}

// --- slew limiting -----------------------------------------------------------------

void test_slew_limit_caps_movement_per_control_period() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 172.0f, 145.0f, 1000, 0, &error));

  const float startPan = controller.panDeg();
  const float startTilt = controller.tiltDeg();
  controller.tick(20, 0.02f);  // 20 deg/s * 0.02 s = 0.4 deg

  TEST_ASSERT_FLOAT_WITHIN(0.001f, startPan + 0.4f, controller.panDeg());
  TEST_ASSERT_FLOAT_WITHIN(0.001f, startTilt + 0.4f, controller.tiltDeg());
}

void test_large_control_gap_does_not_become_one_large_jump() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 172.0f, 145.0f, 1000, 0, &error));

  // Simulate a long stalled control period inside the deadman window. Only the bounded
  // integration step may be applied; link-loss stopping is covered separately below.
  controller.tick(1000, 3.0f);
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 91.0f, controller.panDeg());
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 91.0f, controller.tiltDeg());
}

void test_slew_reaches_target_without_overshoot() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 90.4f, 90.4f, 1000, 0, &error));

  controller.tick(20, 0.02f);
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 90.4f, controller.panDeg());

  // Another period must not push past the target.
  controller.tick(40, 0.02f);
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 90.4f, controller.panDeg());
}

void test_home_completes_and_reports_home_state() {
  ptz::Controller controller = makeController();
  const char* error = kNoError;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 100.0f, 100.0f, 1000, 0, &error));

  // Drive to the target first (10 deg apart at 20 deg/s => 0.5 s).
  for (uint32_t now = 20; now <= 600; now += 20) {
    controller.tick(now, 0.02f);
  }

  controller.setHome(700);
  TEST_ASSERT_EQUAL(ptz::Mode::HOME, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::RETURNING, controller.state());

  for (uint32_t now = 720; now <= 1400; now += 20) {
    controller.tick(now, 0.02f);
  }

  TEST_ASSERT_EQUAL(ptz::Mode::STOP, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::HOME, controller.state());
  TEST_ASSERT_FLOAT_WITHIN(0.5f, 90.0f, controller.panDeg());
  TEST_ASSERT_FLOAT_WITHIN(0.5f, 90.0f, controller.tiltDeg());
}


// --- controller liveness -------------------------------------------------------------

void test_mount_keeps_position_while_the_controller_is_still_talking() {
  ptz::Controller controller;
  const char* error = nullptr;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 120.0f, 70.0f, 900, 1000, &error));
  for (uint32_t now = 1100; now <= 15000; now += 500) {
    TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 120.0f, 70.0f, 900, now, &error));
    controller.tick(now, 0.02f);
  }
  TEST_ASSERT_EQUAL(ptz::Mode::MANUAL, controller.mode());
}

void test_refused_command_still_proves_the_controller_is_alive() {
  // A target outside travel is a configuration mistake, not a stalled controller. Parking the
  // mount because of it would turn a typo into a camera pointed at nothing.
  ptz::Controller controller;
  const char* error = nullptr;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 120.0f, 70.0f, 900, 1000, &error));

  for (uint32_t now = 1500; now <= 15000; now += 500) {
    error = nullptr;
    TEST_ASSERT_FALSE(controller.applyCommand(ptz::Mode::MANUAL, 500.0f, 70.0f, 900, now, &error));
    TEST_ASSERT_EQUAL_STRING("target_out_of_range", error);
    controller.tick(now, 0.02f);
  }
  TEST_ASSERT_EQUAL(ptz::Mode::MANUAL, controller.mode());
}

void test_mount_recovers_home_after_the_controller_goes_quiet() {
  // The deadman is the liveness rule: silence for longer than it, then the grace period, then
  // home - with no further command ever arriving.
  ptz::Controller controller;
  const char* error = nullptr;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::MANUAL, 150.0f, 60.0f, 900, 1000, &error));

  const uint32_t silent = 1000 + controller.limits().deadmanMs + 100;
  controller.tick(silent, 0.02f);
  TEST_ASSERT_EQUAL(ptz::Mode::STOP, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::TARGET_LOST, controller.state());

  const uint32_t grace = controller.limits().targetLostGraceMs;
  controller.tick(silent + grace + 100, 0.02f);
  controller.tick(silent + grace + 400, 0.02f);
  TEST_ASSERT_EQUAL(ptz::State::HOME, controller.state());
  TEST_ASSERT_FLOAT_WITHIN(0.5f, 90.0f, controller.panDeg());
  TEST_ASSERT_FLOAT_WITHIN(0.5f, 90.0f, controller.tiltDeg());
}

void test_home_needs_no_further_commands_to_complete() {
  // Once HOME is issued the mount walks itself back even if the controller never speaks again.
  ptz::Controller controller;
  const char* error = nullptr;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::HOME, NAN, NAN, 0, 1000, &error));
  controller.tick(1020, 0.02f);
  TEST_ASSERT_EQUAL(ptz::State::HOME, controller.state());
  controller.tick(1000 + controller.limits().deadmanMs * 10, 0.02f);
  TEST_ASSERT_EQUAL(ptz::State::HOME, controller.state());
}

void test_idle_mount_is_left_alone() {
  ptz::Controller controller;
  const char* error = nullptr;
  TEST_ASSERT_TRUE(controller.applyCommand(ptz::Mode::STOP, NAN, NAN, 0, 0, &error));
  controller.tick(1000000, 0.02f);
  TEST_ASSERT_EQUAL(ptz::Mode::STOP, controller.mode());
  TEST_ASSERT_EQUAL(ptz::State::IDLE, controller.state());
}

int main(int argc, char** argv) {
  UNITY_BEGIN();
  RUN_TEST(test_accepts_manual_target_within_limits);
  RUN_TEST(test_accepts_tracked_target_within_limits);
  RUN_TEST(test_rejects_zero_and_excessive_ttl);
  RUN_TEST(test_rejects_out_of_range_and_non_finite_targets);
  RUN_TEST(test_stop_holds_position_without_needing_a_target);
  RUN_TEST(test_track_expiry_loses_target_then_returns_home);
  RUN_TEST(test_deadman_stops_a_manual_command_that_stops_arriving);
  RUN_TEST(test_slew_limit_caps_movement_per_control_period);
  RUN_TEST(test_large_control_gap_does_not_become_one_large_jump);
  RUN_TEST(test_slew_reaches_target_without_overshoot);
  RUN_TEST(test_home_completes_and_reports_home_state);
  RUN_TEST(test_mount_keeps_position_while_the_controller_is_still_talking);
  RUN_TEST(test_refused_command_still_proves_the_controller_is_alive);
  RUN_TEST(test_mount_recovers_home_after_the_controller_goes_quiet);
  RUN_TEST(test_home_needs_no_further_commands_to_complete);
  RUN_TEST(test_idle_mount_is_left_alone);
  return UNITY_END();
}
