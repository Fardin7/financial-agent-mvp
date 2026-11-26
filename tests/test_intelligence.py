from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app import edgar as sec_module
from app import intelligence as intel
from app import research_sources as sources
from app.agents import EarningsAgent, NewsAgent
from app.edgar import Edgar, parse_filings
from app.server import app


NOW = datetime(2026, 3, 10, 17, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for name in ("SEC_USER_AGENT", "MASSIVE_API_KEY", "APCA_API_KEY_ID", "APCA_API_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sources, "utcnow", lambda: NOW)
    monkeypatch.setattr(intel, "utcnow", lambda: NOW)
    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected network request")
    monkeypatch.setattr(httpx, "get", unexpected)


def article(title="Company update", url="https://example.org/company", **extra):
    return {"id": 1, "headline": title, "url": url, "created_at": "2026-03-09T17:00:00Z",
            "symbols": ["NVDA"], "source": "Fixture publisher", **extra}


def test_news_filter_pagination_syndication_attribution(monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "fixture")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "fixture")
    def fetch(url, headers, params):
        assert params["symbols"] == "NVDA" and params["include_content"] == "false"
        if "page_token" not in params:
            return {"news": [article()], "next_page_token": "second"}
        return {"news": [article("Company update!", "https://other.example/story", id=2),
                         article("Different title", "https://example.org/company?utm_source=a", id=3),
                         article(created_at="2026-01-01T00:00:00Z"), article(symbols=["MU"]),
                         article(url="javascript:invalid")]}
    monkeypatch.setattr(sources, "request_json", fetch)
    result = intel.news_report("NVDA", date(2026, 3, 8), NOW.date())
    assert result["status"] == "partial"
    row, = result["evidence"]
    assert row["title"] == "Company update" and row["source_url"] == "https://example.org/company"
    assert row["source_name"] == "Fixture publisher" and row["retrieved_at"] == NOW.isoformat()
    assert row["published_at"] == "2026-03-09T17:00:00+00:00"
    assert result["score"] is None


def filing_columns():
    return {"form": ["8-K", "10-Q", "10-K", "4"], "filingDate": ["2026-03-01"]*4,
            "reportDate": ["2025-12-31"]*4, "acceptanceDateTime": ["2026-03-01T15:00:00Z"]*4,
            "items": ["2.02,9.01", "", "", ""], "primaryDocument": ["filing.htm"]*4,
            "accessionNumber": [f"0000000001-26-{i:06d}" for i in range(4)]}


def test_sec_forms_disclosure_and_link():
    rows = parse_filings(filing_columns(), 1, "NVDA", NOW.date()).records
    assert [r["form"] for r in rows] == ["8-K", "10-Q", "10-K"]
    assert rows[0]["results_disclosure"] and rows[0]["report_date"] == "2025-12-31"
    assert rows[0]["source_url"] == "https://www.sec.gov/Archives/edgar/data/1/000000000126000000/filing.htm"


def test_edgar_caches_directory_and_backs_off(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Integration tests tests@example.org")
    calls = []
    def fetch(url, headers):
        assert headers["User-Agent"].endswith("tests@example.org")
        calls.append(url)
        if url.endswith("company_tickers.json"):
            return {"0": {"ticker": "NVDA", "cik_str": 1}}
        if len(calls) == 2:
            return {"cik": "1", "filings": {"recent": filing_columns()}}
        raise sources.SourceError("rate_limited", "Limit reached")
    monkeypatch.setattr(sec_module, "request_json", fetch)
    client = Edgar()
    assert len(client.filings("NVDA", NOW.date()).records) == 3
    for _ in range(2):
        with pytest.raises(sources.SourceError, match="Limit|paused"):
            client.filings("NVDA", NOW.date())
    assert len(calls) == 3


def event(**extra):
    return {"ticker": "NVDA", "date": "2026-03-01", "time": "16:15:00", "date_status": "confirmed",
            "fiscal_year": 2026, "fiscal_period": "Q1", "currency": "USD", "eps_method": "adj",
            "revenue_method": "gaap", "actual_eps": -1, "estimated_eps": -2, "previous_eps": -3,
            "actual_revenue": 90, "estimated_revenue": 100, **extra}


def earnings(monkeypatch, rows):
    monkeypatch.setenv("MASSIVE_API_KEY", "fixture")
    def fetch(url, headers, params):
        assert headers["Authorization"] == "Bearer fixture" and params["ticker"] == "NVDA"
        return {"status": "OK", "results": rows if url.endswith("earnings") else [
            event(min_eps_guidance=2.0, max_eps_guidance=3.0, release_type="official")]}
    monkeypatch.setattr(sources, "request_json", fetch)
    return EarningsAgent().run("NVDA", "provider", []).to_dict()


def test_earnings_guidance_prior_and_upcoming(monkeypatch):
    report = earnings(monkeypatch, [event(), event(date="2026-04-20", date_status="projected",
                      fiscal_period="Q2", actual_eps=None, actual_revenue=None)])
    upcoming, result, guidance = report["evidence"]
    assert upcoming["date_status"] == "projected" and upcoming["eps_surprise_pct"] is None
    assert result["previous_eps"] == -3 and result["eps_surprise_pct"] == 50
    assert result["revenue_surprise_pct"] == -10 and result["assessment"] == "mixed_evidence"
    assert guidance["kind"] == "guidance" and guidance["min_eps_guidance"] == 2
    assert report["score"] is None and report["status"] == "partial"


@pytest.mark.parametrize("changes", [{"estimated_eps": None}, {"estimated_eps": 0}, {"currency": None},
                                     {"fiscal_year": None}, {"eps_method": None}, {"eps_method": "unknown"}])
def test_comparison_requires_compatible_values(monkeypatch, changes):
    result = earnings(monkeypatch, [event(**changes)])["evidence"][0]
    assert result["eps_surprise_pct"] is None


def test_conflicting_and_old_information(monkeypatch):
    report = earnings(monkeypatch, [event(), event(actual_eps=6)])
    assert all(r["eps_surprise_pct"] is None for r in report["evidence"] if r["kind"] == "earnings")
    assert any("Conflicting" in reason for reason in report["reasons"])
    report = earnings(monkeypatch, [event(date=str(NOW.date()-timedelta(days=121)))])
    assert report["metrics"]["assessment"] == "insufficient_evidence"
    assert report["evidence"][0]["stale"]


@pytest.mark.parametrize("code,status", [(403,"access_denied"), (429,"rate_limited"), (503,"unavailable")])
def test_news_http_error_is_explicit(monkeypatch, code, status):
    monkeypatch.setenv("APCA_API_KEY_ID", "fixture")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "fixture")
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(code, text="private upstream body"))
    result = NewsAgent().run("NVDA", "provider", []).to_dict()
    assert not result["evidence"] and result["metrics"]["sources"][0]["status"] == status
    assert "private upstream body" not in str(result)


def test_independent_api_has_no_market_credential_dependency():
    client = TestClient(app)
    result = client.get("/api/research/NVDA").json()
    assert result["earnings"]["score"] is None
    assert all(s["status"] == "unconfigured" for s in result["earnings"]["metrics"]["sources"])
    assert result["news"]["evidence"] == []
    assert client.get("/api/research/NVDA?start=2026-03-09&end=2026-03-08").status_code == 400


def test_api_preserves_sec_evidence_when_consensus_is_unavailable(monkeypatch):
    monkeypatch.setattr(intel.edgar, "filings", lambda symbol, today: parse_filings(filing_columns(), 1, symbol, today))
    report = TestClient(app).get("/api/research/NVDA").json()["earnings"]
    assert report["status"] == "partial" and report["score"] is None
    assert {record["kind"] for record in report["evidence"]} == {"filing"}
    assert all(record["retrieved_at"] == NOW.isoformat() for record in report["evidence"])
    assert any("consensus is unavailable" in reason for reason in report["reasons"])
