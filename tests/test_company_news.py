"""Official sources stay usable without Alpaca credentials or any LLM requests."""
from datetime import date, datetime, timezone
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app import company_news as cn, intelligence as intel, research_sources as sources
from app.ai_research import output, packet_for, prepare, check_finding
from app.llm import Citation, Finding

NOW = datetime(2026, 11, 30, 20, tzinfo=timezone.utc)
START, END = date(2026, 9, 2), NOW.date()
FETCH_LISTING = cn.fetch_listing


def rss(title="Company update", url="https://nvidianews.nvidia.com/news/update", day="Mon, 30 Nov 2026 17:00:00 GMT"):
    return f"<rss><channel><item><title>{title}</title><link>{url}</link><pubDate>{day}</pubDate><description>Do not send full article content.</description></item></channel></rss>"


HTML = '''<ul><li class="events-press-item other"><p class="events-eyebrow">November 18, 2026</p>
<h3><a href="https://ir.coherent.com/news-releases/news-release-details/update">Company &amp; partners update</a></h3></li></ul>'''


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    for module in (cn, intel, sources):
        monkeypatch.setattr(module, "utcnow", lambda: NOW)


def test_rss_timezone_metadata_only_and_missing_timezone():
    row, = cn.parse_listing("NVDA", rss(day="Mon, 30 Nov 2026 12:00:00 -0500")).records
    assert row["published_at"] == "2026-11-30T17:00:00+00:00"
    assert row["provider_id"] == "company_website" and row["company_issued"]
    assert "description" not in row and "content" not in row
    batch = cn.parse_listing("NVDA", rss(day="Mon, 30 Nov 2026 12:00:00"))
    assert not batch.records and batch.warnings


def test_coherent_preserves_date_precision():
    row, = cn.parse_listing("COHR", HTML).records
    assert row["title"] == "Company & partners update"
    assert row["published_at"] is None and row["published_date"] == "2026-11-18"
    assert row["date_precision"] == "day"
    assert row["listing_url"] == cn.SITES["COHR"][1]


def test_official_nvidia_blog_links_from_newsroom_feed_are_accepted():
    row, = cn.parse_listing("NVDA", rss(url="https://blogs.nvidia.com/blog/company-news/")).records
    assert row["source_url"].startswith("https://blogs.nvidia.com/")


@pytest.mark.parametrize("url", ["https://evil.example/x", "javascript:alert(1)",
                                  "https://nvidianews.nvidia.com@evil.example/x", "https://nvidianews.nvidia.com:8443/x"])
def test_external_or_unsafe_links_rejected(url):
    result = cn.parse_listing("NVDA", rss(url=url))
    assert result.records == [] and result.warnings


@pytest.mark.parametrize("payload", ["<html>blocked</html>", "<rss>", '<!DOCTYPE rss [<!ENTITY x "a">]><rss/>'])
def test_format_change_and_unsafe_xml_explicit(payload):
    with pytest.raises(sources.SourceError) as caught:
        cn.parse_listing("NVDA", payload)
    assert caught.value.status == "invalid_data"


def test_future_dates_and_duplicates():
    assert not cn.parse_listing("NVDA", rss(day="Tue, 01 Dec 2026 12:00:00 GMT")).records
    item = rss().split("<channel>")[1].split("</channel>")[0]
    assert len(cn.parse_listing("NVDA", f"<rss><channel>{item}{item}</channel></rss>").records) == 1


def test_cache_filter_copy_and_expiry(monkeypatch):
    calls = []
    monkeypatch.setattr(cn, "fetch_listing", lambda url: calls.append(url) or HTML)
    clock = [0]
    monkeypatch.setattr(cn, "monotonic", lambda: clock[0])
    provider = cn.OfficialCompanyNews()
    first = provider.articles("COHR", START, END).records[0]
    first["title"] = "mutated"
    second = provider.articles("COHR", START, END).records[0]
    assert second["title"] != "mutated" and second["cached"]
    assert second["retrieved_at"] == first["retrieved_at"]
    assert provider.articles("COHR", date(2026, 11, 24), END).records == []
    assert len(calls) == 1
    clock[0] = cn.CACHE_SECONDS + 1
    assert not provider.articles("COHR", START, END).records[0]["cached"]
    assert len(calls) == 2


def test_concurrent_requests_fetch_once(monkeypatch):
    calls = []
    monkeypatch.setattr(cn, "fetch_listing", lambda url: calls.append(url) or rss())
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: cn.OfficialCompanyNews().articles("NVDA", START, END), range(4)))
    assert len(calls) == 1 and all(r.records for r in results)


def test_failure_backoff_and_unsupported(monkeypatch):
    calls = []
    def fail(url):
        calls.append(url)
        raise sources.SourceError("rate_limited", "Try later")
    monkeypatch.setattr(cn, "fetch_listing", fail)
    for _ in range(2):
        with pytest.raises(sources.SourceError, match="Try later"):
            cn.OfficialCompanyNews().articles("NVDA", START, END)
    assert len(calls) == 1
    with pytest.raises(sources.SourceError) as caught:
        cn.OfficialCompanyNews().articles("UNKNOWN", START, END)
    assert caught.value.status == "unsupported" and len(calls) == 1


