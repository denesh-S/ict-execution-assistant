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
