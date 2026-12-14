"""Tests for data filters in FusionSolar Plus V3."""

from datetime import date

from custom_components.fusionsolarplus.utils.filters import (
    IncreasingValueFilter,
    check_increasing_value,
)


class TestCheckIncreasingValueInitialAndNormalReadings:
    """Test initial readings and normal monotonic increases."""

    def test_initial_reading_none(self):
        """When last_valid_value is None (first startup), accept any value."""
        assert (
            check_increasing_value(
                new_value=0.0, last_valid_value=None, can_reset=False
            )
            == 0.0
        )
        assert (
            check_increasing_value(
                new_value=15.5, last_valid_value=None, can_reset=False
            )
            == 15.5
        )
        assert (
            check_increasing_value(
                new_value=15.5, last_valid_value=None, can_reset=True
            )
            == 15.5
        )

    def test_initial_reading_zero(self):
        """When last_valid_value is 0.0, any new value is accepted."""
        assert (
            check_increasing_value(new_value=0.0, last_valid_value=0.0, can_reset=False)
            == 0.0
        )
        assert (
            check_increasing_value(new_value=1.5, last_valid_value=0.0, can_reset=False)
            == 1.5
        )
        assert (
            check_increasing_value(
                new_value=100.0, last_valid_value=0.0, can_reset=True
            )
            == 100.0
        )

    def test_initial_reading_negative(self):
        """When last_valid_value is negative (e.g. erroneous previous state), accept new value."""
        assert (
            check_increasing_value(
                new_value=10.0, last_valid_value=-5.0, can_reset=False
            )
            == 10.0
        )

    def test_normal_increases(self):
        """Normal increases should always be accepted."""
        assert (
            check_increasing_value(
                new_value=10.1, last_valid_value=10.0, can_reset=False
            )
            == 10.1
        )
        assert (
            check_increasing_value(
                new_value=50.0, last_valid_value=10.0, can_reset=False
            )
            == 50.0
        )
        assert (
            check_increasing_value(
                new_value=1000.0, last_valid_value=999.9, can_reset=True
            )
            == 1000.0
        )

    def test_identical_value(self):
        """Identical value (new_value == last_valid_value) is accepted."""
        assert (
            check_increasing_value(
                new_value=42.0, last_valid_value=42.0, can_reset=False
            )
            == 42.0
        )
        assert (
            check_increasing_value(new_value=0.0, last_valid_value=0.0, can_reset=True)
            == 0.0
        )


class TestSmallDropsWithinTolerance:
    """Test small fluctuations within the 25% tolerance window."""

    def test_drop_under_25_percent_allowed(self):
        """A drop of 20% (100 -> 80) is allowed for cumulative sensors, blocked for resettable."""
        assert (
            check_increasing_value(
                new_value=80.0, last_valid_value=100.0, can_reset=False
            )
            == 80.0
        )
        assert (
            check_increasing_value(
                new_value=80.0, last_valid_value=100.0, can_reset=True
            )
            is None
        )

    def test_drop_exactly_at_25_percent_boundary(self):
        """A drop of exactly 25% (100 -> 75) is not strictly greater than 25%, so it is allowed."""
        assert (
            check_increasing_value(
                new_value=75.0, last_valid_value=100.0, can_reset=False
            )
            == 75.0
        )

    def test_minimal_drop_allowed(self):
        """A tiny decrease (e.g. float jitter 100.001 -> 100.0) is allowed."""
        assert (
            check_increasing_value(
                new_value=100.0, last_valid_value=100.001, can_reset=False
            )
            == 100.0
        )


class TestFakeDropsNonResettableSensors:
    """Test fake drops on cumulative / total sensors that cannot reset (can_reset=False)."""

    def test_fake_drop_to_zero_blocked(self):
        """Lifetime energy dropping to 0.0 must be blocked (returns None)."""
        assert (
            check_increasing_value(
                new_value=0.0, last_valid_value=1500.0, can_reset=False
            )
            is None
        )

    def test_fake_drop_partial_blocked(self):
        """Lifetime energy dropping from 1000.0 to 500.0 (50% drop) must be blocked."""
        assert (
            check_increasing_value(
                new_value=500.0, last_valid_value=1000.0, can_reset=False
            )
            is None
        )

    def test_drop_just_over_25_percent_blocked(self):
        """Drop of 25.1% (100.0 -> 74.9) must be blocked."""
        assert (
            check_increasing_value(
                new_value=74.9, last_valid_value=100.0, can_reset=False
            )
            is None
        )

    def test_large_drop_to_one_blocked(self):
        """Drop from 100.0 to 1.0 when can_reset=False must be blocked."""
        assert (
            check_increasing_value(
                new_value=1.0, last_valid_value=100.0, can_reset=False
            )
            is None
        )


