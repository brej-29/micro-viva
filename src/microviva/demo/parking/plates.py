"""Number plates, as people type them and as cameras read them."""

LOOKALIKES = {"O": "0", "I": "1", "S": "5", "B": "8"}


def normalise(plate):
    return "".join(c for c in plate.upper() if c.isalnum())


def same_plate(typed, seen, allowed=1):
    """Cameras confuse a few characters. Accept that many lookalikes, and nothing else."""
    a, b = normalise(typed), normalise(seen)
    if len(a) != len(b):
        return False
    slips = 0
    for x, y in zip(a, b):
        if x == y:
            continue
        if LOOKALIKES.get(x, x) != LOOKALIKES.get(y, y):
            return False
        slips += 1
    return slips <= allowed


def best_match(typed, plates):
    """The exact plate if it is there, otherwise the first one a camera could have misread."""
    wanted = normalise(typed)
    if wanted in plates:
        return wanted
    for plate in plates:
        if same_plate(wanted, plate):
            return plate
    return None
