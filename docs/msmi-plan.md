# MSMI implementation plan

## Existing application and integration

FinAgents is a single local FastAPI application with a static Persian dashboard. `engine.py` coordinates deterministic technical, news, earnings and risk workers; optional `ai_research.py` appends bounded OpenAI analysis and independent review. Alpaca, SEC, Alpha Vantage and official-company news adapters already exist. SQLite currently stores the paper journal and the earnings cache. There is no durable cross-category intelligence history, alert engine or historical event study.

MSMI will be an independent `app/msmi/` package, an additive `/api/msmi` API and a separate `/intelligence` dashboard. It will share local environment configuration, the news readers, SEC request coordination, and the optional LLM client. Its SQLite file is separate from the paper ledger. Existing scores and risk controls remain authoritative; intelligence adds an explanation of agreement or conflict, not order execution.

```mermaid
flowchart TD
  UI[MSMI dashboard / CLI] --> API[FastAPI MSMI router]
  API --> ORCH[Bounded research orchestrator]
  REG[Source registry / access configuration] --> ORCH
  ORCH --> CON[Independent optional connectors]
  CON --> EVT[Typed events / provenance / precise dates]
  EVT --> DB[(SQLite versioned intelligence store)]
  DB --> VERIFY[Verification / deduplication / category analysts]
  VERIFY --> SCORE[Quality / sentiment / freshness / coverage]
  SCORE --> REPORT[Stock / sector / market reports]
  REPORT --> AI[Optional bounded LLM interpretation and review]
  REPORT --> UI
  DB --> ALERT[Deduplicated local alerts]
  DB --> REPLAY[Point-in-time replay / event studies]
  TECH[Existing deterministic technical report] --> REPORT
  SCHED[Opt-in local polling loop] --> ORCH
```

## Incremental delivery

1. Foundation: typed events, source registry, configurable watchlists, SQLite schema/version history and connector contract.
2. Official connectors: reuse Alpaca and company listings; extend SEC parsing for ownership and institutional documents; Federal Reserve RSS and optional FRED observations.
3. Optional providers: documented Quiver, Unusual Whales and WhaleWisdom endpoints, with source-specific credential, licensing and configuration gates. Restricted portals are inventory entries, not unauthorized scrapers.
4. Analysis: category-specific interpretation rules, nullable evidence scores, deduplication, corrections, evidence-backed relationships and optional LLM interpretation.
5. Integration: API, command parser, dashboard views and filters, configurable local monitoring and alerts. No automatic changes to trading signals.
6. Validation: acceptance scenarios A–J, provider failures, replay, event-study calculations, security boundaries, full regression suite and local end-to-end checks.

## Deliberate boundaries

Every named publisher is not necessarily an accessible API. Connectors must use verified documentation; inaccessible contracts, credentials, entitlements and usage confirmations are explicit states. No subscriptions, registrations, account terms or purchases are accepted during implementation. Public headlines are not full-article verification. Unknown relationships and current investor affiliations are not guessed. Date-only disclosures never acquire an invented publication time. Historical evaluation uses retained versions available at the replay cutoff and reports missing market horizons instead of inventing prices or execution.
