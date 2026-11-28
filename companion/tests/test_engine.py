from datetime import datetime, timedelta

import pytest

import dataclasses

from ictea.engine import NY, Candle, Engine, IN_TRADE, IDLE, Settings as _Settings, in_window, window

# The scenarios below are built on the ICT ranges (Asia 20:00-00:00 NY, London 02:00-05:00 NY).
ICT_SESSIONS = dict(asia="2000-0000", asia_tz="America/New_York", london="0200-0500", london_tz="America/New_York")


def Settings(**kw):
    """Engine settings with the ICT session ranges the test scenarios rely on."""
    return _Settings(**{**ICT_SESSIONS, **kw})


def ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


class Feed:
    """Builds consecutive 5m candles in New York time."""

    def __init__(self, start: datetime):
        self.t = start
        self.n = 0
        self.candles: list[Candle] = []

    def bar(self, o, h, l, c):
        self.candles.append(Candle(ms(self.t), o, h, l, c))
        self.t += timedelta(minutes=5)

    def base(self, until: datetime):
        while self.t < until:
            self.n += 1
            if self.n % 2:
                self.bar(99.95, 100.15, 99.85, 100.05)
            else:
                self.bar(100.05, 100.15, 99.85, 99.95)


def at(day, hh, mm=0):
    return datetime(2026, 11, day, hh, mm, tzinfo=NY)


def long_scenario() -> list[Candle]:
    f = Feed(at(23, 18))                      # Monday 18:00 NY
    f.base(at(23, 21))
    f.bar(100, 101, 99.9, 100)                # Asia high 101
    f.base(at(23, 22))
    f.bar(100, 100.1, 99, 100)                # Asia low 99
    f.base(at(24, 3))
    f.bar(100, 100.5, 99.9, 100)              # London high 100.5
    f.base(at(24, 4))
    f.bar(100, 100.1, 99.5, 100)              # London low 99.5
    f.base(at(24, 7))
    # NY AM killzone
    f.bar(100, 100.3, 99.9, 100.2)            # 07:00 swing high 100.3
    f.bar(100.2, 100.15, 99.9, 100.0)
    f.bar(100.0, 100.05, 99.7, 99.8)
    f.bar(99.8, 99.85, 99.55, 99.6)
    f.bar(99.6, 99.65, 99.25, 99.3)           # 07:20 sweeps London L
    f.bar(99.3, 99.4, 98.8, 99.2)             # 07:25 sweeps Asia L
    f.bar(99.2, 99.4, 99.1, 99.3)
    f.bar(99.3, 100.6, 99.25, 100.5)          # 07:35 displacement + MSS (also takes London H)
    f.bar(100.5, 100.8, 100.4, 100.7)         # 07:40 FVG 99.4–100.4 → READY
    f.bar(100.7, 100.75, 100.2, 100.3)
    f.bar(100.3, 100.35, 99.85, 100.0)        # 07:50 retrace to CE 99.9 → filled
    f.bar(100.0, 100.6, 99.95, 100.5)
    f.bar(100.5, 102.8, 100.4, 102.6)         # 08:00 run to target
    return f.candles


def run(candles, settings=None):
    eng = Engine("BTC", settings or Settings())
    events = []
    for c in candles:
        events += eng.update(c)
    return eng, events


def test_windows():
    assert window("2000-0000") == (1200, 0)
    assert in_window(1230, (1200, 0)) and not in_window(0, (1200, 0))
    assert in_window(120, (120, 300)) and not in_window(300, (120, 300))


def test_full_long_setup():
    eng, events = run(long_scenario())
    kinds = [e.kind for e in events]
    assert kinds == ["sweep", "sweep", "mss", "ready", "filled", "target"], kinds

    plan = next(e.plan for e in events if e.kind == "ready")
    assert plan.direction == 1
    assert plan.sweep_name == "Asia L"
    assert plan.killzone == "NY AM"
    assert plan.fvg_top == pytest.approx(100.4)
    assert plan.fvg_bot == pytest.approx(99.4)
    assert plan.entry == pytest.approx(99.9)
    assert plan.stop < 98.8
    assert plan.rr == pytest.approx(2.0)
    assert "no level" in plan.target_name
    assert eng.st == IDLE


