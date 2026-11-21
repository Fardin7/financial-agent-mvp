# Target architecture

This is the planned architecture for Phases 2–6. Components can run in the existing local FastAPI application. The scope covers research and simulation, including backtesting and paper trading.

```mermaid
flowchart TD
    USER["User dashboard"] --> ORCH["AI orchestrator"]
    MARKET["Verified market data provider"] --> ADAPTER["Market data adapter"]
    LOCAL["Demo and imported data"] --> ADAPTER
    ADAPTER --> TECH["Deterministic technical engine"]
    NEWSAPI["Verified news sources"] --> RETRIEVAL["News retrieval and deduplication"]
    RETRIEVAL --> NEWSAI["News AI agent"]
    SEC["SEC and earnings sources"] --> FINRETRIEVAL["Financial retrieval"]
    FINRETRIEVAL --> EARNINGS["AI earnings agent"]
    ORCH --> TECH
    ORCH --> NEWSAI
    ORCH --> EARNINGS
    TECH --> VALIDATE["Evidence validation"]
    NEWSAI --> VALIDATE
    EARNINGS --> VALIDATE
    VALIDATE --> SIGNAL["Explainable signal engine"]
    SIGNAL --> RISK["Deterministic risk engine"]
    RISK --> REPORT["Research report and alerts"]
    RISK --> PAPER["Paper trading simulator"]
    PAPER --> PERFORMANCE["Simulated positions and performance records"]
    PERFORMANCE --> EVAL["Performance evaluation"]
    SIGNAL --> BACKTEST["Historical replay and backtesting"]
    HISTORY["Point-in-time historical inputs"] --> BACKTEST
    BACKTEST --> EVAL
    REPORT --> USER
    EVAL --> USER
```

Backtesting replays versioned rules on point-in-time historical inputs. Forward paper-trading results feed evaluation separately. This makes it possible to compare simulated forward performance with historical replay while keeping inputs and assumptions traceable.

| Layer | Available today | Planned capability |
|---|---|---|
| Market data and indicators | Demo and Imported modes, daily indicators | Provider mode, validated OHLCV and trading sessions, session-aware freshness, actual session VWAP when source data supports it, and time-adjusted intraday RVOL |
| News and earnings | Simulated or manually supplied JSON and rules-based scoring | Sourced retrieval with publication and availability times, deduplication, SEC filings, disclosures, earnings calendars, and analyst estimates where accessible |
| Orchestration | Concurrent Python workers and optional post-analysis LLM critique | Bounded, structured LLM agents for news and earnings, with evidence review and a deterministic technical worker |
| Signal and risk | Fixed scoring, mixed data and decision statuses, approximate risk sizing | Configurable and versioned rules, separate data and signal status, and deterministic risk validation |
| Paper trading | Manual SQLite log | Simulated fills, open and closed positions, partial exits, fees, slippage, P&L, and journal |
| Evaluation | No backtesting or performance evaluation | Time-ordered replay, out-of-sample and benchmark comparisons, and dashboard reports |

## Design boundaries

- Carry provenance, timestamps, freshness, availability, and coverage through each layer. A provider failure is reported explicitly while retaining the requested mode.
- Source-backed AI findings can contribute evidence. Program logic owns calculations, signal classification, risk limits, and simulated accounting.
- Planned signal states are `CONFIRMED_LONG_SETUP`, `WATCHLIST`, `NO_TRADE`, and `INSUFFICIENT_DATA`. A confirmed setup means the documented criteria were met. Score and probability remain distinct concepts.
- Keep alerts and manual paper actions traceable to their signal, evidence, and rule version. Strategy changes require human review and versioning. Real-money execution and production deployment are outside this roadmap.
