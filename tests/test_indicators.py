from app.indicators import ema, rsi_wilder, macd_histogram, atr_wilder, rvol_completed_day, technical_metrics


def test_ema_constant():
    assert ema([10]*200,200)==10
    assert ema([1]*8,9) is None


def test_rsi_constant_and_trend():
    assert rsi_wilder([5]*30)==50
    assert rsi_wilder(list(range(40)))==100
    assert rsi_wilder(list(range(40,0,-1)))==0


def test_macd_constant():
    m=macd_histogram([5]*50)
    assert m and all(abs(v)<1e-10 for v in m.values())


def test_atr_constant_range():
    assert atr_wilder([11]*40,[9]*40,[10]*40)==2


def test_rvol_completed_day_excludes_last_from_average():
    assert rvol_completed_day([100]*20+[200])==2
    assert rvol_completed_day([100]*20) is None


def test_daily_vwap_not_fabricated():
    bars=[{"close":10,"high":11,"low":9,"volume":100} for _ in range(230)]
    m=technical_metrics(bars)
    assert m["vwap_session"] is None
    assert m["time_adjusted_rvol"] is None


def test_support_uses_prior_sessions():
    bars=[{"close":10,"high":11,"low":9,"volume":100} for _ in range(22)]
    bars[-1]["low"]=0.1
    m=technical_metrics(bars)
    assert m["support_prev20"]==9
