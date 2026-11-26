import io
import json
from datetime import date, datetime, time, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import engine, marketdata
from app.datasource import DataError
from app.marketdata import AlpacaProvider, provider_analysis
from app.server import app


NOW = datetime(2026, 3, 9, 13, 48, tzinfo=timezone.utc)
MARKET = ZoneInfo("America/New_York")


def bar(stamp, volume=10, vwap=100):
    return {"t": stamp.isoformat(), "o": 100, "h": 120, "l": 90, "c": 105, "v": volume, "vw": vwap}


@pytest.fixture
def feed(monkeypatch):
    from app import research_sources
    monkeypatch.setattr(research_sources, "request_json", lambda *args: {"news": []})
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    days = [NOW.date() - timedelta(days=n) for n in range(100, -1, -1)]
    days = [day for day in days if day.weekday() < 5]
    calendar = [{"date": day.isoformat(), "open": "09:30", "close": "16:00"} for day in days]
    daily = [bar(datetime.combine(day, time.min, MARKET)) for day in days]
    minutes = []
    for day in days[-21:]:
        opens = datetime.combine(day, time(9, 30), MARKET)
        for i in range(3):
            live = day == days[-1]
            minutes.append(bar(opens + timedelta(minutes=i), 20 if live else 10, 100 + i * 10))
    calls = []

    def mocked_open(request, timeout):
        url = urlparse(request.full_url)
        params = parse_qs(url.query)
        calls.append((url.path, params))
        assert request.get_header("Apca-api-key-id") == "mock-key"
        assert timeout == 10
        if url.path == "/v2/calendar":
            body = calendar
        else:
            assert params["feed"] == ["sip"]
            assert params["adjustment"] == ["raw"]
            start = datetime.fromisoformat(params["start"][0])
            end = datetime.fromisoformat(params["end"][0])
            bars = daily if params["timeframe"] == ["1Day"] else minutes
            rows = [row for row in bars if start <= datetime.fromisoformat(row["t"]) <= end]
            if "page_token" in params:
                assert params["page_token"] == ["second"]
                body = {"bars": rows[1:], "next_page_token": None}
            else:
                body = {"bars": rows[:1], "next_page_token": "second" if len(rows) > 1 else None}
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(marketdata, "open_provider_url", mocked_open)
    monkeypatch.setenv("APCA_API_KEY_ID", "mock-key")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "mock-secret")
    monkeypatch.setenv("FINAGENTS_ALPACA_FEED", "sip")
    real_analysis = engine.provider_analysis
    monkeypatch.setattr(engine, "provider_analysis", lambda provider, symbol: real_analysis(provider, symbol, NOW))
    return daily, minutes, calendar, calls


def test_provider_api_paginates_and_uses_only_completed_bars(feed):
    daily, minutes, calendar, calls = feed
    # The open is an hour earlier in UTC after the DST transition.
    response = TestClient(app).get("/api/analyze/NVDA?mode=provider")
    assert response.status_code == 200, response.text
    report = response.json()
    meta = report["metadata"]
    assert meta["daily_session_date"] == "2026-03-06"
    assert meta["session_open_utc"] == "2026-03-09T13:30:00+00:00"
    assert meta["intraday_as_of_utc"] == "2026-03-09T13:32:00+00:00"
    assert not meta["stale"] and not meta["intraday_stale"]
    assert meta["validated_market_feed"] and not meta["executable_quote"]
    assert report["agents"]["news"]["status"] == "unavailable"
    metrics = report["agents"]["technical"]["metrics"]
    assert metrics["vwap_session"] == pytest.approx(105)
    assert metrics["time_adjusted_rvol"] == pytest.approx(2)
    assert metrics["vwap_status"] == metrics["rvol_status"] == "available"
    assert any("page_token" in params for _, params in calls)


def test_missing_current_minute_and_stale_daily(feed):
    daily, minutes, _, _ = feed
    del daily[-2]
    del minutes[-2]
    _, metadata, metrics = provider_analysis(marketdata.configured_provider(), "NVDA", NOW)
    assert metadata["stale"] and metadata["intraday_stale"]
    assert metrics["vwap_status"] == metrics["rvol_status"] == "unavailable"


def test_missing_historical_minute_blocks_only_rvol(feed):
    _, minutes, _, _ = feed
    del minutes[0]
    _, _, metrics = provider_analysis(marketdata.configured_provider(), "NVDA", NOW)
    assert metrics["vwap_status"] == "available"
    assert metrics["rvol_status"] == "unavailable"
    assert metrics["intraday_rvol_history_sessions"] == 19