class TestResettableSensorsRealVsFakeDrops:
    """Test daily energy sensors (can_reset=True) distinguishing real resets from fake drops."""

    def test_real_midnight_reset_to_zero(self):
        """Midnight reset from 25.5 kWh to 0.0 kWh is allowed."""
        assert (
            check_increasing_value(new_value=0.0, last_valid_value=25.5, can_reset=True)
            == 0.0
        )

    def test_real_midnight_reset_near_zero(self):
        """Reset from 25.5 kWh to 0.3 kWh (solar inverter booted shortly after midnight) is allowed."""
        assert (
            check_increasing_value(new_value=0.3, last_valid_value=25.5, can_reset=True)
            == 0.3
        )

    def test_real_midnight_reset_exact_threshold(self):
        """Reset to exactly 1.0 kWh (the reset_near_zero_threshold) is allowed."""
        assert (
            check_increasing_value(new_value=1.0, last_valid_value=25.5, can_reset=True)
            == 1.0
        )

    def test_fake_drop_above_threshold_blocked(self):
        """Drop from 25.5 kWh to 1.05 kWh (above 1.0 threshold) is considered a fake drop and blocked."""
        assert (
            check_increasing_value(
                new_value=1.05, last_valid_value=25.5, can_reset=True
            )
            is None
        )

    def test_fake_drop_midday_blocked(self):
        """Midday API glitch dropping daily energy from 18.0 to 5.0 is blocked."""
        assert (
            check_increasing_value(new_value=5.0, last_valid_value=18.0, can_reset=True)
            is None
        )

    def test_fake_drop_half_blocked(self):
        """Drop from 40.0 kWh to 20.0 kWh is blocked."""
        assert (
            check_increasing_value(
                new_value=20.0, last_valid_value=40.0, can_reset=True
            )
            is None
        )


class TestCustomThresholdsAndEdgeCases:
    """Test custom drop fractions and thresholds."""

    def test_custom_drop_fraction(self):
        """With significant_drop_fraction=0.10, a 15% drop is blocked."""
        # 100 -> 85 is 15% drop. Under 0.10 threshold this is significant and blocked.
        assert (
            check_increasing_value(
                new_value=85.0,
                last_valid_value=100.0,
                can_reset=False,
                significant_drop_fraction=0.10,
            )
            is None
        )

        # But allowed if significant_drop_fraction=0.20
        assert (
            check_increasing_value(
                new_value=85.0,
                last_valid_value=100.0,
                can_reset=False,
                significant_drop_fraction=0.20,
            )
            == 85.0
        )

    def test_custom_reset_threshold(self):
        """With reset_near_zero_threshold=2.5, a reset to 2.0 is allowed."""
        assert (
            check_increasing_value(
                new_value=2.0,
                last_valid_value=30.0,
                can_reset=True,
                reset_near_zero_threshold=2.5,
            )
            == 2.0
        )

        # But with reset_near_zero_threshold=0.5, a reset to 2.0 is blocked
        assert (
            check_increasing_value(
                new_value=2.0,
                last_valid_value=30.0,
                can_reset=True,
                reset_near_zero_threshold=0.5,
            )
            is None
        )


