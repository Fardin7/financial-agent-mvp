import pytest

import app


@pytest.fixture(autouse=True)
def isolate_alpaca_file(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "LOCAL_ENV", tmp_path / ".env")
    from app import alphavantage
    monkeypatch.setattr(alphavantage, "CACHE_DB", tmp_path / "research-cache.sqlite3")
    monkeypatch.setattr(alphavantage, "REQUEST_SPACING", 0)
    from app.msmi import store as msmi_store
    monkeypatch.setattr(msmi_store, "DB_PATH", tmp_path / "msmi.sqlite3")
    from app import company_news
    from app.research_sources import SourceError
    monkeypatch.setattr(company_news, "_cache", {})
    def offline_listing(url):
        raise SourceError("unavailable", "Official newsroom is mocked offline in this test.")
    monkeypatch.setattr(company_news, "fetch_listing", offline_listing)
    for name in ("ALPHAVANTAGE_API_KEY", "FINAGENTS_EARNINGS_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