def test_edge_entry_mode():
    _, events = run(long_scenario(), Settings(entry_mode="edge"))
    plan = next(e.plan for e in events if e.kind == "ready")
    assert plan.entry == pytest.approx(100.4)


def test_level_target_preferred_over_fallback():
    # With a low min R:R, the nearest buy-side level (Asia H 101) becomes the target
    _, events = run(long_scenario(), Settings(min_rr=0.5))
    plan = next(e.plan for e in events if e.kind == "ready")
    assert plan.target_name == "Asia H"
    assert plan.target == pytest.approx(101)


def test_no_setup_outside_killzone():
    candles = long_scenario()
    # Same shape but kill zones moved away from 07:00
    _, events = run(candles, Settings(kz_london="0000-0001", kz_ny_am="0000-0001", kz_ny_pm="0000-0001"))
    assert [e for e in events if e.kind == "ready"] == []


def test_invalidation_when_fvg_closed_through():
    candles = long_scenario()[:-3]              # up to the bar after READY
    last = candles[-1]
    candles.append(Candle(last.t + 300_000, 100.3, 100.3, 99.0, 99.1))   # closes below FVG bottom
    eng, events = run(candles)
    assert events[-1].kind == "invalid"
    assert "closed through" in events[-1].message
    assert eng.st == IDLE


def test_duplicate_candles_ignored():
    candles = long_scenario()
    eng = Engine("BTC", Settings())
    for c in candles[:50]:
        eng.update(c)
    idx = eng.idx
    assert eng.update(candles[10]) == []
    assert eng.idx == idx


def test_max_rr_skips_far_level_and_caps_fallback():
    # Asia H (≈0.97R) is allowed with min 0.5 / max 5 …
    _, ev = run(long_scenario(), Settings(min_rr=0.5, max_rr=5))
    assert next(e.plan for e in ev if e.kind == "ready").target_name == "Asia H"
    # … but rejected when max R:R is 0.8, and the 2R fallback is capped to 0.8R
    _, ev = run(long_scenario(), Settings(min_rr=0.5, max_rr=0.8))
    plan = next(e.plan for e in ev if e.kind == "ready")
    assert plan.target_name == "0.8R (no level)"
    assert plan.rr == pytest.approx(0.8)


def _until(candles, hh, mm):
    """Candles up to and including the one at hh:mm NY on the scenario day."""
    cut = ms(at(24, hh, mm))
    return [c for c in candles if c.t <= cut]


def test_open_trade_survives_midnight():
    cs = _until(long_scenario(), 7, 55)           # filled at 07:50, still open
    f = Feed(datetime.fromtimestamp(cs[-1].t / 1000, NY) + timedelta(minutes=5))
    f.base(at(25, 1))                             # drift quietly past midnight
    f.bar(100.0, 103.0, 99.9, 102.9)              # next day: run to target
    eng, ev = run(cs + f.candles, Settings(setup_life=1000))
    assert [e.kind for e in ev][-1] == "target"


def test_fill_and_stop_on_same_candle_is_a_loss():
    cs = _until(long_scenario(), 7, 45)           # READY, waiting for entry 99.9
    last = cs[-1]
    cs.append(Candle(last.t + 300_000, 100.3, 100.3, 98.5, 99.5))   # tags entry AND stop, closes inside FVG
    eng, ev = run(cs)
    assert [e.kind for e in ev][-2:] == ["filled", "stop"]
    assert eng.st == IDLE


def test_fvg_stop_mode_is_tighter():
    _, ev = run(long_scenario(), Settings(stop_mode="fvg"))
    p = next(e.plan for e in ev if e.kind == "ready")
    assert 99.0 < p.stop < 99.4                    # just below the FVG bottom, not below the 98.8 sweep


def test_htf_only_ignores_session_sweeps():
    _, ev = run(long_scenario(), Settings(sweep_levels="htf"))
    assert not any(e.kind == "ready" for e in ev)  # scenario only sweeps Asia/London levels


def test_trend_bias_blocks_counter_trend_long():
    # long scenario's entry (99.9) sits below its long EMA (~100) → counter-trend → skipped
    eng, ev = run(long_scenario(), Settings(bias="trend", bias_len=600))
    assert not any(e.kind == "ready" for e in ev)


