import pytest
from parking.tariff import fee, hourly_rate, split_fee, started_hours


def test_grace_period_is_free():
    assert fee(0) == 0
    assert fee(10) == 0


def test_short_stay():
    assert fee(45) == 300
    assert fee(65) == 250


def test_long_stay_uses_the_cheaper_band():
    assert fee(200) == 800
    assert hourly_rate(180) <= hourly_rate(60)


def test_daily_cap():
    assert fee(23 * 60) == 1800
    assert fee(24 * 60 + 30) == 2100


def test_members_pay_less():
    assert fee(200, member=True) < fee(200)


def test_negative_stay():
    with pytest.raises(ValueError):
        fee(-1)


@pytest.mark.parametrize("minutes,hours", [(0, 0), (59, 1), (70, 1), (71, 2), (130, 2)])
def test_started_hours(minutes, hours):
    assert started_hours(minutes) == hours


def test_split_fee_adds_up():
    assert sum(split_fee(1000, 3)) == 1000
    assert len(split_fee(1001, 4)) == 4
