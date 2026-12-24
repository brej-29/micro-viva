"""The end-of-day numbers."""

from .garage import Garage


def busiest(stays, bucket=60):
    """The start of the busiest period. `stays` are (in, out) minutes; the earliest wins a tie."""
    counts = {}
    for start, end in stays:
        slot = start - start % bucket
        while slot < end:
            counts[slot] = counts.get(slot, 0) + 1
            slot += bucket
    best = None
    for slot in sorted(counts):
        if best is None or counts[slot] > counts[best]:
            best = slot
    return best


def replay(events, capacity):
    """Run a day of (minute, plate, action) events. Returns takings and cars turned away."""
    garage, refused = Garage(capacity), 0
    for minute, plate, action in sorted(events):
        if action == "in":
            if not garage.enter(plate, minute):
                refused += 1
        elif garage.parked:
            garage.leave(plate, minute)
    return garage.takings, refused


def clock(minute):
    day, rest = divmod(minute, 1440)
    label = f"{rest // 60:02d}:{rest % 60:02d}"
    return label if day == 0 else f"{label} (+{day})"
