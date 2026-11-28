import pytest

from ictea import config
from ictea.engine import Settings

KEYS = ["STOP_MODE", "BIAS", "SWEEP_LEVELS", "MIN_RR", "SETUP_LIFE", "KZ_ONLY", "DISPLACEMENT",
        "SWING_STRENGTH", "KZ_NY_AM", "ENTRY_MODE"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)


def test_defaults_when_unset():
    assert config.engine_settings() == Settings()


def test_reads_every_kind_of_setting(monkeypatch):
    monkeypatch.setenv("STOP_MODE", "FVG")
    monkeypatch.setenv("BIAS", "trend+pd")
    monkeypatch.setenv("SWEEP_LEVELS", "htf")
    monkeypatch.setenv("MIN_RR", "1.5")
    monkeypatch.setenv("SETUP_LIFE", "90")
    monkeypatch.setenv("KZ_ONLY", "false")
    monkeypatch.setenv("DISPLACEMENT", "2")          # alias for disp_mult
    monkeypatch.setenv("SWING_STRENGTH", "2")        # alias for piv_len
    monkeypatch.setenv("KZ_NY_AM", "0830-1100")
    s = config.engine_settings()
    assert (s.stop_mode, s.bias, s.sweep_levels) == ("fvg", "trend+pd", "htf")
    assert s.min_rr == 1.5 and s.setup_life == 90 and s.kz_only is False
    assert s.disp_mult == 2.0 and s.piv_len == 2 and s.kz_ny_am == "0830-1100"


@pytest.mark.parametrize("key,val", [("STOP_MODE", "wick"), ("BIAS", "up"), ("MIN_RR", "two"),
                                     ("KZ_ONLY", "maybe"), ("KZ_NY_AM", "7-10"), ("SETUP_LIFE", "1.5")])
def test_bad_values_are_rejected_with_a_clear_message(monkeypatch, key, val):
    monkeypatch.setenv(key, val)
    with pytest.raises(SystemExit) as e:
        config.engine_settings()
    assert key in str(e.value)



def test_risk_options_parse_and_validate():
    assert config.parse_risk_options("0.25, 0.5,1") == [0.25, 0.5, 1.0]
    for bad in ("", "a,b", "0.5,0.5,1,2,3", "0", "10"):
        with pytest.raises(SystemExit):
            config.parse_risk_options(bad)
