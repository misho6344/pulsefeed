import math

from app.ranking import (VelState, advance, apply_author_cap, engagement, raw_score, zscores)


def test_engagement_formula():
    assert engagement(0, 0, 0, 0) == 0
    assert math.isclose(engagement(999, 10, 2, 3), 3000 + 30 + 10 + 12)
    # views None (Reddit) და უარყოფითი მნიშვნელობები არ ტეხს ფორმულას
    assert engagement(None, 100, 10, None) == 300 + 50
    assert engagement(-5, -1, -1, -1) == 0


def test_views_are_logarithmic():
    # 100× მეტი ნახვა E-ს მხოლოდ +2000-ით ზრდის
    assert math.isclose(engagement(10_000, 0, 0, 0) - engagement(99, 0, 0, 0), 2000.0, rel_tol=1e-3)


def test_first_snapshot_initialises():
    s = advance(None, 1000, 10, 50.0, 0.4)
    assert (s.n, s.velocity, s.last_ts) == (1, 0.0, 1000)


def test_first_rate_is_taken_directly_then_ema():
    s = advance(None, 0, 10, 0.0, 0.4)
    s = advance(s, 3600, 10, 100.0, 0.4)          # 100 E/სთ
    assert s.n == 2 and math.isclose(s.velocity, 100.0)
    s = advance(s, 7200, 10, 100.0, 0.4)          # 0 E/სთ → 0.4*0 + 0.6*100
    assert math.isclose(s.velocity, 60.0)


def test_too_close_snapshot_is_ignored():
    s = advance(None, 0, 10, 0.0, 0.4)
    assert advance(s, 30, 11, 5.0, 0.4) is s


def test_decreasing_engagement_is_clamped_to_zero():
    s = advance(None, 0, None, 500.0, 0.4)
    s = advance(s, 600, None, 400.0, 0.4)
    assert s.velocity == 0.0


def test_spike_filter_ignores_8x_jump_within_90s():
    s = advance(None, 0, 1000, 3000.0, 0.4)
    spiked = advance(s, 80, 9000, 3954.0, 0.4)    # 9× ნახვა 80 წამში
    assert spiked is s
    ok = advance(s, 80, 7000, 3845.0, 0.4)        # 7× — ჭერს ქვემოთაა
    assert ok.n == 2
    late = advance(s, 600, 9000, 3954.0, 0.4)     # იგივე ნახტომი, მაგრამ 10 წუთში — ჭერი არ მოქმედებს
    assert late.n == 2


def test_raw_score_decays_with_age():
    young = raw_score(100, 1, 1.5)
    old = raw_score(100, 24, 1.5)
    assert young > old * 20


def test_raw_score_monotonic_in_velocity():
    assert raw_score(500, 3, 1.5) > raw_score(50, 3, 1.5)


def test_zscores():
    z = zscores([1, 2, 3])
    assert math.isclose(sum(z), 0, abs_tol=1e-9)
    assert math.isclose(z[2], -z[0])
    assert zscores([5, 5, 5]) == [0.0, 0.0, 0.0]
    assert zscores([7]) == [0.0]
    assert zscores([]) == []


def test_author_cap_only_applies_inside_window():
    items = [("A", i) for i in range(6)] + [("B", 0)]
    out = apply_author_cap(items, lambda t: t[0], cap=3, window=5)
    assert out == [("A", 0), ("A", 1), ("A", 2), ("B", 0)]
    # ფანჯრის გარეთ ჭერი აღარ მოქმედებს
    big = [("A", i) for i in range(10)]
    capped = apply_author_cap(big, lambda t: t[0], cap=3, window=3)
    assert len(capped) == 10


def test_author_cap_ignores_missing_author():
    items = [(None, i) for i in range(10)]
    assert len(apply_author_cap(items, lambda t: t[0], cap=3, window=100)) == 10