def test_missing_minute_vwap_blocks_only_vwap(feed):
    _, minutes, _, _ = feed
    minutes[-2]["vw"] = None
    _, _, metrics = provider_analysis(marketdata.configured_provider(), "NVDA", NOW)
    assert metrics["vwap_status"] == "unavailable"
    assert metrics["rvol_status"] == "available"


def test_early_close_excludes_extended_hours(feed):
    _, minutes, calendar, _ = feed
    calendar[-1]["close"] = "09:32"
    minutes[-1]["v"] = 9999
    _, meta, metrics = provider_analysis(marketdata.configured_provider(), "NVDA", NOW + timedelta(hours=1))
    assert meta["session_close_utc"] == meta["intraday_as_of_utc"] == "2026-03-09T13:32:00+00:00"
    assert metrics["time_adjusted_rvol"] == pytest.approx(2)


@pytest.mark.parametrize("change", ["duplicate", "unordered", "gap", "invalid_ohlc", "zero", "naive"])
def test_invalid_daily_history_is_rejected(feed, change):
    daily, _, _, _ = feed
    if change == "duplicate":
        daily.insert(3, daily[2])
    elif change == "unordered":
        daily[2], daily[3] = daily[3], daily[2]
    elif change == "gap":
        del daily[3]
    elif change == "invalid_ohlc":
        daily[3]["h"] = 95
    elif change == "zero":
        daily[3]["l"] = 0
    else:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(AlpacaProvider, "_get", lambda *args: {"bars": [bar(datetime(2026, 3, 6))]})
            with pytest.raises(DataError):
                marketdata.configured_provider().historical_daily("NVDA", NOW - timedelta(days=7), NOW)
        return
    with pytest.raises(DataError):
        provider_analysis(marketdata.configured_provider(), "NVDA", NOW)


def test_unconfigured_provider_does_not_fall_back(monkeypatch):
    monkeypatch.delenv("APCA_API_KEY_ID", raising=False)
    monkeypatch.delenv("APCA_API_SECRET_KEY", raising=False)
    result = TestClient(app).get("/api/analyze/NVDA?mode=provider")
    assert result.status_code == 400
    assert "unconfigured" in result.json()["detail"]


def test_provider_reads_credentials_added_after_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "")
    monkeypatch.delenv("APCA_API_SECRET_KEY", raising=False)
    with pytest.raises(DataError, match="unconfigured"):
        marketdata.configured_provider()
    (tmp_path / ".env").write_text("APCA_API_KEY_ID=test-key\nAPCA_API_SECRET_KEY=test-secret\n")
    assert marketdata.configured_provider()._headers["APCA-API-KEY-ID"] == "test-key"


def test_provider_http_failure_does_not_leak_response(monkeypatch, feed):
    def denied(request, timeout):
        raise HTTPError(request.full_url, 403, "mock-secret", {}, None)

    monkeypatch.setattr(marketdata, "open_provider_url", denied)
    result = TestClient(app).get("/api/analyze/NVDA?mode=provider")
    assert result.status_code == 400
    assert "403" in result.json()["detail"]
    assert "mock-secret" not in result.text


def test_intraday_failure_preserves_provider_daily_report(monkeypatch, feed):
    original = marketdata.open_provider_url

    def unavailable(request, timeout):
        if parse_qs(urlparse(request.full_url).query).get("timeframe") == ["1Min"]:
            raise HTTPError(request.full_url, 429, "rate limit", {}, None)
        return original(request, timeout)

    monkeypatch.setattr(marketdata, "open_provider_url", unavailable)
    response = TestClient(app).get("/api/analyze/NVDA?mode=provider")
    assert response.status_code == 200
    report = response.json()
    assert report["metadata"]["mode"] == "provider"
    assert report["agents"]["technical"]["metrics"]["vwap_status"] == "unavailable"
    assert any("429" in warning for warning in report["warnings"])


def test_calendar_does_not_require_weekend_bars(feed):
    _, _, calendar, _ = feed
    assert date.fromisoformat(calendar[-2]["date"]).weekday() == 4
    saturday = datetime(2026, 3, 7, 15, tzinfo=timezone.utc)
    provider = marketdata.configured_provider()
    # The mocked calendar respects the requested end date for this weekend request.
    calendar.pop()
    _, metadata, _ = provider_analysis(provider, "NVDA", saturday)
    assert metadata["daily_session_date"] == "2026-03-06"
    assert not metadata["stale"]
