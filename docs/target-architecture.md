# Target architecture

This is the final target architecture across Phases 2–6. Components run within the local FastAPI application. The table below reflects implementation through Phase 4; the diagram still includes future signal, simulation and evaluation work. See [the Phase 4 flow](ai-research.md) for the current AI pipeline, which appends research after existing scoring and risk calculation.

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
| Market data and indicators | Demo, Imported and Alpaca Provider modes; validated daily/intraday inputs, session-aware freshness, VWAP and intraday RVOL when coverage permits | Additional providers/coverage only as needed; unavailable data stays explicit |
| News and earnings | Alpaca news metadata, SEC filing metadata/links, Massive/Benzinga earnings and guidance adapters with provenance; local fixtures preserved | Full article/filing text and XBRL extraction remain absent; paid source coverage depends on entitlements |
| Orchestration | Concurrent deterministic workers plus optional parallel LLM researchers, exact citation validation, independent LLM review and deterministic synthesis; offline SDK validation | Live account/model verification and research-quality evaluation; later reviewed findings can inform versioned signal rules |
| Signal and risk | Fixed scoring, mixed data and decision statuses, approximate risk sizing | Configurable and versioned rules, separate data and signal status, and deterministic risk validation |
| Paper trading | Manual SQLite log | Simulated fills, open and closed positions, partial exits, fees, slippage, P&L, and journal |
| Evaluation | No backtesting or performance evaluation | Time-ordered replay, out-of-sample and benchmark comparisons, and dashboard reports |

## Design boundaries

- Carry provenance, timestamps, freshness, availability, and coverage through each layer. A provider failure is reported explicitly while retaining the requested mode.
- Source-backed AI findings can contribute evidence. Program logic owns calculations, signal classification, risk limits, and simulated accounting.
- Planned signal states are `CONFIRMED_LONG_SETUP`, `WATCHLIST`, `NO_TRADE`, and `INSUFFICIENT_DATA`. A confirmed setup means the documented criteria were met. Score and probability remain distinct concepts.
- Keep alerts and manual paper actions traceable to their signal, evidence, and rule version. Strategy changes require human review and versioning. Real-money execution and production deployment are outside this roadmap.
