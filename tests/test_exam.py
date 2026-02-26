from eval import exam


def results(ranks, sources):
    found = [{"type": kind, "rank": place} for kind, place in ranks]
    return found + [{"type": "none", "sources": [("a", "hal. 1")] * bool(shown)} for shown in sources]


def test_limits_are_exactly_the_agreed_ones():
    others = [("id-id", 1)] * 10
    edge = results([("id-en", 5)] * 9 + [("id-en", 6)] + others[1:] + [("id-id", None)], [1, 0, 0, 0, 0])
    assert exam.passed(edge)[2]  # 18 dari 20, 9 dari 10, 1 salah-temu
    assert not exam.passed(results([("id-en", 5)] * 8 + [("id-en", 6)] * 2 + others, [0] * 5))[2]
    assert not exam.passed(results([("id-en", 1)] * 10 + others[3:] + [("id-id", 6)] * 3, [0] * 5))[2]
    assert not exam.passed(results([("id-en", 1)] * 10 + others, [1, 1, 0, 0, 0]))[2]
