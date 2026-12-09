"""Unit tests for app.services.slots: add_minutes and business_slots.

No HTTP, no DB. `add_minutes` uses `date.today()` internally as a
container for time arithmetic, but since only `.time()` is returned, the
result is independent of the actual date. The autouse `frozen_time`
fixture is therefore irrelevant here, which is fine: the tests would pass
with or without it.
"""
from __future__ import annotations

from datetime import time

import pytest

from app.services.slots import add_minutes, business_slots


# Expected grid from the design:
# "16 turnos por día (10 en la mañana, de 08:00 a 12:30, y 6 en la tarde,
# de 14:00 a 16:30)."
EXPECTED_SLOTS = [
    time(8, 0), time(8, 30), time(9, 0), time(9, 30), time(10, 0),
    time(10, 30), time(11, 0), time(11, 30), time(12, 0), time(12, 30),
    time(14, 0), time(14, 30), time(15, 0), time(15, 30), time(16, 0),
    time(16, 30),
]


# ---------------------------------------------------------------------------
# add_minutes
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("start, minutes, expected", [
    (time(8, 0), 30, time(8, 30)),
    (time(8, 30), 30, time(9, 0)),
    (time(12, 30), 30, time(13, 0)),   # end of morning block
    (time(16, 30), 30, time(17, 0)),   # end of afternoon block
    (time(0, 0), 30, time(0, 30)),
    (time(23, 45), 30, time(0, 15)),   # wraps past midnight
    (time(8, 0), 0, time(8, 0)),       # zero minutes
    (time(8, 0), 60, time(9, 0)),      # multiple of slot duration
    (time(8, 0), 90, time(9, 30)),
    (time(8, 0), 15, time(8, 15)),     # not a multiple of the slot
])
def test_add_minutes(start, minutes, expected):
    assert add_minutes(start, minutes) == expected


def test_add_minutes_returns_a_time_instance():
    """Type check: the helper returns `datetime.time`, not `datetime`."""
    result = add_minutes(time(8, 0), 30)
    assert type(result) is time


# ---------------------------------------------------------------------------
# business_slots
# ---------------------------------------------------------------------------
def test_business_slots_returns_sixteen_slots():
    assert len(business_slots()) == 16


def test_business_slots_matches_the_expected_grid():
    assert business_slots() == EXPECTED_SLOTS


def test_business_slots_excludes_lunch_break():
    slots = business_slots()
    assert time(13, 0) not in slots
    assert time(13, 30) not in slots


def test_morning_block_has_ten_slots():
    morning = [s for s in business_slots() if s < time(13, 0)]
    assert len(morning) == 10
    assert morning[0] == time(8, 0)
    assert morning[-1] == time(12, 30)


def test_afternoon_block_has_six_slots():
    afternoon = [s for s in business_slots() if s >= time(14, 0)]
    assert len(afternoon) == 6
    assert afternoon[0] == time(14, 0)
    assert afternoon[-1] == time(16, 30)


def test_slots_are_strictly_ascending():
    slots = business_slots()
    assert slots == sorted(slots)


def test_business_slots_returns_independent_lists():
    """Mutating one result must not corrupt the next call (no cached list)."""
    a = business_slots()
    a.append(time(23, 59))
    a.clear()

    b = business_slots()
    assert b == EXPECTED_SLOTS