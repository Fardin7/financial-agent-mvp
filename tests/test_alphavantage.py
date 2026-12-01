"""Offline Alpha Vantage integration, cache, provenance and quota regression tests."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, date
import json
import sqlite3

from fastapi.testclient import TestClient
import httpx
import pytest

import app
from app import alphavantage as av, intelligence as intel, research_sources as sources
from app.ai_research import output, packet_for, prepare, check_finding
from app.llm import Citation, Finding
from app.server import app as api


NOW = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
START, END = date(2025, 10, 25), date(2027, 3, 29)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(av, "utcnow", lambda: NOW)
    monkeypatch.setattr(intel, "utcnow", lambda: NOW)
    monkeypatch.setattr(sources, "utcnow", lambda: NOW)
    monkeypatch.setenv("FINAGENTS_EARNINGS_PROVIDER", "alphavantage")
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "test-secret")
    monkeypatch.setattr(intel.edgar, "filings", lambda *args: sources.Batch())
    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected network access")
    monkeypatch.setattr(httpx, "get", unexpected)


def eps(**changes):
    return {"fiscalDateEnding": "2026-09-30", "reportedDate": "2026-11-04", "reportedEPS": "1.80",
            "estimatedEPS": "1.75", "surprise": "0.05", "surprisePercentage": "2.8571",
            "reportTime": "post-market", **changes}


def datasets(symbol="COHR"):
    return {
        "EARNINGS": {"symbol": symbol, "quarterlyEarnings": [eps(), eps(fiscalDateEnding="2026-06-30",
                         reportedDate="2026-08-12", reportedEPS="1.50")]},
        "INCOME_STATEMENT": {"symbol": symbol, "quarterlyReports": [
            {"fiscalDateEnding": "2026-09-30", "reportedCurrency": "USD", "totalRevenue": "1500000000",
             "netIncome": "-12000000"}]},
        "EARNINGS_ESTIMATES": {"symbol": symbol, "estimates": [
            {"date": "2026-09-30", "horizon": "historical fiscal quarter", "eps_estimate_average": "1.9",
             "revenue_estimate_average": "1400000000", "eps_estimate_analyst_count": "12.0",
             "revenue_estimate_analyst_count": "10"},
            {"date": "2026-12-31", "horizon": "next fiscal quarter", "eps_estimate_average": "2.0",
             "revenue_estimate_average": "1600000000", "eps_estimate_analyst_count": "12",
             "revenue_estimate_analyst_count": "10"}]},
    }


def mock_requests(monkeypatch, payloads=None):
    payloads = payloads or datasets()
    calls = []
    def get(url, headers, params):
        assert url == "https://www.alphavantage.co/query"
        assert params["apikey"] == "test-secret" and params["symbol"] == "COHR"
        calls.append(params["function"])
        return payloads[params["function"]]
    monkeypatch.setattr(av, "request_json", get)
    return calls


def test_local_configuration_and_environment_precedence(monkeypatch):
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY")
    app.LOCAL_ENV.write_text('ALPHAVANTAGE_API_KEY="local-test"\nFINAGENTS_EARNINGS_PROVIDER=alphavantage\n', encoding="utf-8")
    assert app.local_settings("ALPHAVANTAGE_API_KEY") == ("local-test",)
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "environment-test")
    assert app.local_settings("ALPHAVANTAGE_API_KEY") == ("environment-test",)
    assert isinstance(intel.configured_earnings(), av.AlphaVantageEarnings)
    monkeypatch.setenv("FINAGENTS_EARNINGS_PROVIDER", "massive")
    assert isinstance(intel.configured_earnings(), sources.MassiveEarnings)


def test_missing_key_and_bad_selection_keep_sec(monkeypatch):
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY")
    monkeypatch.setattr(intel.edgar, "filings", lambda *args: sources.Batch(records=[{"kind": "filing", "form": "10-Q"}]))
    report = intel.earnings_report("COHR")
    assert report["evidence"][0]["form"] == "10-Q"
    assert report["metrics"]["sources"][0]["status"] == "unconfigured"
    monkeypatch.setenv("FINAGENTS_EARNINGS_PROVIDER", "unknown")
    report = intel.earnings_report("COHR")
    assert report["metrics"]["sources"][0]["status"] == "invalid_configuration"
    assert report["evidence"][0]["form"] == "10-Q"


def test_research_api_maps_actuals_and_consensus_without_merging_snapshots(monkeypatch):
    calls = mock_requests(monkeypatch)
    response = TestClient(api).get("/api/research/COHR")
    assert response.status_code == 200
    report = response.json()["earnings"]
    assert calls == ["EARNINGS", "INCOME_STATEMENT", "EARNINGS_ESTIMATES"]
    assert report["score"] is None and report["status"] == "partial"
    rows = report["evidence"]
    first, second = [r for r in rows if r["kind"] == "earnings"]
    assert first["actual_eps"] == 1.8 and first["estimated_eps"] == 1.75
    assert first["eps_surprise_pct"] is None  # Method and currency are unspecified.
    assert first["provider_eps_surprise_pct"] == 2.8571
    assert first["fiscal_year"] is None and first["fiscal_period"] is None
    assert not first["conflicting"] and not second["conflicting"]  # Different period ends.
    assert first["estimated_revenue"] is None and first["revenue_surprise_pct"] is None
    statement, = [r for r in rows if r["kind"] == "income_statement"]
    assert statement["actual_revenue"] == 1_500_000_000 and statement["net_income"] == -12_000_000
    assert statement["currency"] == "USD" and statement["publication_date"] is None
    estimates = [r for r in rows if r["kind"] == "earnings_estimate"]
    assert estimates[0]["period_end"] == "2026-12-31" and estimates[0]["estimated_eps"] == 2.0
    assert estimates[0]["estimated_revenue"] == 1_600_000_000 and estimates[0]["eps_analyst_count"] == 12
    assert "date" not in estimates[0] and estimates[0]["estimate_as_of"] is None
    assert all(r["provider_id"] == "alphavantage" and r["retrieved_at"] == NOW.isoformat() for r in rows)
    assert "test-secret" not in response.text and "Massive" not in response.text
    assert any(s["status"] == "unsupported" and "Guidance" in s["provider"] for s in report["metrics"]["sources"])


def test_partial_endpoint_failure_preserves_successful_results(monkeypatch):
    payloads = datasets()
    payloads["INCOME_STATEMENT"] = {"Information": "This is a premium endpoint test-secret"}
    payloads["EARNINGS_ESTIMATES"] = {"Error Message": "Invalid symbol test-secret"}
    mock_requests(monkeypatch, payloads)
    report = intel.earnings_report("COHR")
    assert len(report["evidence"]) == 2
    assert report["metrics"]["sources"][1]["status"] == "access_denied"
    assert report["metrics"]["sources"][2]["status"] == "unavailable"
    assert "test-secret" not in str(report)


@pytest.mark.parametrize("change", [{"reportedEPS": "NaN"}, {"estimatedEPS": "Infinity"},
                                    {"reportedEPS": True}, {"reportedDate": "unknown"},
                                    {"fiscalDateEnding": "2026-12-31"}])
def test_invalid_financial_records_are_not_fabricated(monkeypatch, change):
    payloads = datasets()
    payloads["EARNINGS"]["quarterlyEarnings"] = [eps(**change)]
    mock_requests(monkeypatch, payloads)
    result = av.AlphaVantageEarnings().calendar("COHR", START, END)
    assert not result.records and any("invalid record" in w for w in result.warnings)


def test_missing_zero_negative_and_duplicate_values(monkeypatch):
    payloads = datasets()
    payloads["EARNINGS"]["quarterlyEarnings"] = [eps(reportedEPS="-0.2", estimatedEPS="0"),
                                                eps(reportedEPS="-0.2", estimatedEPS="0"),
                                                eps(fiscalDateEnding="2026-06-30", estimatedEPS="None")]
    mock_requests(monkeypatch, payloads)
    rows = av.AlphaVantageEarnings().calendar("COHR", START, END).records
    assert len(rows) == 2
    assert rows[0]["actual_eps"] == -0.2 and rows[0]["estimated_eps"] == 0
    assert rows[1]["estimated_eps"] is None


def test_conflicting_and_old_records_are_flagged(monkeypatch):
    payloads = datasets()
    payloads["EARNINGS"]["quarterlyEarnings"] = [eps(), eps(reportedEPS="9"),
                                                eps(fiscalDateEnding="2025-12-31", reportedDate="2026-02-01")]
    mock_requests(monkeypatch, payloads)
    report = intel.earnings_report("COHR")
    rows = [r for r in report["evidence"] if r["kind"] == "earnings"]
    assert rows[0]["conflicting"] and rows[1]["conflicting"] and rows[2]["stale"]
    assert rows[0]["eps_surprise_pct"] is None


@pytest.mark.parametrize("payload", [{"symbol": "OTHER", "quarterlyEarnings": []},
                                      {"symbol": "COHR", "quarterlyEarnings": {}}, {"symbol": "COHR"}])
def test_wrong_symbol_and_schema_fail_closed(monkeypatch, payload):
    payloads = datasets()
    payloads["EARNINGS"] = payload
    mock_requests(monkeypatch, payloads)
    result = intel.earnings_report("COHR")
    assert result["metrics"]["sources"][0]["status"] == "invalid_data"
    assert not any(r["kind"] == "earnings" for r in result["evidence"])


def test_cache_survives_connections_and_preserves_original_timestamp(monkeypatch):
    calls = mock_requests(monkeypatch)
    first = av.fetch("EARNINGS", "COHR")
    monkeypatch.setattr(av, "utcnow", lambda: datetime(2026, 11, 29, 13, tzinfo=timezone.utc))
    cached = av.fetch("EARNINGS", "COHR")
    assert len(calls) == 1 and first[:2] == cached[:2] and cached[2] is True
    rows, _ = sources.collect("Alpha Vantage Earnings", lambda: av.AlphaVantageEarnings().calendar("COHR", START, END))
    assert rows[0]["retrieved_at"] == NOW.isoformat() and rows[0]["cached"] is True
    assert "test-secret" not in av.CACHE_DB.read_bytes().decode("utf-8", errors="ignore")


def test_cache_expiry_and_parallel_cache_misses(monkeypatch):
    calls = mock_requests(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(av, "time", lambda: clock[0])
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: av.fetch("EARNINGS", "COHR"), range(2)))
    assert len(calls) == 1
    clock[0] += av.CACHE_SECONDS + 1
    av.fetch("EARNINGS", "COHR")
    assert len(calls) == 2


def test_global_rate_limit_pause_uses_cache_but_stops_new_requests(monkeypatch):
    payloads = datasets()
    payloads["INCOME_STATEMENT"] = {"Information": "Standard limit is 25 requests per day test-secret"}
    calls = mock_requests(monkeypatch, payloads)
    report = intel.earnings_report("COHR")
    assert calls == ["EARNINGS", "INCOME_STATEMENT"]
    assert report["metrics"]["sources"][1]["status"] == "rate_limited"
    assert report["metrics"]["sources"][2]["status"] == "rate_limited"
    assert len(report["evidence"]) == 2
    assert av.fetch("EARNINGS", "COHR")[2] is True
    assert "test-secret" not in str(report)


def test_local_daily_budget_and_request_spacing(monkeypatch):
    calls = mock_requests(monkeypatch)
    monkeypatch.setattr(av, "time", lambda: 1000.0)
    monkeypatch.setattr(av, "REQUEST_SPACING", 12)
    waits = []
    monkeypatch.setattr(av, "sleep", waits.append)
    av.fetch("EARNINGS", "COHR")
    av.fetch("INCOME_STATEMENT", "COHR")
    assert waits == [12]
    with sqlite3.connect(av.CACHE_DB) as db:
        db.execute("UPDATE quota SET calls=25")
    with pytest.raises(sources.SourceError, match="daily allowance"):
        av.fetch("EARNINGS_ESTIMATES", "COHR")
    assert len(calls) == 2


@pytest.mark.parametrize("code,expected", [(401,"access_denied"), (429,"rate_limited"), (503,"unavailable")])
def test_http_failures_are_sanitized_and_cached(monkeypatch, code, expected):
    calls = []
    def get(*args, **kwargs):
        calls.append(1)
        return httpx.Response(code, text="private body test-secret")
    monkeypatch.setattr(httpx, "get", get)
    for _ in range(2):
        with pytest.raises(sources.SourceError) as raised:
            av.fetch("EARNINGS", "COHR")
        assert raised.value.status == expected and "test-secret" not in str(raised.value)
    assert len(calls) == 1


def test_ai_source_filter_and_compatible_context(monkeypatch):
    mock_requests(monkeypatch)
    report = {"symbol": "COHR", "metadata": {"mode": "provider"},
              "agents": {"earnings": intel.earnings_report("COHR")}}
    originals = prepare(report)
    run = output("earnings_ai", "COHR")
    monkeypatch.setenv("FINAGENTS_LLM_LICENSED_SOURCES", "massive")
    assert packet_for("earnings_ai", report, originals, run) == {}
    monkeypatch.setenv("FINAGENTS_LLM_LICENSED_SOURCES", "alphavantage")
    packet = packet_for("earnings_ai", report, originals, run)
    ref = next(ref for ref, row in packet.items() if row["kind"] == "earnings_estimate")
    assert "comparison_note" in packet[ref] and "period_end" in packet[ref]
    finding = Finding(interpretation="The estimate remains uncertain.", scope="company", direction="uncertain",
                      confidence="low", citations=[Citation(ref=ref, field="estimated_eps", value="2.0")])
    assert check_finding(finding, packet, originals, "provider", NOW.date()) is None
    del packet[ref]["comparison_note"]
    assert check_finding(finding, packet, originals, "provider", NOW.date()) == "missing_comparison_context"