class TestFullDaySimulation:
    """Simulate realistic sequences of readings through solar days, glitches, and resets."""

    def test_solar_day_lifecycle_with_glitches(self):
        """Simulate morning -> midday -> glitch -> recovery -> sunset -> midnight reset -> next day."""
        can_reset = True
        last_valid = None

        def update(val):
            nonlocal last_valid
            res = check_increasing_value(
                new_value=val, last_valid_value=last_valid, can_reset=can_reset
            )
            if res is not None:
                last_valid = res
            return res

        # Morning start
        assert update(0.0) == 0.0
        assert update(0.5) == 0.5
        assert update(2.3) == 2.3
        assert update(8.1) == 8.1
        assert update(14.7) == 14.7

        # Glitch 1: API returns 0.0 during bright sunshine.
        # NOTE: The current filter CANNOT block this because can_reset=True and 0.0 <= reset_near_zero_threshold (1.0).
        # The filter cannot distinguish a mid-day API glitch from a legitimate midnight reset without time context.
        # TODO: Time-aware filtering would be needed to block this case.
        # Actual behavior: 0.0 is accepted and last_valid is updated.
        assert update(0.0) == 0.0
        assert last_valid == 0.0  # Limitation: state is incorrectly updated to 0.0

        # Glitch 2: API returns half value (e.g. only 1 inverter responded in 2-inverter plant).
        # From last_valid=0.0 (after the glitch above incorrectly reset it), 7.3 is an increase → accepted.
        # This shows the cascading effect of the limitation above: once state is corrupted to 0.0,
        # a "partial" reading that should be blocked now passes through.
        assert update(7.3) == 7.3
        assert last_valid == 7.3  # Cascading effect of the 0.0 glitch above

        # Recovery: Next reading is normal (increase from 7.3)
        assert update(15.2) == 15.2
        assert last_valid == 15.2

        # Sunset: Value stays constant
        assert update(15.2) == 15.2
        assert update(15.2) == 15.2

        # Midnight reset (Day 2 begins)
        assert update(0.0) == 0.0
        assert last_valid == 0.0

        # Day 2 morning increases
        assert update(0.2) == 0.2
        assert update(1.1) == 1.1
        assert last_valid == 1.1

    def test_lifetime_cumulative_sensor_never_resets(self):
        """Simulate lifetime cumulative production over multiple days with glitches."""
        can_reset = False
        last_valid = 10000.0

        def update(val):
            nonlocal last_valid
            res = check_increasing_value(
                new_value=val, last_valid_value=last_valid, can_reset=can_reset
            )
            if res is not None:
                last_valid = res
            return res

        assert update(10005.0) == 10005.0
        # Glitch: resets to 0.0 (blocked)
        assert update(0.0) is None
        assert last_valid == 10005.0
        # Glitch: resets to daily value 15.0 (blocked)
        assert update(15.0) is None
        assert last_valid == 10005.0
        # Valid reading
        assert update(10012.0) == 10012.0


class TestPartialDropsAndRecovery:
    """Test sequences of partial drops, temporary glitches, and subsequent recovery."""

    def test_user_scenario_within_tolerance(self):
        """Sequence: 4.8 -> 4.9 -> 5.0 -> 3.9 -> 5.1 -> 5.2 -> 5.3.

        A drop from 5.0 to 3.9 is a 22% drop (1.1 / 5.0 = 0.22).
        Under the default 25% tolerance threshold, 22% <= 25%, so 3.9 is ALLOWED.
        This tests and documents that small dips within the 25% margin pass through.
        """
        sequence = [4.8, 4.9, 5.0, 3.9, 5.1, 5.2, 5.3]
        last_valid = None
        results = []

        for val in sequence:
            res = check_increasing_value(val, last_valid, can_reset=False)
            if res is not None:
                last_valid = res
            results.append(res)

        assert results == [4.8, 4.9, 5.0, 3.9, 5.1, 5.2, 5.3]
        assert last_valid == 5.3

    def test_user_scenario_blocked_with_tighter_tolerance(self):
        """Same sequence (4.8 -> 4.9 -> 5.0 -> 3.9 -> 5.1 -> 5.2 -> 5.3) with tighter tolerance (15%).

        With significant_drop_fraction=0.15, the 22% drop to 3.9 is BLOCKED (returns None).
        When the sensor recovers to 5.1, 5.1 > 5.0 so it is ACCEPTED.
        """
        sequence = [4.8, 4.9, 5.0, 3.9, 5.1, 5.2, 5.3]
        last_valid = None
        results = []

        for val in sequence:
            res = check_increasing_value(
                val, last_valid, can_reset=False, significant_drop_fraction=0.15
            )
            if res is not None:
                last_valid = res
            results.append(res)

        assert results == [4.8, 4.9, 5.0, None, 5.1, 5.2, 5.3]
        assert last_valid == 5.3

    def test_significant_drop_blocked_then_full_recovery(self):
        """5.0 -> 2.0 (60% drop, blocked) -> 5.2 (recovered, accepted) -> 5.5 (accepted)."""
        last_valid = 5.0

        # 60% drop is blocked
        res1 = check_increasing_value(2.0, last_valid, can_reset=False)
        assert res1 is None
        # State remains 5.0

        # Normal value resumes
        res2 = check_increasing_value(5.2, last_valid, can_reset=False)
        assert res2 == 5.2
        last_valid = res2

        # Further increase
        res3 = check_increasing_value(5.5, last_valid, can_reset=False)
        assert res3 == 5.5
        last_valid = res3
        assert last_valid == 5.5

    def test_repeated_glitches_do_not_corrupt_state(self):
        """Multiple consecutive bad readings do not update last_valid_value."""
        last_valid = 100.0

        for bad_val in [50.0, 30.0, 0.0, 10.0, 70.0]:
            res = check_increasing_value(bad_val, last_valid, can_reset=False)
            assert res is None, f"Expected {bad_val} to be rejected"

        # State is still 100.0
        assert last_valid == 100.0

        # Next valid reading works
        res = check_increasing_value(101.5, last_valid, can_reset=False)
        assert res == 101.5

    def test_resettable_sensor_partial_drop_above_threshold_blocked(self):
        """For can_reset=True, a drop from 10.0 to 3.0 (70% drop) is blocked because 3.0 > 1.0 threshold."""
        res = check_increasing_value(
            new_value=3.0,
            last_valid_value=10.0,
            can_reset=True,
            reset_near_zero_threshold=1.0,
        )
        assert res is None


