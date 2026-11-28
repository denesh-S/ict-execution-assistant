import pytest

from ictea import backtest as bt
from ictea.engine import Settings

from test_engine import long_scenario


def test_backtest_scores_the_scenario_trade():
    res = bt.run({"BTC": long_scenario()}, Settings())
    assert res.setups == 1 and res.filled == 1
    t = res.trades[0]
    assert t.result == "target" and t.r == pytest.approx(2.0)
    assert res.win_rate == 1 and res.total_r == pytest.approx(2.0)
    assert res.max_drawdown_r == 0
    text = bt.report(res, 0.5)
    assert "Win rate          100%" in text and "+1.0%" in text      # 2R × 0.5%


def test_backtest_counts_filter_skips():
    res = bt.run({"BTC": long_scenario()}, Settings(bias="trend"))
    assert res.setups == 0 and sum(res.skipped.values()) == 1


def test_overrides_parse_types_and_reject_unknown():
    s = bt.apply_overrides(Settings(), {"min_rr": "1.5", "piv_len": "2", "kz_only": "false", "stop_mode": "fvg"})
    assert s.min_rr == 1.5 and s.piv_len == 2 and s.kz_only is False and s.stop_mode == "fvg"
    with pytest.raises(SystemExit):
        bt.apply_overrides(Settings(), {"nope": "1"})


def test_compare_runs_all_presets():
    out = bt.compare({"BTC": long_scenario()}, Settings())
    for name, _ in bt.PRESETS:
        assert name in out


def test_fees_are_converted_to_r_and_subtracted():
    # entry 100, stop 99 → 1R = 1.0; 0.1%/fill → 0.2 round trip; 2.4%/day swap held 1h → 0.1
    assert bt.trade_fee_r(100, 99, 0, 3_600_000, 0.1, 2.4) == pytest.approx(0.3)
    gross = bt.run({"BTC": long_scenario()}, Settings())
    net = bt.run({"BTC": long_scenario()}, Settings(), fee_pct=0.03, swap_pct_day=0.03)
    assert net.trades[0].fee_r > 0
    assert net.total_r == pytest.approx(gross.total_r - net.trades[0].fee_r)
