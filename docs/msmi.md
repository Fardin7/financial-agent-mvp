# Market & Smart Money Intelligence

MSMI adds a local research workspace at **http://127.0.0.1:8000/intelligence**. It is an additive module inside the existing FastAPI app, with its own SQLite history and an optional interpretation/review step using the existing OpenAI client. It cannot place orders, change risk limits, or confirm a leveraged trade. See the [architecture and implementation sequence](msmi-plan.md).

## Start locally

Use the existing environment and dependencies:

```powershell
python -m uvicorn app.server:app --host 127.0.0.1 --port 8000
python -m app.msmi "START INTELLIGENCE NVDA"
python -m app.msmi "START INTELLIGENCE MU COHR CRWD" --sync
```

Restart the server after updating. Open **Market & Smart Money Intelligence** from the original dashboard. **نمایش پژوهش** reads local history; **دریافت از منابع** collects from configured sources. An empty initial report is expected before the first sync. Each sync handles up to five tickers; **دریافت گروه بعدی** processes the next group. The default configurable watchlist contains the 30 requested example stocks. Market reports are watchlist screening, not an exhaustive US-market feed.

**نمونه کاملاً ساختگی** demonstrates the report and a news/technical disagreement without contacting providers, charging an LLM account or writing fictional events into provider history. **پایش خودکار** is disabled by default. Enabling it polls rolling batches while this single local server process is running. Default polling is 15 minutes; individual source minimum intervals still apply. Alerts remain inside the app; no email, Slack, broker, streaming or cloud service is connected.

## Implemented components

| Component | Current implementation |
|---|---|
| Models | Eight categories; nullable dates/numbers; separate actual owner, disclosing entity, filing period, publication and observation times; evidence, revisions, claim type, risk flags and provenance. |
| Registry | Source identity, official/secondary classification, docs, access method, missing settings, subscription/usage conditions, collection interval, expected delay and sync health. Configuration presence is not operational verification. |
| Collection | Independent bounded tasks, maximum three simultaneous source workers, visible five-ticker batches, source pacing, cache, two transport attempts with backoff, rate-limit/access cooldown and idempotent storage. No arbitrary-URL fetch tool. |
| Official data | Existing NVIDIA/Coherent news readers, existing Alpaca news reader, extended SEC submissions and ownership XML / 13F information tables, Federal Reserve releases, CISA's officially published JSON mirror, optional FRED observations. |
| Optional paid data | Quiver congressional disclosures and 13F snapshots, Unusual Whales options-flow alerts, WhaleWisdom holdings request/signature and normalization. Tested with fixtures; actual account entitlements and responses remain unverified. |
| Logical analysts | Deterministic category-specific rules cover political owner/range/lag, 13F snapshots/options, insider codes/arrangements, authenticated announced positions, options ambiguity, public news, macro observations and evidence-backed indirect industry exposure. These are services, not eleven unnecessary model calls. |
| Verification | Conservative source/claim status, original-link/reference deduplication, separate direction and quality, conflicting evidence, nullable scores, correction/retraction revisions. It does not independently fact-check an unread article or authenticate an arbitrary person/account. |
| Optional AI | Reuses the bounded news-specialist client and independent review. Up to six allowed headline records, four interpretations, citation/date validation, explicit failure status and usage meters. AI cannot modify events, scores, verification or risk. |
| Reports and interface | Market, sector and stock commands, all 13 requested navigation views, original links, dates, source health, category scores, conflict explanations, event filters, drill-down and revisions. |
| Storage and alerts | Versioned events/configuration, entities, relationships, source health, runs, score history and deduplicated local alerts. Full copyrighted/raw provider documents are not retained. |
| Evaluation | Event study with 1h minute-data horizon and 1/3/5/10/20-session daily-data horizons, raw/benchmark/sector returns, excursions, direction accuracy, false positives, costs, chronological sample split and optional historical technical baseline comparison. This is not a full portfolio backtester. |

## Keys and access

