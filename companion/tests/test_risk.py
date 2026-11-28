import pytest

from ictea.risk import SizingError, size_order

BTC = dict(size_step=0.001, min_size=0.001, min_notional=10, max_leverage=10)


def test_basic_size():
    o = size_order(entry=100_000, stop=99_000, balance=100_000, risk_pct=0.5, available=100_000,
                   daily_loss_room=3_000, max_drawdown_room=6_000, room_guard=0.5, **BTC)
    assert o.size == pytest.approx(0.5)           # $500 / $1,000
    assert o.risk_usd == pytest.approx(500)
    assert o.leverage == 1
    assert o.notes == []


def test_risk_capped_by_daily_loss_room():
    o = size_order(entry=100_000, stop=99_000, balance=100_000, risk_pct=1, available=100_000,
                   daily_loss_room=800, max_drawdown_room=6_000, room_guard=0.5, **BTC)
    assert o.risk_usd == pytest.approx(400)       # 50% of $800 room
    assert o.notes and "loss room" in o.notes[0]


def test_no_room_refuses():
    with pytest.raises(SizingError):
        size_order(entry=100, stop=99, balance=100_000, risk_pct=0.5, available=100_000,
                   daily_loss_room=0, max_drawdown_room=5_000, room_guard=0.5, **BTC)


def test_margin_limits_size_and_leverage():
    o = size_order(entry=100_000, stop=99_900, balance=100_000, risk_pct=1, available=50_000,
                   daily_loss_room=None, max_drawdown_room=None, room_guard=0.5, **BTC)
    # $1,000 / $100 = 10 BTC = $1M notional > $50k × 10x → capped at 5 BTC
    assert o.size == pytest.approx(5.0)
    assert o.leverage == 10


def test_too_small_refuses():
    with pytest.raises(SizingError):
        size_order(entry=100_000, stop=50_000, balance=1_000, risk_pct=0.5, available=1_000,
                   daily_loss_room=None, max_drawdown_room=None, room_guard=0.5, **BTC)


def test_sizing_percentages_and_margin():
    o = size_order(entry=100_000, stop=99_000, balance=100_000, risk_pct=0.5, available=20_000,
                   daily_loss_room=None, max_drawdown_room=None, room_guard=0.5, **BTC)
    # 0.5 BTC = $50,000 notional on a $100k account, $20k available → 3x leverage
    assert o.risk_pct == pytest.approx(0.5)
    assert o.position_pct == pytest.approx(50)
    assert o.leverage == 3 and o.max_leverage == 10
    assert o.margin == pytest.approx(50_000 / 3)
