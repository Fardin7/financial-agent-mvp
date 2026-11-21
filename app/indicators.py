"""Deterministic daily and intraday technical indicators."""
from __future__ import annotations
from math import fsum


def ema(series: list[float], period: int) -> float | None:
    if period <= 0 or len(series) < period:
        return None
    value = fsum(series[:period]) / period
    k = 2 / (period + 1)
    for price in series[period:]:
        value = price * k + value * (1 - k)
    return value


def ema_series(series: list[float], period: int) -> list[float | None]:
    results: list[float | None] = [None] * len(series)
    if period <= 0 or len(series) < period:
        return results
    value = fsum(series[:period]) / period
    results[period - 1] = value
    k = 2 / (period + 1)
    for i in range(period, len(series)):
        value = series[i] * k + value * (1 - k)
        results[i] = value
    return results


def rsi_wilder(close: list[float], period: int = 14) -> float | None:
    if len(close) < period + 1:
        return None
    changes = [close[i] - close[i-1] for i in range(1, len(close))]
    gain = fsum(max(d, 0.0) for d in changes[:period]) / period
    loss = fsum(max(-d, 0.0) for d in changes[:period]) / period
    for change in changes[period:]:
        gain = (gain * (period - 1) + max(change, 0.0)) / period
        loss = (loss * (period - 1) + max(-change, 0.0)) / period
    if loss == 0:
        return 100.0 if gain > 0 else 50.0
    return 100 - 100 / (1 + gain / loss)


def macd_histogram(close: list[float]) -> dict[str, float] | None:
    fast = ema_series(close, 12)
    slow = ema_series(close, 26)
    macd_points = [f - s for f, s in zip(fast, slow) if f is not None and s is not None]
    if len(macd_points) < 9:
        return None
    signal = ema(macd_points, 9)
    if signal is None:
        return None
    last = macd_points[-1]
    return {"macd": last, "signal": signal, "histogram": last - signal}


def atr_wilder(high: list[float], low: list[float], close: list[float], period: int = 14) -> float | None:
    if len(close) < period + 1 or not (len(high) == len(low) == len(close)):
        return None
    tr = [max(high[i] - low[i], abs(high[i] - close[i-1]), abs(low[i] - close[i-1])) for i in range(1, len(close))]
    value = fsum(tr[:period]) / period
    for item in tr[period:]:
        value = (value * (period - 1) + item) / period
    return value


def rvol_completed_day(volumes: list[float], period: int = 20) -> float | None:
    """Last COMPLETED daily candle / preceding N completed sessions, not time-adjusted RVOL."""
    if len(volumes) < period + 1:
        return None
    average = fsum(volumes[-period-1:-1]) / period
    return volumes[-1] / average if average > 0 else None


def technical_metrics(bars: list[dict]) -> dict:
    close = [b["close"] for b in bars]
    high = [b["high"] for b in bars]
    low = [b["low"] for b in bars]
    volume = [b["volume"] for b in bars]
    macd = macd_histogram(close)
    result = {
        "close": close[-1] if close else None,
        "ema9": ema(close, 9),
        "ema20": ema(close, 20),
        "ema50": ema(close, 50),
        "ema200": ema(close, 200),
        "rsi14": rsi_wilder(close),
        "macd": macd,
        "atr14": atr_wilder(high, low, close),
        "daily_rvol20": rvol_completed_day(volume),
        "support_prev20": min(low[-21:-1]) if len(low) >= 21 else None,
        "resistance_prev20": max(high[-21:-1]) if len(high) >= 21 else None,
        "vwap_session": None,
        "vwap_status": "unavailable",
        "time_adjusted_rvol": None,
        "rvol_status": "unavailable",
        "vwap_reason": "True regular-session VWAP requires intraday volume/price bars or trades; daily OHLCV cannot determine it.",
        "rvol_reason": "Only completed-session daily RVOL is computed; time-adjusted intraday RVOL requires intraday data.",
        "bars": len(bars),
    }
    return result


def intraday_metrics(current, historical, unavailable_reason=None, *, required_sessions=20) -> dict:
    """Calculate from completed minute bars aligned to the same elapsed session time."""
    result = {
        "vwap_session": None, "vwap_status": "unavailable",
        "time_adjusted_rvol": None, "rvol_status": "unavailable",
        "intraday_rvol_history_sessions": len(historical),
    }
    if not current:
        reason = unavailable_reason or "Missing minute bars in the expected regular-session interval."
        return {**result, "vwap_reason": reason, "rvol_reason": reason}
    total = fsum(bar.values["volume"] for bar in current)
    traded = [bar for bar in current if bar.values["volume"] > 0]
    if total > 0 and all(bar.vwap is not None for bar in traded):
        result.update(vwap_session=fsum(bar.vwap * (bar.values["volume"] / total) for bar in traded),
                      vwap_status="available", vwap_reason=None)
    else:
        result["vwap_reason"] = "Provider minute VWAP or positive volume is unavailable."
    if len(historical) < required_sessions:
        result["rvol_reason"] = f"Need {required_sessions} complete historical intervals of the same elapsed length."
        return result
    average = fsum(fsum(bar.values["volume"] for bar in session) / len(historical) for session in historical)
    if average > 0:
        result.update(time_adjusted_rvol=total / average, rvol_status="available", rvol_reason=None)
    else:
        result["rvol_reason"] = "The historical equivalent-interval volume average is zero."
    return result
