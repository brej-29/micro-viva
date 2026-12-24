from parking.report import busiest, clock, replay


def test_busiest_hour():
    assert busiest([(10, 130), (65, 100), (70, 200), (250, 260)]) == 60
    assert busiest([(0, 30), (60, 90)]) == 0
    assert busiest([]) is None


def test_replay_counts_refusals():
    events = [(0, "AA11", "in"), (5, "BB22", "in"), (90, "AA11", "out"), (95, "BB22", "in")]
    takings, refused = replay(events, capacity=1)
    assert refused == 1
    assert takings > 0


def test_clock():
    assert clock(75) == "01:15"
    assert clock(1500) == "01:00 (+1)"