class TestIncreasingValueFilterStateful:
    """Test date-aware resets and repeated-value confirmation."""

    def test_new_calendar_day_allows_reset_above_threshold_after_confirmation(self):
        """On a new calendar day, a non-zero baseline confirms after consecutive readings."""
        flt = IncreasingValueFilter(can_reset=True, confirmation_count=3)
        day1 = date(2026, 11, 25)
        day2 = date(2026, 11, 26)

        assert flt.filter(12.8, current_date=day1) == 12.8
        # Next day starts at 5.41 (e.g. missed early morning polls): held until confirmed
        assert flt.filter(5.41, current_date=day2) is None
        assert flt.filter(5.41, current_date=day2) is None
        assert flt.filter(5.45, current_date=day2) == 5.45
        assert flt.last_valid_value == 5.45

    def test_two_step_midnight_reset_same_day_blocked(self):
        """Issue #144: 5-25% intermediate drop before 0.0 reset must be blocked."""
        flt = IncreasingValueFilter(can_reset=True)
        day = date(2026, 12, 14)

        assert flt.filter(24.07, current_date=day) == 24.07
        # 11.8% intermediate drop right before midnight reset
        assert flt.filter(21.24, current_date=day) is None
        assert flt.last_valid_value == 24.07
        # Real reset to 0.0
        assert flt.filter(0.0, current_date=day) == 0.0
        assert flt.last_valid_value == 0.0

    def test_two_step_midnight_reset_across_date_rollover_blocked(self):
        """Issue #144: stale intermediate drop at 00:01 on day2 must not reset baseline."""
        flt = IncreasingValueFilter(can_reset=True)
        day1 = date(2026, 12, 13)
        day2 = date(2026, 12, 14)

        assert flt.filter(24.07, current_date=day1) == 24.07
        # 00:01 on day2: FusionSolar returns intermediate 21.24 before resetting to 0.0
        assert flt.filter(21.24, current_date=day2) is None
        assert flt.last_valid_value == 24.07
        # 00:02 on day2: real midnight reset to 0.0 is accepted immediately
        assert flt.filter(0.0, current_date=day2) == 0.0
        assert flt.last_valid_value == 0.0
        assert flt.last_valid_date == day2

    def test_consecutive_consistent_readings_confirm_new_baseline(self):
        """If a lower value is reported 3 consecutive times (or steadily increasing), confirm it."""
        flt = IncreasingValueFilter(can_reset=True, confirmation_count=3)
        today = date(2026, 11, 26)

        assert flt.filter(12.8, current_date=today) == 12.8
        # Poll 1 & 2 blocked as candidate
        assert flt.filter(5.41, current_date=today) is None
        assert flt.filter(5.41, current_date=today) is None
        assert flt.last_valid_value == 12.8
        # Poll 3 confirms the new value
        assert flt.filter(5.45, current_date=today) == 5.45
        assert flt.last_valid_value == 5.45

    def test_wildly_jumping_glitches_do_not_confirm(self):
        """Inconsistent glitch values reset the candidate counter and stay blocked."""
        flt = IncreasingValueFilter(can_reset=False, confirmation_count=3)
        assert flt.filter(100.0) == 100.0
        assert flt.filter(50.0) is None
        assert flt.filter(0.0) is None
        assert flt.filter(10.0) is None
        assert flt.last_valid_value == 100.0
