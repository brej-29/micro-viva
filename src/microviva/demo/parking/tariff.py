"""What a stay costs."""

GRACE_MINUTES = 10
DAY_MINUTES = 24 * 60

BANDS = [(60, 300), (180, 250), (None, 200)]   # up to N minutes, cents per started hour


def started_hours(minutes):
    """Whole hours billed. Leaving within the grace period of a new hour does not start it."""
    hours, rest = divmod(minutes, 60)
    if rest > GRACE_MINUTES:
        hours += 1
    return hours


def hourly_rate(minutes):
    for limit, cents in BANDS:
        if limit is None or minutes <= limit:
            return cents


def fee(minutes, daily_cap=1800, member=False):
    """Cents owed for a stay."""
    if minutes < 0:
        raise ValueError("a stay cannot be negative")
    if minutes <= GRACE_MINUTES:
        return 0
    days, rest = divmod(minutes, DAY_MINUTES)
    total = days * daily_cap + min(daily_cap, started_hours(rest) * hourly_rate(rest))
    if member:
        total -= total // 5
    return total


def split_fee(total, people):
    """Share a fee in whole cents. The first people pay the odd cents."""
    share, odd = divmod(total, people)
    return [share + 1 if i < odd else share for i in range(people)]
