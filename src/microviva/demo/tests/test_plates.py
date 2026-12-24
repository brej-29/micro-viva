from parking.plates import best_match, normalise, same_plate


def test_normalise():
    assert normalise("ab-12 cde") == "AB12CDE"


def test_one_misread_is_forgiven():
    assert same_plate("AB12 CDO", "AB12CD0")
    assert not same_plate("AB12 CDE", "AB12CDF")


def test_two_misreads_are_not():
    assert not same_plate("BO12", "8012")
    assert same_plate("BO12", "8012", allowed=2)


def test_different_length():
    assert not same_plate("AB1", "AB12")


def test_best_match_prefers_exact():
    assert best_match("AB10", ["ABI0", "AB10"]) == "AB10"
    assert best_match("AB1O", ["XY99", "AB10"]) == "AB10"
    assert best_match("ZZ99", ["AB10"]) is None
