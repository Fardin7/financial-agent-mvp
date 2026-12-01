# Architecture baseline at the end of Phase 1

This document records the historical Phase 1 baseline. For subsequent implemented changes, see [Phase 2 market data](market-data.md), [Phase 3 company research](company-research.md), and [Phase 4 AI research and current flow](ai-research.md). The one-call critique described below was replaced in Phase 4.

FinAgents is a local FastAPI research application with a Persian dashboard and a Python CLI. It starts in Demo mode with simulated prices, news, and financial results. Imported files are user-supplied and unverified. The application records simulated trades locally and has no broker connection or real trade execution.

```mermaid
flowchart TD
    UI["Web dashboard"] --> API["FastAPI"]
    CLI["Python CLI"] --> ORCH["Analysis orchestrator"]
    API -->|"Analyze one symbol"| ORCH
    BARS["Demo or imported CSV and manifest"] --> ORCH
    ORCH --> TECH["Technical worker and deterministic indicators"]
    ORCH --> NEWS["Rules-based news worker"]
    ORCH --> EARN["Rules-based earnings worker"]
    CONTEXT["Local news and fundamentals JSON"] --> NEWS
    CONTEXT --> EARN
    TECH -->|"Recomputed technical result"| RISK["Deterministic risk calculation"]
    TECH --> SCORE["Score and status rules"]
    NEWS --> SCORE
    EARN --> SCORE
    RISK -->|"Risk status"| SCORE
    SCORE --> REPORT["In-memory research report"]
    RISK --> REPORT
    REPORT -->|"Optional review of report fields"| CRITIQUE["OpenAI synthesis"]
    REPORT --> RESULT["Analysis response"]
    CRITIQUE -->|"Appended result"| RESULT
    API -->|"Manual paper-trade POST and ledger GET"| PAPER["Paper ledger service"]
    BARS -->|"Latest close at registration"| PAPER
    PAPER --> DB["Local SQLite"]
    API -->|"CSV import"| BARS
```

## Entry points and execution

| Entry point | Behavior |
|---|---|
| `GET /` and `/static` | Serve the dashboard and its assets. The browser lists symbols for the selected mode, requests each analysis sequentially, and sorts successful responses by score. |
| `GET /api/health` | Returns research-only capability flags. |
| `GET /api/symbols` | Lists symbols with local CSV files in the selected mode. |
| `GET /api/analyze/{symbol}` | Runs one analysis with the requested data mode, hypothetical capital, loss budget, and optional LLM flag. |
| `POST /api/import/csv` | Validates and writes a symbol CSV and updates its source metadata. |
| `POST /api/paper/trades` and `GET /api/paper/trades` | Register a manual simulated transaction and list up to the 100 most recent records. |
| `python -m app.cli` | Calls the orchestrator directly and prints a JSON summary with metrics, risk, and the trace. The dashboard and CLI default the LLM option to off. |

The [orchestrator](../app/engine.py) validates the requested capital and loss budget, then loads the bars and metadata. It submits the technical, news, and earnings workers to a three-thread pool and collects their results in completion order. The trace records each worker's status and elapsed time from the orchestrator's timer. After the workers finish, the orchestrator runs the technical calculation again for risk sizing. News and earnings affect the composite score. Risk sizing uses technical metrics and budget inputs.

## Implemented calculations

- **Technical indicators.** The [indicator module](../app/indicators.py) computes the last close, EMA 9/20/50/200, Wilder RSI and ATR over 14 periods, MACD 12/26/9, and daily relative volume against the preceding 20 bars. Support and resistance use the lows and highs of the preceding 20 bars. The most recent bar is excluded from both reference windows. Session VWAP and time-adjusted intraday RVOL return unavailable.
- **Technical score.** The [technical worker](../app/agents.py) awards 25 points for a close above EMA 20 and 15 each for EMA 20 above EMA 50, RSI within 50–70, positive MACD histogram, daily RVOL of at least 1.2, and a close above the previous 20-bar high. It labels scores from 75 as `bullish_setup`, scores from 45 as `watch`, and lower scores as `weak`. Missing required indicator history yields `insufficient_data`.
- **News and earnings.** Local fixtures provide simulated content in Demo mode. Imported mode can read user-supplied JSON. News sums manually assigned impact labels. Earnings scores the signs of year-over-year revenue growth and EPS surprise plus the direction of guidance. Missing context yields an unavailable worker result. Automated retrieval, source verification, and LLM analysis within these workers are planned.
- **Risk.** The reference entry is the last close. The illustrative stop is the lower of close minus 1.5 ATR and support minus 0.2 ATR. A valid stop below entry and above zero yields a 2R target. Whole-share sizing uses the smaller of the capital-based and loss-budget-based quantities. Fees, gaps, and slippage are outside this calculation.
- **Composite score and status.** The orchestrator adds three times each available news and earnings score, caps each adjustment at ±10, and clamps the total to 0–100. Status precedence is `INSUFFICIENT_DATA`, `STALE_DATA`, `DEMO_ONLY`, `AVOID` for weak technicals or a non-OK risk result in Imported mode, then `WATCH_UNVERIFIED`. The score is a checklist result. It has no calibration as a probability of profit.

## Data, reports, and storage

| Component | Current state |
|---|---|
| Demo data | Implemented with synthetic CSV and JSON fixtures in `data/demo/` for NVDA, MU, COHR, and PANW. |
| Imported data | Partially validated. `data/imported/` holds CSVs, source metadata in `manifest.json`, and optional context JSON. The parser validates required columns, finite OHLCV values, price relationships, timezone-aware timestamps, and chronological order. Daily session membership and candle completion are assumed. |
| Research reports | Generated per request and returned to the caller. The dashboard retains responses in browser memory. There is no report database. |
| OpenAI critique | Implemented as an optional Responses API call in `SynthesisAgent`. It requires `OPENAI_API_KEY` and `OPENAI_MODEL`. Selected report fields are sent after scoring and risk calculation. The response is appended as a critique. Missing configuration or a failed call yields a disabled or unavailable result. This is the only external LLM call. |
| Paper ledger | Implemented as a manual transaction log in `data/paper.sqlite3`. Each entry uses the latest stored close and records the source candle timestamp. The route reads the selected data mode again at registration. Positions, partial exits, execution simulation, fees, slippage, and P&L are planned. |
| Historical evaluation | Missing. There is no backtester, benchmark comparison, or performance dashboard. |

## Limitations and architectural risks

- Freshness uses a four-calendar-day threshold. The fixed demo end date can change Demo status to `STALE_DATA` and break the test that expects `DEMO_ONLY`.
- The dashboard reads the mode selector again when registering a paper trade. Changing modes after analysis can log a different reference price than the report shows. The paper route validates quantity bounds independently of the calculated risk size.
- Import writes the CSV and then updates a shared manifest. Concurrent or interrupted imports can leave provenance inconsistent with the stored bars.
- A stock Windows Python environment may need `tzdata` to resolve `Europe/Berlin`. The dependency is absent from the checked-in requirements.
- The local API has no authentication. Run it on loopback. Verified market feeds, source retrieval, and market-session validation are planned.

## Automated tests

The existing suite covers indicator behavior, demo provenance, unavailable VWAP, CSV validation, stale and unverified imports, risk limit errors, health and dashboard delivery, and paper ledger operations. The suite does not exercise a live OpenAI call or browser interaction. Run it in a disposable copy because some API tests delete the import manifest and paper database during cleanup.
