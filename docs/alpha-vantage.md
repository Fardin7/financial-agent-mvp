# Alpha Vantage earnings and consensus

Alpha Vantage is an alternative to the paid Massive/Benzinga integration. It changes company earnings retrieval only; Alpaca market/news data, SEC filing retrieval, Demo/Imported inputs, technical calculations, scores, risk limits and paper trading remain unchanged. No paid subscription is started and there is no fallback to Massive when Alpha Vantage fails.

## Local configuration

The ignored repository-root `.env` supports:

```ini
FINAGENTS_EARNINGS_PROVIDER=alphavantage
ALPHAVANTAGE_API_KEY=your-key-here
```

Nonempty process environment values take precedence over `.env`. Restart the existing server from the terminal where SEC/OpenAI settings are already configured to load the changed Python code. Subsequent Alpha Vantage configuration changes are read at request time. The actual key belongs only in `.env` or the environment, never in source, tests, documentation or Git. The local helper does not load all `.env` settings into the process environment.

`FINAGENTS_EARNINGS_PROVIDER=massive` retains the previous adapter for users who want it. Without an explicit selection, an available Alpha Vantage key selects Alpha Vantage; otherwise the legacy Massive adapter is selected. Unknown provider names produce an explicit configuration error. SEC results remain independent.

Run **Provider** mode and a ticker such as COHR. Earnings records appear in the existing financial research panel. To test company data without price retrieval or an LLM request, open `/api/research/COHR` on the local server. No OpenAI key is required for data retrieval.

## What is returned

| Dataset | Displayed data | Interpretation boundary |
|---|---|---|
| `EARNINGS` | Quarterly period-end, reported date, report-time label, reported EPS, paired EPS estimate and provider-reported surprise | EPS currency and GAAP/adjusted basis remain unspecified. Local surprise calculation is withheld. Vendor surprise is explicitly attributed. Fiscal quarter/year labels are not guessed from calendar months. |
| `INCOME_STATEMENT` | Quarterly period-end, reported currency, total revenue and net income | Period-end is not an announcement date. Statements remain separate from EPS records and estimate snapshots. |
| `EARNINGS_ESTIMATES` | Period-end and horizon, mean EPS/revenue estimates and analyst counts | The snapshot does not establish the estimate available before a past release. No historical revenue surprise is calculated. Currency, accounting basis and estimate-as-of remain unknown. |
| SEC EDGAR | Existing filings and primary-document links | Filing-body and XBRL extraction were not added. |
| Company guidance | Explicit `unsupported` status | Analyst consensus is not company-issued guidance. No invented guidance or paid fallback. |

Dates are filtered to the existing research window (400 days back, 120 days forward); this may exclude longer-horizon forecasts. Up to 500 input rows and 20 displayed records per dataset are considered. Exact duplicates are removed; incompatible records for a period are flagged. Nonfinite numbers, invalid dates and symbol mismatches are rejected. Missing values remain null, not zero.

Each dataset has its own status. A failed statement or estimate request does not erase successful EPS records or SEC filings. `partial` is expected when an endpoint is unavailable or comparability limitations remain. Missing historical revenue consensus warnings can remain even when a separate current revenue estimate is displayed.

Links point to the relevant provider documentation. Reports include `api_function`, symbol, provider, source name, original retrieval time and cache status. Links, reports and errors never include the key. Successful raw responses are retained in the ignored cache; the provider does not supply a public article URL for each data row.

## Free allowance and caching

[Alpha Vantage support](https://www.alphavantage.co/support/) documents 25 daily requests for the standard free service covering most datasets. Endpoint access and ticker coverage still need account-specific verification.

- A cold lookup uses at most three requests per symbol. Requests in one local process are serialized and spaced at least 12 seconds apart. Initial retrieval can take around 24 seconds plus network time.
- Successful responses are cached for six hours in ignored `data/research-cache.sqlite3`. Cache hits retain the original retrieval time and are labelled in the dashboard. Restarting does not immediately consume the same requests again.
- A local per-key/UTC-day counter caps this application's requests at 25. It cannot account for other applications using the same key.
- A provider rate-limit response conservatively pauses new requests for that key for 24 hours. Unexpired cached successes remain available. Access-denied responses are cached for 24 hours per endpoint/symbol; temporary failures for five minutes. Expired responses are not silently reused as fresh data.
- The cache stores a one-way key fingerprint, not the credential. Use the existing single-process local server; multi-process quota coordination is not implemented.

HTTP errors and HTTP-200 `Information`/`Note`/`Error Message` responses become sanitized statuses. There are no automatic upgrades, retries or simulated replacements.

## Optional AI use

The earnings agent supports the new record kinds and receives comparability notes. `FINAGENTS_LLM_LICENSED_SOURCES=alphavantage` (or include it in the existing comma-separated list) allows the bounded metadata packet when your access terms permit forwarding it to OpenAI. This task configured data retrieval; it did not automatically enable third-party AI sharing. SEC behavior is unchanged.

AI checks estimate/statement retrieval freshness without presenting retrieval as publication. Statement periods older than 180 days are withheld from new findings. Prompts prohibit inferring currency, accounting compatibility, guidance or historical surprises from current estimates.

## Verification performed

On 2026-11-29, a live COHR `EARNINGS` request succeeded with the supplied key. The next `INCOME_STATEMENT` request returned a rate-limit response, so `EARNINGS_ESTIMATES` was not requested with that key. **Live COHR statements and forward estimates are not yet verified.** EPS is cached; pending datasets retry after the cooldown when another analysis is requested.

Official public IBM demo responses were inspected for the statement and estimate field mappings without using the user's quota. Offline tests cover all three datasets, partial failures, provenance, duplicate/conflicting periods, invalid data, cache timestamps, quota limits, key isolation, source sharing and API/dashboard rendering. Demo schema validation does not establish COHR account access.

References: [earnings history](https://www.alphavantage.co/documentation/#earnings), [income statements](https://www.alphavantage.co/documentation/#income-statement), [earnings estimates](https://www.alphavantage.co/documentation/#earnings-estimates).