def test_new_york_session_levels_created_after_session():
    eng, _ = run(long_scenario(), Settings(new_york="0700-1000"))   # scenario ends 08:05, inside the session
    assert not any(l.name.startswith("NY ") for l in eng.levels)
    f = Feed(datetime.fromtimestamp(eng.last_t / 1000, NY) + timedelta(minutes=5))
    f.base(at(24, 10, 5))                  # run past 10:00 NY → NY H / NY L appear
    for c in f.candles:
        eng.update(c)
    names = {l.name: l.price for l in eng.levels}
    assert "NY H" in names and "NY L" in names
    assert names["NY H"] == pytest.approx(102.8)


from datetime import timezone as _tz


def _kz_at_utc(y, m, d, hh, mm, settings=None):
    eng = Engine("X", settings)
    eng.update(Candle(ms(datetime(y, m, d, hh, mm, tzinfo=_tz.utc)), 1, 1, 1, 1))
    return eng.kz_name


def test_killzones_follow_us_daylight_saving():
    # NY AM killzone 07:00-10:00 New York = 11:00-14:00 UTC in summer (EDT), 12:00-15:00 UTC in winter (EST)
    assert _kz_at_utc(2026, 7, 15, 11, 5) == "NY AM"
    assert _kz_at_utc(2026, 7, 15, 14, 5) == ""
    assert _kz_at_utc(2026, 11, 25, 11, 5) == ""
    assert _kz_at_utc(2026, 11, 25, 12, 5) == "NY AM"
    # in India (no DST) that is 16:30-19:30 IST in summer and 17:30-20:30 IST in winter
    assert _kz_at_utc(2026, 7, 15, 11, 0) == "NY AM"     # 16:30 IST
    assert _kz_at_utc(2026, 11, 25, 12, 0) == "NY AM"    # 17:30 IST


def test_session_times_can_be_written_in_another_timezone():
    # same NY AM window written in India time (winter): 17:30-20:30 IST
    s = Settings(session_tz="Asia/Kolkata", kz_ny_am="1730-2030", kz_london="0000-0001", kz_ny_pm="0000-0001")
    assert _kz_at_utc(2026, 11, 25, 12, 5, s) == "NY AM"
    assert _kz_at_utc(2026, 11, 25, 15, 5, s) == ""


def test_default_new_york_box_starts_at_the_0930_open():
    # 09:30 New York = 14:30 UTC in winter = 20:00 IST
    eng = Engine("X")
    assert eng.w_ny == (570, 960)
    for hh, mm, inside in ((14, 25, False), (14, 30, True), (20, 55, True), (21, 0, False)):
        dt = datetime(2026, 11, 27, hh, mm, tzinfo=_tz.utc).astimezone(NY)
        assert in_window(dt.hour * 60 + dt.minute, eng.w_ny) is inside, (hh, mm)



def test_market_session_defaults_follow_each_city():
    """Default boxes = real market hours. Asia opens 05:30 IST all year; London 13:30 IST in
    winter and 12:30 IST in UK summer time; New York 20:00 IST in winter and 19:00 IST in summer."""
    eng = Engine("X", _Settings())
    zones = {name: (zone, win) for name, zone, win, *_ in eng.session_zones}

    def opens_at(name, y, m, d, hh, mm):
        zone, win = zones[name]
        at_ = datetime(y, m, d, hh, mm, tzinfo=_tz.utc)
        before = at_ - timedelta(minutes=5)
        inside = lambda t: in_window(t.astimezone(zone).hour * 60 + t.astimezone(zone).minute, win)
        return inside(at_) and not inside(before)

    assert opens_at("Asia", 2026, 11, 27, 0, 0)       # 05:30 IST
    assert opens_at("Asia", 2026, 7, 15, 0, 0)        # 05:30 IST (Japan has no DST)
    assert opens_at("London", 2026, 11, 27, 8, 0)     # 13:30 IST (GMT)
    assert opens_at("London", 2026, 7, 15, 7, 0)      # 12:30 IST (BST)
    assert opens_at("NY", 2026, 11, 27, 14, 30)       # 20:00 IST (EST)
    assert opens_at("NY", 2026, 7, 15, 13, 30)        # 19:00 IST (EDT)
