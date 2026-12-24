"""Cars in, cars out."""

from .plates import best_match, normalise
from .tariff import fee


class Garage:
    def __init__(self, capacity, reserved=0):
        self.capacity = capacity
        self.reserved = reserved
        self.parked = {}
        self.takings = 0

    def free(self, member=False):
        """Spaces open to this driver. Members may also use the reserved ones."""
        spaces = self.capacity - len(self.parked)
        if not member:
            spaces -= self.reserved
        return max(spaces, 0)

    def enter(self, plate, at, member=False):
        plate = normalise(plate)
        if plate in self.parked:
            raise ValueError("already inside")
        if self.free(member) == 0:
            return False
        self.parked[plate] = (at, member)
        return True

    def leave(self, plate, at):
        found = best_match(plate, self.parked)
        if found is None:
            raise KeyError(plate)
        since, member = self.parked.pop(found)
        due = fee(at - since, member=member)
        self.takings += due
        return due