class FailedMedia:
    def articles(self, *args):
        raise sources.SourceError("rate_limited", "Alpaca request limit reached")


def test_company_source_survives_alpaca_failure_and_respects_explicit_dates(monkeypatch):
    monkeypatch.setattr(cn, "fetch_listing", lambda url: HTML)
    report = intel.news_report("COHR", provider=FailedMedia())
    assert report["status"] == "partial" and report["score"] is None
    assert report["metrics"]["official_start"] == "2026-09-02"
    assert report["metrics"]["start"] == "2026-11-24"
    assert len(report["evidence"]) == 1
    assert report["metrics"]["sources"][0]["status"] == "rate_limited"
    assert report["metrics"]["sources"][1]["status"] == "available"
    assert not intel.news_report("COHR", date(2026, 11, 24), END, FailedMedia())["evidence"]


def test_media_survives_official_failure_and_cross_source_dedup(monkeypatch):
    class Media:
        def articles(self, *args):
            return sources.Batch(records=[{"kind": "article", "title": "Company update",
                "source_url": "https://other.example/story", "published_at": "2026-11-30T17:00:00Z"}])
    report = intel.news_report("NVDA", provider=Media())
    assert len(report["evidence"]) == 1 and report["status"] == "partial"
    cn._cache.clear()
    monkeypatch.setattr(cn, "fetch_listing", lambda url: rss())
    report = intel.news_report("NVDA", provider=Media())
    assert len(report["evidence"]) == 1
    assert report["evidence"][0]["kind"] == "company_announcement"


def test_research_api_returns_company_news_without_alpaca_or_openai_keys(monkeypatch):
    from fastapi.testclient import TestClient
    from app import server
    for key in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(cn, "fetch_listing", lambda url: HTML)
    monkeypatch.setattr(server, "earnings_report", lambda ticker: intel.source_result([], []))
    response = TestClient(server.app).get("/api/research/COHR")
    assert response.status_code == 200
    news = response.json()["news"]
    assert news["metrics"]["sources"][0]["status"] == "unconfigured"
    assert news["evidence"][0]["source_name"] == "Coherent Newsroom"
    assert news["evidence"][0]["published_at"] is None


def test_official_metadata_available_to_ai_without_alpaca_sharing(monkeypatch):
    monkeypatch.delenv("FINAGENTS_LLM_LICENSED_SOURCES", raising=False)
    monkeypatch.setattr(cn, "fetch_listing", lambda url: HTML)
    report = {"symbol": "COHR", "metadata": {"mode": "provider"},
              "agents": {"news": intel.news_report("COHR", provider=FailedMedia())}}
    records = prepare(report)
    run = output("news_ai", "COHR")
    packet = packet_for("news_ai", report, records, run)
    assert packet["news-1"]["company_issued"]
    assert packet["news-1"]["published_date"] == "2026-11-18"
    assert "source_url" not in packet["news-1"]
    finding = Finding(interpretation="A company announcement warrants further investigation.", direction="uncertain",
                      scope="company", confidence="low", citations=[Citation(ref="news-1", field="title",
                      value=records["news-1"]["title"])])
    assert check_finding(finding, packet, records, "provider", END) is None
    packet["news-1"]["published_date"] = "2026-09-01"
    assert check_finding(finding, packet, records, "provider", END) == "stale_or_future_evidence"


@pytest.mark.parametrize("code,status", [(403, "access_denied"), (429, "rate_limited"),
                                         (503, "unavailable"), (302, "unavailable")])
def test_http_errors_no_redirects_or_credentials(monkeypatch, code, status):
    def handle(request):
        assert not any("key" in h.lower() or "authorization" in h.lower() for h in request.headers)
        return httpx.Response(code, headers={"Location": "https://untrusted.example"}, text="private diagnostic")
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        monkeypatch.setattr(cn.httpx, "stream", client.stream)
        with pytest.raises(sources.SourceError) as caught:
            FETCH_LISTING(cn.SITES["NVDA"][1])
    assert caught.value.status == status and "private diagnostic" not in str(caught.value)


def test_size_bound_and_timeout(monkeypatch):
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="x" * 101))) as client:
        monkeypatch.setattr(cn, "MAX_BYTES", 100)
        monkeypatch.setattr(cn.httpx, "stream", client.stream)
        with pytest.raises(sources.SourceError, match="size or time"):
            FETCH_LISTING(cn.SITES["NVDA"][1])
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("sensitive response text")
    monkeypatch.setattr(cn.httpx, "stream", timeout)
    with pytest.raises(sources.SourceError, match="connection or text decoding"):
        FETCH_LISTING(cn.SITES["NVDA"][1])
