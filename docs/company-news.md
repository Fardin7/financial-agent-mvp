# Official company news

Provider-mode news now checks official company announcements alongside Alpaca. Each source runs independently; an Alpaca news failure does not discard official announcements, and an unavailable company website does not discard Alpaca results. This does not replace the market-price provider or earnings-consensus adapter.

## Use

1. Restart the local server after updating the code.
2. Select **Provider** and **NVDA** or **COHR**, then run analysis.
3. In the company-news panel, inspect the separate media-news and official-announcements sections, dates, source links and source statuses.
4. Leave AI analysis unchecked to retrieve news without any OpenAI request. If enabled, available official headline metadata can be sent to the configured model; OpenAI still needs its own working credentials and quota.

For news without market-price retrieval, use the existing `GET /api/research/COHR` endpoint. The full Provider analysis still depends on valid market data. Demo and Imported continue using their existing local data and do not contact company websites.

## Registered sources

| Symbol | Listing | Coverage |
|---|---|---|
| NVDA | [NVIDIA Newsroom RSS](https://nvidianews.nvidia.com/rss.xml) | Public RSS headlines, links and timezone-aware publication timestamps. The official feed also links to NVIDIA's own blog. |
| COHR | [Coherent press releases](https://www.coherent.com/company/newsroom/press-releases) | Dated headline listing with links to the official investor-relations releases. It supplies dates only; publication times and timezones are left unknown. |

Only these two symbols currently have registered official readers. Other symbols retain Alpaca coverage and report the official source as `unsupported`; no domain or article is guessed. Coherent's investor RSS endpoint denied access during inspection; the implementation reads the accessible company listing, without bypassing restrictions or fetching the linked article bodies.

## Scope, dates and provenance

- Default scope: seven calendar days of Alpaca media news, plus up to 20 official announcements from the last 90 calendar days, shown separately with each window. Explicit `start`/`end` parameters apply the requested interval to both sources.
- Coverage is limited to the currently published feed/listing. There is no archive crawl, pagination or promise of complete historical coverage.
- Each announcement records company, ticker, original URL, listing URL, date precision, retrieval time and provider identity. Date-only records use `published_date`; `published_at` stays null. Company-issued statements are clearly distinguished from independent journalism.
- Duplicate original URLs or normalized headlines on the same publication day are collapsed, preferring the official announcement. Rewritten syndications may remain. Source statuses still show both retrieval outcomes.
- Announcements older than 30 calendar days remain visible but are flagged stale and cannot support accepted AI findings. Headline-only interpretation cannot establish financial figures or the contents of an unread release.
- No sentiment score, trading signal or risk calculation changes. Company releases do not substitute for analyst consensus.

## Retrieval bounds and failures

`app/company_news.py` holds the explicit site registry and parsers. It requests only public listing metadata, uses no provider credentials, follows no redirects and accepts article links only on registered official hosts. Access rules were inspected for the registered listing paths. HTTP denial, rate limits, timeouts, malformed feeds and changed HTML layouts produce explicit source warnings; there is no generated-news fallback.

Per-source in-process cache: 15 minutes for successful fetches, one minute of backoff after failures. Concurrent requests for the same company share one fetch. Cached records retain their original retrieval timestamp. Restarting the process clears this cache; expired data is not silently served after a failed refresh. Run one local server process to share the cache.

Requests use an eight-second transport timeout, a two-megabyte decoded-response cap and a 15-second elapsed-time check between chunks (not a hard wall-clock cancellation). Only the first 200 listing entries are parsed. RSS DTD/entity declarations are rejected. The Coherent HTML parser deliberately depends on its current listing structure; site changes may require maintenance.

Public announcements are still untrusted evidence: display escapes text, and optional AI processing retains existing bounded tools, citation validation and review. Public headline metadata is eligible for the opted-in AI workflow without the commercial `alpaca` sharing flag. Full article bodies are never placed in model packets.

## Validation

Mocked tests cover RSS and HTML parsing, dates/timezones, unsafe links/XML, future and stale data, cache behavior, duplicate stories, independent source failures, HTTP errors, size/time bounds and AI evidence handoff. Dashboard tests cover separate sections, dates and escaping.

Live retrieval of both official listings was verified on **2026-11-30** without provider credentials. This verifies listing connectivity and parsing, not article-body access, completeness, truth of company claims or live OpenAI analysis.
