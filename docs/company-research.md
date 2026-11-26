# Company research

Select **Provider** and a ticker, then run analysis. The Persian dashboard shows company news and earnings in separate panels. Expand a financial event to inspect its figures, source, period, and dates. Demo uses fictional fixtures and Imported uses the supplied local files and labels. Neither local mode contacts these providers.

To retrieve research independently of price data, open `/docs` and run `GET /api/research/{symbol}`. For example, `/api/research/NVDA?start=2026-03-01&end=2026-03-07` filters **news** to those inclusive UTC dates. Omit both dates for the trailing seven calendar days. The maximum interval is 91 calendar days. Earnings and filings use their own windows. Historical news filtering retrieves the provider's currently available metadata and revisions.

## Access and configuration

Set these variables in the environment that starts the local server. Keep credentials out of source files and examples.

| Source | Configuration | Data and access |
|---|---|---|
| Alpaca News | `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY` | Requires an Alpaca account with appropriate news access. Coverage, history, and delay depend on the entitlement. Returns ticker-tagged headlines, publisher links, and publication time. [News API](https://docs.alpaca.markets/us/reference/news-3) |
| SEC EDGAR | `SEC_USER_AGENT` containing your organization or name and a monitored contact email | Public access without a paid subscription or API key. The ticker directory maps to the issuer's CIK. Recent submissions identify the original primary documents. [Submissions API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) · [Fair access](https://www.sec.gov/os/accessing-edgar-data) |
| Massive / Benzinga Earnings | `MASSIVE_API_KEY` | Requires the Benzinga Earnings entitlement, typically a paid add-on. Provides the event calendar, projected or confirmed dates, as-reported event time, comparable prior-period figures, and paired estimates and actuals where supplied. [Earnings API](https://massive.com/docs/rest/partners/benzinga/earnings) |
| Massive / Benzinga Corporate Guidance | Same key, separate Corporate Guidance entitlement | Returns company-issued EPS and revenue guidance ranges and release type for the applicable fiscal period. Access can differ from the Earnings entitlement. [Guidance API](https://massive.com/docs/rest/partners/benzinga/corporate-guidance) |

The dashboard is for local research under the user's source entitlements. News retrieval requests metadata only and links to the publisher. The existing optional OpenAI critique receives only availability statuses for Provider-mode news and earnings. These source integrations do not require an OpenAI key.

## Coverage and interpretation

- **News.** FinAgents checks both ticker membership and publication time. It deduplicates by provider ID, normalized article URL, or normalized headline on the same UTC day. Rewritten syndications with different headlines and URLs may remain. Up to four pages of 50 articles are checked per request. Truncation and incomplete source metadata appear as warnings.
- **Filings.** The adapter reads the SEC recent submissions index and links each result to its primary filing document. It shows up to three recent entries per category for 10-K, 10-Q, 8-K, and earnings-related 8-K Item 2.02, including amendments. Filing date, acceptance timestamp when supplied, report date, accession number, and document name are retained. The EDGAR report date for an 8-K can be an event date. Coverage excludes older submission shards, exhibit text extraction, and XBRL financial fact extraction.
- **SEC traffic.** The local process caches the ticker directory for one day, serializes SEC requests, spaces their starts by at least 250 ms, and pauses SEC retrieval for ten minutes after a denial or rate limit. Run a single local process under the declared identity.
- **Earnings and guidance.** Queries cover 400 days of recent history and up to 120 future days for the calendar. Each feed is bounded to the first 100 date-descending records. Missing values remain null. Scheduled dates retain the provider's confirmation status. Wall-clock event times are displayed as supplied, without an inferred timezone. Vendor update and retrieval times are distinct from the event date. Authenticated source links identify the provider dataset by ticker and event date.
- **Comparison rules.** Compare actual and consensus from the same vendor record only when it supplies a fiscal period and year, currency, and metric methodology. Percentage surprise is `100 × (actual − estimate) / abs(estimate)`; a zero or missing estimate yields null. Conflicting records for the same fiscal period suppress comparisons. SEC filings and company guidance supply separate evidence and never stand in for analyst consensus.
- **Labels.** A positive or negative surprise supplies directional evidence about the reported result. Opposite EPS and revenue surprises produce mixed evidence. Headlines alone, missing comparisons, and results older than 120 days provide insufficient directional evidence. The research labels do not modify the Provider-mode signal score.
- **Source quality.** Each source reports a status, check time, and warnings. Every returned record carries provider attribution and retrieval time. Missing credentials, access denial, rate limiting, malformed responses, and empty results are distinguishable. Other successful sources remain visible when one fails. Data represents the evidence available at retrieval time and is unsuitable for point-in-time historical replay without a revision archive.

Automated tests exercise source contracts and failures with fixtures. Running the suite needs no third-party credentials.
