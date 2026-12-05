"""Filters for normalizing and stabilizing sensor readings.

FusionSolar's cloud API occasionally returns transient ``0`` or dropped values
for cumulative/daily energy counters during telemetry gaps or midnight rollovers.
This module guards ``TOTAL_INCREASING`` sensors against those spikes while
still allowing legitimate resets and baseline shifts.
"""

from datetime import date


def check_increasing_value(
    new_value: float,
    last_valid_value: float | None,
    can_reset: bool,
    significant_drop_fraction: float = 0.25,
    reset_near_zero_threshold: float = 1.0,
) -> float | None:
    """Validate a single reading for a ``TOTAL_INCREASING`` sensor.

    Returns ``new_value`` if it increases, stays flat, or represents a minor
    measurement jitter (<= ``significant_drop_fraction``). Large drops are
    rejected (returns ``None``) unless ``can_reset`` is True and the new value
    is near zero, which indicates a genuine daily/monthly counter reset.
    """
    if last_valid_value is None or last_valid_value <= 0:
        return new_value

    if new_value >= last_valid_value:
        return new_value

    drop_fraction = (last_valid_value - new_value) / last_valid_value

    if drop_fraction > significant_drop_fraction and (
        not can_reset or new_value > reset_near_zero_threshold
    ):
        return None

    return new_value


class IncreasingValueFilter:
    """Stateful guard for ``TOTAL_INCREASING`` sensors with date and repeat awareness.

    Wraps :func:`check_increasing_value` with two recovery mechanisms so a
    sensor never gets permanently stuck on an outdated high-water mark:

    1. Calendar rollover: when ``can_reset=True`` and ``current_date`` advances
       past ``last_valid_date``, any new reading is accepted as the new day's
       baseline (even if the midnight zero-reset was missed).
    2. Candidate confirmation: if a drop is blocked, consecutive consistent
       readings at the lower level are counted; once ``confirmation_count``
       readings agree, the filter accepts the lower value as a real baseline
       change.
    """

    def __init__(
        self,
        can_reset: bool = False,
        significant_drop_fraction: float = 0.25,
        reset_near_zero_threshold: float = 1.0,
        confirmation_count: int = 3,
    ) -> None:
        """Initialize filter thresholds and state."""
        self.can_reset = can_reset
        self.significant_drop_fraction = significant_drop_fraction
        self.reset_near_zero_threshold = reset_near_zero_threshold
        self.confirmation_count = max(1, confirmation_count)

        self.last_valid_value: float | None = None
        self.last_valid_date: date | None = None
        self._candidate_value: float | None = None
        self._candidate_count: int = 0

    def _reset_candidate(self) -> None:
        """Clear any pending lower-baseline candidate."""
        self._candidate_value = None
        self._candidate_count = 0

    def _is_consistent_candidate(self, new_value: float) -> bool:
        """Return True if ``new_value`` matches or steadily grows from the candidate."""
        if self._candidate_value is None:
            return False
        if abs(new_value - self._candidate_value) <= max(
            1.0, abs(self._candidate_value) * 0.25
        ):
            return True
        return 0 < self._candidate_value <= new_value <= self._candidate_value * 2.0

    def filter(
        self, new_value: float, current_date: date | None = None
    ) -> float | None:
        """Evaluate a new reading, returning the accepted value or ``None`` if blocked."""
        # A new calendar day on a resettable sensor always starts a fresh baseline.
        if (
            self.can_reset
            and current_date is not None
            and self.last_valid_date is not None
            and current_date > self.last_valid_date
        ):
            self.last_valid_value = new_value
            self.last_valid_date = current_date
            self._reset_candidate()
            return new_value

        res = check_increasing_value(
            new_value=new_value,
            last_valid_value=self.last_valid_value,
            can_reset=self.can_reset,
            significant_drop_fraction=self.significant_drop_fraction,
            reset_near_zero_threshold=self.reset_near_zero_threshold,
        )
        if res is not None:
            self.last_valid_value = res
            if current_date is not None:
                self.last_valid_date = current_date
            self._reset_candidate()
            return res

        # Blocked as a drop: track consecutive consistent readings before accepting.
        if self._is_consistent_candidate(new_value):
            self._candidate_count += 1
            self._candidate_value = new_value
        else:
            self._candidate_value = new_value
            self._candidate_count = 1

        if self._candidate_count >= self.confirmation_count:
            self.last_valid_value = new_value
            if current_date is not None:
                self.last_valid_date = current_date
            self._reset_candidate()
            return new_value

        return None
