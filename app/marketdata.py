"""Read-only market data adapters and exchange-session validation."""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from .datasource import DataError, normalize_symbol, parse_ohlcv
from .indicators import intraday_metrics

MINUTE = timedelta(minutes=1)
RVOL_SESSIONS = 20
ALPACA_BARS = "https://data.alpaca.markets/v2/stocks"
ALPACA_CALENDAR = "https://paper-api.alpaca.markets/v2/calendar"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Credential headers must stay on the original endpoint.
        return None


open_provider_url = build_opener(_NoRedirect()).open

@dataclass(frozen=True)
class Session:
    day: date
    opens: datetime
    closes: datetime


@dataclass(frozen=True)
class Candle:
    starts: datetime
    values: dict[str, float]
    vwap: float | None


class MarketDataProvider(Protocol):
    name: str
    feed: str
    delay: timedelta

    def sessions(self, start: date, end: date) -> list[Session]: ...

    def historical_daily(self, symbol: str, start: datetime, end: datetime) -> list[Candle]: ...

    def historical_intraday(self, symbol: str, start: datetime, end: datetime) -> list[Candle]: ...


class AlpacaProvider:
    name = "Alpaca"
    # Use a conservative lag for both feeds to accommodate delayed SIP and bar updates.
    delay = timedelta(minutes=16)

    def __init__(self, key: str, secret: str, feed: str = "sip"):
        if not key or not secret:
            raise DataError("Provider mode is unconfigured. Set APCA_API_KEY_ID and APCA_API_SECRET_KEY.")
        if feed not in {"sip", "iex"}:
            raise DataError("FINAGENTS_ALPACA_FEED must be sip or iex.")
        self.feed = feed
        self._headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}

    def _get(self, url: str, params: dict):
        request = Request(f"{url}?{urlencode(params)}", headers=self._headers)
        try:
            with open_provider_url(request, timeout=10) as response:
                return json.load(response)
        except HTTPError as exc:
            raise DataError(f"Alpaca request failed (HTTP {exc.code}). Check credentials, feed access or rate limits.") from None
        except (URLError, OSError, ValueError):
            raise DataError("Alpaca request failed or returned invalid JSON.") from None

    def sessions(self, start: date, end: date) -> list[Session]:
        raw = self._get(ALPACA_CALENDAR, {"start": start.isoformat(), "end": end.isoformat()})
        market = ZoneInfo("America/New_York")
        sessions = []
        try:
            if not isinstance(raw, list):
                raise ValueError
            for row in raw:
                day = date.fromisoformat(row["date"])
                opens = datetime.combine(day, time.fromisoformat(row["open"]), market)
                closes = datetime.combine(day, time.fromisoformat(row["close"]), market)
                if not (start <= day <= end and opens < closes) or (sessions and day <= sessions[-1].day):
                    raise ValueError
                sessions.append(Session(day, opens, closes))
        except (KeyError, TypeError, ValueError):
            raise DataError("Alpaca returned an invalid market calendar.") from None
        return sessions

    def _bars(self, symbol: str, start: datetime, end: datetime, timeframe: str) -> list[Candle]:
        url = f"{ALPACA_BARS}/{quote(normalize_symbol(symbol), safe='')}/bars"
        params = {
            "timeframe": timeframe, "start": start.isoformat(), "end": end.isoformat(),
            "feed": self.feed, "adjustment": "raw", "sort": "asc", "limit": 10000,
        }
        bars = []
        tokens = set()
        try:
            for _ in range(10):
                page = self._get(url, params)
                rows = page["bars"]
                if rows is None:
                    rows = []
                if not isinstance(rows, list):
                    raise ValueError
                for row in rows:
                    stamp = datetime.fromisoformat(row["t"])
                    if stamp.utcoffset() is None or not start <= stamp <= end or (bars and stamp <= bars[-1].starts):
                        raise ValueError
                    values = parse_ohlcv(dict(zip(("open", "high", "low", "close", "volume"),
                                                  (row[key] for key in ("o", "h", "l", "c", "v")))))
                    vwap = row.get("vw")
                    if type(vwap) not in (int, float) or not math.isfinite(vwap) or vwap <= 0:
                        vwap = None
                    bars.append(Candle(stamp.astimezone(timezone.utc), values, vwap))
                token = page.get("next_page_token")
                if token is None:
                    return bars
                if not isinstance(token, str) or not token or token in tokens:
                    raise ValueError
                tokens.add(token)
                params["page_token"] = token
        except DataError:
            raise
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            raise DataError("Alpaca returned invalid, unordered or duplicate bars.") from None
        raise DataError("Alpaca bar history exceeded the pagination limit.")

    def historical_daily(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        return self._bars(symbol, start, end, "1Day")

    def historical_intraday(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        return self._bars(symbol, start, end, "1Min")


def configured_provider() -> MarketDataProvider:
    return AlpacaProvider(
        os.getenv("APCA_API_KEY_ID", "").strip(),
        os.getenv("APCA_API_SECRET_KEY", "").strip(),
        os.getenv("FINAGENTS_ALPACA_FEED", "sip").strip().lower(),
    )


def _session_minutes(candles: list[Candle], session: Session, count: int) -> list[Candle] | None:
    end = session.opens + count * MINUTE
    prefix = [bar for bar in candles if session.opens <= bar.starts < end]
    if len(prefix) != count or any(bar.starts != session.opens + index * MINUTE
                                   for index, bar in enumerate(prefix)):
        return None
    return prefix


def _intraday(provider: MarketDataProvider, symbol: str, sessions: list[Session],
              cutoff: datetime) -> tuple[dict, dict]:
    current = sessions[-1]
    end = min(current.closes, cutoff.replace(second=0, microsecond=0))
    count = (end - current.opens) // MINUTE
    eligible = [session for session in sessions[:-1]
                if session.closes - session.opens >= count * MINUTE][-RVOL_SESSIONS:]
    first = eligible[0] if eligible else current
    metadata = {
        "session_date": current.day.isoformat(),
        "session_open_utc": current.opens.astimezone(timezone.utc).isoformat(),
        "session_close_utc": current.closes.astimezone(timezone.utc).isoformat(),
        "intraday_as_of_utc": None,
        "expected_intraday_as_of_utc": end.astimezone(timezone.utc).isoformat(),
        "intraday_stale": None,
    }
    try:
        candles = provider.historical_intraday(symbol, first.opens, end)
    except DataError as exc:
        return intraday_metrics(None, [], str(exc)), metadata
    # Bars outside the regular session and bars crossing the analysis cutoff are excluded.
    regular = [bar for bar in candles if current.opens <= bar.starts and bar.starts + MINUTE <= end]
    if regular:
        actual = regular[-1].starts + MINUTE
        metadata["intraday_as_of_utc"] = actual.astimezone(timezone.utc).isoformat()
    metadata["intraday_stale"] = not regular or regular[-1].starts + MINUTE < end
    prefix = _session_minutes(regular, current, count)
    history = [_session_minutes(candles, session, count) for session in eligible]
    complete = [sample for sample in history if sample is not None]
    return intraday_metrics(prefix, complete, required_sessions=RVOL_SESSIONS), metadata


def provider_analysis(provider: MarketDataProvider, symbol: str,
                      now: datetime | None = None) -> tuple[list[dict], dict, dict]:
    """Return latest completed daily history and separate regular-session metrics."""
    now = now or datetime.now(timezone.utc)
    cutoff = now.astimezone(timezone.utc) - provider.delay
    market = ZoneInfo("America/New_York")
    today = now.astimezone(market).date()
    start = today - timedelta(days=400)
    sessions = provider.sessions(start, today)
    # Alpaca daily aggregates can include extended hours. Use only finished New York dates.
    daily_sessions = {session.day: session for session in sessions
                      if session.day < cutoff.astimezone(market).date()}
    if not daily_sessions:
        raise DataError("Provider calendar has no completed daily sessions.")
    expected = next(reversed(daily_sessions))
    candles = provider.historical_daily(symbol, datetime.combine(start, time.min, market), cutoff)
    bars = []
    days = []
    for candle in candles:
        local_start = candle.starts.astimezone(market)
        day = local_start.date()
        if local_start.time() != time.min or day not in daily_sessions:
            if local_start.time() == time.min and day == cutoff.astimezone(market).date() and any(
                session.day == day for session in sessions
            ):
                continue
            raise DataError("Alpaca returned a daily bar outside a known trading date.")
        days.append(day)
        complete_at = datetime.combine(day + timedelta(days=1), time.min, market)
        bars.append({"timestamp": complete_at.astimezone(timezone.utc).isoformat(), **candle.values})
    if not bars:
        raise DataError("Alpaca returned no completed daily bars for this symbol.")
    if days != [day for day in daily_sessions if days[0] <= day <= days[-1]]:
        raise DataError("Alpaca daily history has missing trading-session bars.")
    available = [session for session in sessions if session.opens + MINUTE <= cutoff]
    metrics, session_metadata = _intraday(provider, symbol, available, cutoff)
    last = datetime.fromisoformat(bars[-1]["timestamp"])
    metadata = {
        "symbol": symbol, "mode": "provider", "provenance": "PROVIDER-SOURCED / HISTORICAL",
        "source_name": provider.name, "source_url": "https://docs.alpaca.markets/us/reference/stockbarsingle-1",
        "provider_id": provider.name.lower(), "feed": provider.feed,
        "as_of_utc": last.isoformat(), "as_of_berlin": last.astimezone(ZoneInfo("Europe/Berlin")).isoformat(),
        "retrieved_at_utc": now.astimezone(timezone.utc).isoformat(),
        "daily_session_date": days[-1].isoformat(), "expected_daily_session_date": expected.isoformat(),
        "stale": days[-1] < expected, "validated_market_feed": True,
        "granularity": "completed provider daily aggregates (1d)",
        "publication_lag_minutes": provider.delay // MINUTE, "executable_quote": False,
        **session_metadata,
    }
    return bars, metadata, metrics