Copy only needed settings from [msmi.env.example](../msmi.env.example) into the ignored `.env`. Existing Alpaca and OpenAI credentials are reused. Nonempty process environment settings take precedence. No secret-returning API or browser registration automation was introduced.

| Source | Setting / registration | Required conditions and coverage |
|---|---|---|
| Federal Reserve | No API key; [official feeds](https://www.federalreserve.gov/feeds/feeds.htm) | Public release headlines, dates and links. Does not parse policy text or economic consensus. |
| CISA | No API key; [official data mirror](https://github.com/cisagov/kev-data) | Known-exploited-vulnerability catalog, including vendor/product and catalog-addition dates. A vulnerability does not establish a stock-price effect or revenue loss. |
| SEC EDGAR | `SEC_USER_AGENT` = real name/organization plus monitored contact email; [access policy](https://www.sec.gov/about/developer-resources) | No API key. Shared pacing/cooldown with existing SEC integration. Configure institution CIKs separately for manager filings. |
| Company news / Alpaca | Existing configuration; [company-news guide](company-news.md) | Official readers currently NVDA and COHR only. Alpaca requires existing account entitlement. |
| FRED | `FRED_API_KEY`; [key registration](https://fred.stlouisfed.org/docs/api/api_key.html) | Optional macro series. Default CPIAUCSL, UNRATE and DGS10; values keep series-native units. |
| Quiver | `QUIVER_API_KEY`; [account/API plans](https://api.quiverquant.com/) | Dataset-specific subscription. Add `quiver` to `MSMI_LICENSED_SOURCES` only after confirming collection/storage/research rights. Congressional collection additionally needs `MSMI_POLITICAL_USE_CONFIRMED=true`. |
| Unusual Whales | `UNUSUAL_WHALES_API_KEY`; [API access](https://unusualwhales.com/public-api) | Appropriate API subscription; add `unusual_whales` to `MSMI_LICENSED_SOURCES`. Current connector retrieves options flow, not a complete securities-lending/short-interest feed. |
| WhaleWisdom | `WHALEWISDOM_SHARED_KEY`, `WHALEWISDOM_SECRET_KEY`; [API/account guide](https://whalewisdom.com/help/api) | Add `whalewisdom` to `MSMI_LICENSED_SOURCES`; configure filer IDs from its directory. Current/latest quarter access depends on subscription. Named response columns must be verified with a configured account. |
| OpenAI | Existing `OPENAI_API_KEY`, `OPENAI_MODEL` | Optional. Public SEC/company/Fed metadata is eligible; additional commercial sources require `MSMI_LLM_SOURCES` permission under their terms. LLM quota failure does not stop deterministic research. |

Licensing confirmation is user configuration, not a grant of rights or a legal determination. Direct House/Senate/OGE scraping is not implemented: access declarations and restrictions are not bypassed. Congressional owners absent from a vendor response stay unknown, even when the representative's name is present. Quiver's `Amount` is not treated as an exact investment amount.

## API and commands

| API | Purpose |
|---|---|
| `GET /api/msmi/sources` | Registry, missing setting names and latest observed source health. |
| `GET/PUT /api/msmi/settings` | Watchlist/sectors, explicit source enablement, weights, freshness, alerts, polling, retention, CIKs, filer IDs and evidence-backed CUSIP mappings. |
| `POST /api/msmi/sync` | `{ "tickers": ["NVDA"], "offset": 0 }`; optionally filter source selection by `category`. |
| `POST /api/msmi/research` | `{ "command": "START INTELLIGENCE NVDA", "llm": false }`; optional timezone-aware `as_of` for replay. |
| `GET /api/msmi/events` | Ticker, sector, entity, source, dates, category, verification, sentiment, confidence and materiality filters. Date filters use local availability/observation time; UI date inputs use UTC, displayed timestamps use Europe/Berlin. |
| `GET /api/msmi/events/{id}/revisions` | Preserved event versions and observation times. |
| `POST /api/msmi/events/import` | Typed evidence under `event`; always marked Imported and unauthenticated. Political data needs permitted-use confirmation. Corrections reuse the source-record ID. |
| `GET/POST /api/msmi/relationships` | Evidence-backed relationships and time-dependent affiliations. Imported relationship authentication is a user-reviewed assertion. No current affiliations or customer/supplier links are pre-guessed. |
| `GET /api/msmi/history/{kind}` | `alerts`, `runs`, `score_history`, or `entities`. |
| `POST /api/msmi/evaluation` | Event study from timestamped, completed bars and an explicit chronological split. |
| `POST /api/msmi/maintenance/prune` | Explicitly remove histories older than configured retention; deleted history cannot be replayed. Never runs automatically. |
| `GET /api/msmi/demo` | Isolated fictional report; no data persistence. |

Commands: `START INTELLIGENCE`, `START INTELLIGENCE NVDA`, multiple tickers, configured sector names, `START CONGRESS`, `START INSTITUTIONS`, `START INSIDERS`, `START SENTIMENT`, `START SHORTS`, `START BREAKING NEWS`, `START MACRO`, `START SMART MONEY`. These are a fixed parser; arbitrary natural-language tool execution is not provided.

`GET /api/analyze/NVDA?mode=provider&msmi=true` appends cached MSMI findings and technical agreement/disagreement to the existing report. It does not change score, status, risk or paper trading, and does not trigger a new source sync. Demo/Imported price reports do not silently mix in provider intelligence.

## Evidence and scores

Quality weights default to 20/20/15/15/15/5/10 for credibility, verification, freshness, relevance, materiality, independent corroboration and impact. Category weights use the prompt's 5/10/10/10/15/20/15/15. All are editable, sum-validated, explicitly heuristic and versioned. Unknown components contribute no quality points and lower coverage; unknown direction stays null. Overall confidence also reflects missing categories.

Freshness follows category-specific exponential decay. Political, institutional and insider freshness accounts for the underlying transaction/reporting period as well as disclosure age. Headline keywords may supply a clearly labeled materiality heuristic; they do not supply automatic bullish/bearish sentiment. Insider code F/A/M/G is administrative/compensation/exercise/gift context, not an automatic sell signal. P buys may have limited positive relevance unless a planned arrangement is indicated; sales alone have unknown direction.

Rumors, imported evidence and records with unknown or inadequate freshness cannot independently establish the combined directional thesis. Their attributed direction can remain visible at event level. Relationships supply possible indirect exposure, not an automatic copy of the primary company's sentiment; indirect effects require their own directional evidence. Only ticker targets propagate into stock reports, with at most 30 related tickers per event.

Authenticated investor statements establish what the investor stated, not an independently observed brokerage position. Multiple copies of a rumor remain one rumor. Corroboration requires explicit authenticated independent-source metadata, which these headline connectors generally cannot establish. Numerical market indicators stay in the deterministic engine. Alerts require authenticated material evidence above a configurable quality threshold; corrections/retractions can generate a separate correction alert. Existing alerts are immutable history and link to event revisions.

## Storage, replay and evaluation

`data/msmi.sqlite3` uses additive schema initialization, WAL and schema version 1. SQLite and its journal files are excluded from Git. Event versions keep a content fingerprint and monotonically observed revision. A record is visible no earlier than both its known public-availability time and local observation; an unknown publication timestamp therefore cannot be backdated into a simulation. Corrections become visible at their observation time. No prior public archive is fabricated. This conservative policy sacrifices historical coverage to avoid look-ahead.

Replay uses configuration history where available (defaults before the first saved configuration). It cannot reconstruct old external sources, historic watchlist membership or data never collected. Institution comparisons remain snapshots: automatic buys/sales/exits are withheld without corporate-action, amendment, scope and security-identity reconciliation. SEC 13F CUSIPs require evidence-backed ticker mappings; an issuer name is not guessed into a ticker.

Evaluation accepts `ticker`, `bars`, optional `benchmark`/`sector`, `source`, `timeframe`, `train_end`, `evaluated_at`, fees and slippage. Each bar includes UTC `starts_at`/`ends_at`, a `session` date and OHLC. The [example input](examples/msmi-study.json) is fictional. It evaluates only retained events for that ticker; an empty database correctly returns insufficient data. Minute data requires 60 contiguous bars for a 1h study. Daily data supplies session horizons; missing benchmark/sector endpoints remain null.

An optional `technical_signals` mapping keyed by event ID supplies historical `direction` (-1/0/1) and `available_at`. The fixed comparison withholds entries that conflict with intelligence and compares this with the supplied technical baseline; it does not train a strategy. Input technical signals must predate entry. False-positive rate is bullish predictions among nonpositive-return samples with directional predictions; this is not the fraction of all losing predictions. Overlapping horizons are dependent observations. Exchange-session completeness, corporate-action adjustments, historic universes, statistical calibration and a complete portfolio backtest remain outside this event-study implementation.

Event studies use the first locally observed version of each event, so a later correction cannot erase an original failed forecast. Ordinary report replay instead shows the most recent version known at its cutoff. Outcomes whose entry evidence precedes the training cutoff but whose exit falls after it are marked `boundary_excluded` and excluded from both split summaries.

## Coverage limits and remaining work

- Paid providers are implemented against public docs and mocked contracts, not live-entitlement verified. Credentials alone may not supply the required subscription. WhaleWisdom named-column response parsing particularly needs a real-account contract check.
- SEC scans at most five relevant recent filings per selected CIK, bounded archive entries, and does not crawl all historic shards. Form 3/4/5 transactions and 13F information tables are parsed; 144, 13D/G, 8-K, 6-K, 10-Q/K and 20-F currently contribute metadata, not full economic/ownership extraction.
- No automated buy/sell comparison reconciles splits, mergers, amended 13Fs, absent positions or duplicate manager reporting. No inferred current affiliation between famous investors and funds is seeded.
- Direct politician portals, X/Substack/YouTube, fund letters, Reuters/Bloomberg/FT/WSJ, OpenInsider, DATAROMA, FINRA/CFTC/Cboe/Nasdaq lending/short-interest, ETF flows, BLS/BEA/Treasury/BIS/Federal Register, USASpending/SAM, and specialist semiconductor pricing/research do not yet have automatic connectors. Permitted excerpts can be imported with source evidence. Their absence is a coverage limitation, not merely a missing API key.
- Investor-sentiment and richer supply-chain research support typed imported evidence and reviewed relationships. CISA supplies automatic cybersecurity context; it does not imply HBM prices, GPU demand or company supply contracts are covered.
- No automatic authoritative-source search authenticates imported claims or resolves all contradictions. Semantic interpretations require optional OpenAI access and retain the existing review limitations.
- No streaming or external alert delivery; source polling and direct imports are the event triggers. Source-specific schedules use minimum intervals under one configurable local polling loop. A stopped server does not monitor.
- No production deployment, account signup, subscription purchase, broker API or real-money order action is included.

## Validation

Run `python -B -m pytest -q -p no:cacheprovider` and `node --test tests/dashboard-ai.test.cjs tests/msmi-ui.test.cjs`. Tests cover acceptance scenarios A–J, API/filter/import behavior, cache/error/access rules, paid-provider parsing/signing, date precision, nullable values, revisions/config history, optional AI review, historical horizon calculations, costs and output escaping.

On **2026-12-02**, the local end-to-end API check successfully retrieved 20 Federal Reserve releases, 100 CISA entries (the explicit result cap), and 29 NVIDIA/Coherent announcements. The research endpoint returned 149 events; the dashboard page and JavaScript asset returned HTTP 200. This check used a temporary database and no paid AI calls. It does not constitute a visual browser test.

The full regression suite passed **169 Python tests and 10 Node dashboard tests**. One existing Starlette/httpx deprecation warning remains. New paid-provider, FRED and SEC connections were not live-verified in this implementation environment; SEC identity and the new optional keys were missing. Existing Alpaca/OpenAI configuration was detected without displaying credentials. Live AI interpretation was not tested or billed. The [fictional example report](examples/msmi-demo-report.json) is separate from all real provider history.
