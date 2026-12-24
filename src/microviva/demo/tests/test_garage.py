import pytest
from parking.garage import Garage


def test_reserved_spaces_are_for_members():
    garage = Garage(3, reserved=1)
    assert garage.enter("AA11", 0)
    assert garage.enter("BB22", 5)
    assert not garage.enter("CC33", 6)
    assert garage.enter("DD44", 7, member=True)
    assert garage.free(member=True) == 0


def test_leaving_takes_money():
    garage = Garage(2)
    garage.enter("AB10", 0)
    assert garage.leave("AB1O", 65) == 250
    assert garage.takings == 250
    assert garage.free() == 2


def test_cannot_enter_twice():
    garage = Garage(2)
    garage.enter("AB10", 0)
    with pytest.raises(ValueError):
        garage.enter("ab 10", 5)


def test_unknown_car():
    with pytest.raises(KeyError):
        Garage(1).leave("AB10", 5)
