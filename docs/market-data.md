# Market data

| Mode | Source | Validation and freshness |
|---|---|---|
| Demo | Bundled synthetic CSV and JSON | Local OHLCV validation and a four-calendar-day freshness check |
| Imported | User-supplied daily CSV | Local OHLCV validation, chronological timezone-aware timestamps, and a four-calendar-day freshness check. The user is responsible for exchange session and completion accuracy. |
| Provider | Alpaca historical bars and US equity calendar | Authenticated provider provenance, calendar-aligned daily dates, completed minute windows, and separate daily and intraday freshness checks |

## Configure Alpaca

Set these environment variables in the shell that starts FastAPI. Keep secrets out of the repository.

```powershell
$env:APCA_API_KEY_ID = "<your Alpaca paper account key>"
$env:APCA_API_SECRET_KEY = "<your Alpaca paper account secret>"
$env:FINAGENTS_ALPACA_FEED = "sip"
```

The provider defaults to SIP. Access to the requested data depends on the Alpaca account and entitlements. Set the feed explicitly to `iex` to use IEX-only coverage. IEX volume represents one exchange and can have more missing minute bars. The adapter sends authenticated GET requests to [historical stock bars](https://docs.alpaca.markets/us/reference/stockbarsingle-1) and the [market calendar](https://docs.alpaca.markets/us/v1.1/reference/getcalendar-1) on the paper host. It does not send order requests.

In the dashboard, choose Provider and enter a symbol such as `NVDA`. Leave the symbol field blank to analyze all suggested symbols. The same analysis is available through the API and CLI.

```powershell
python -m app.cli --symbol NVDA --mode provider
```

## Sessions, validation, and calculations

- Calendar open and close times are interpreted in `America/New_York`, including daylight saving and early closes. Provider timestamps are normalized to UTC. The dashboard also displays the daily completion timestamp in Berlin time.
- Requests apply a 16-minute cutoff to accommodate delayed historical SIP access and minute-bar updates. Daily OHLCV uses the provider's raw daily aggregate and waits for the entire New York date to finish because the provider aggregate may include extended hours. The latest expected daily bar can therefore belong to the previous session even after the regular close. The displayed daily timestamp is the completion boundary, and the report separately exposes the session date.
- Daily history uses up to 400 calendar days. The adapter rejects malformed, duplicate, unordered, or misdated daily candles, and rejects holes between returned trading dates. If a trailing expected daily bar is missing, the report marks the available history stale. No data is synthesized for absent dates.
- Intraday metrics use regular-session one-minute bars through the latest fully completed minute at the cutoff. Session VWAP weights the provider's minute VWAP values by their bar volumes. The result covers the configured feed and session window. Time-adjusted RVOL compares cumulative volume over that same elapsed interval with the preceding 20 eligible sessions. Sessions that closed too early to cover the interval are excluded from eligibility.
- Missing minutes are treated conservatively because an omitted provider bar can also reflect no eligible trades. A gap in the target interval leaves both metrics unavailable. A gap in comparison history leaves RVOL unavailable. A missing minute VWAP leaves VWAP unavailable while volumes can still support RVOL. Missing or stale data is shown explicitly.
- Unconfigured credentials, rejected access, or unavailable daily data produce an error in Provider mode. Intraday-only upstream failures leave daily results available with explicit unavailable indicators. Provider mode has no fallback to synthetic or imported data.

The results contain historical research values. The dashboard reports the provider, feed, retrieval time, latest available minute, and missing or stale warnings. The simulated trade logger remains available for Demo and Imported reports.

## Verification

Automated tests exercise the adapter's HTTP contract with mocked responses. Authenticated live connectivity depends on local Alpaca credentials and feed access.

See Alpaca's [market data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq) for feed coverage, minute and daily timestamp conventions, and bar aggregation.
