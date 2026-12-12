# FinAgents MVP · Financial Multi-Agent Research + Signal Lab

**A runnable MVP for financial research and simulation. There is no live brokerage connection or real order execution.**

## Implemented Features

- An orchestrator runs three independent workers in parallel: technical analysis, news, and earnings/fundamentals. A risk management worker runs afterward.
- Deterministic calculations: EMA (9/20/50/200), Wilder's RSI 14, MACD (12/26/9), ATR 14, completed daily RVOL, and mechanical support/resistance over the previous 20 candles.
- In Provider mode, session VWAP and intraday RVOL are calculated from validated minute data. Indicators are explicitly marked unavailable when coverage is insufficient.
- An educational score from 0 to 100, data status, the latest candle timestamp, and agent execution traces.
- An API and an English dashboard with a left-to-right layout for four example symbols: `NVDA`, `MU`, `COHR`, `PANW`. Both FinAgents and MSMI use English interface labels and Gregorian dates with the Europe/Berlin display timezone.
- Analysis of a single symbol or all watchlist symbols, with Demo, Imported, and Provider data modes.
- CSV import for completed daily candles only. **The data source is not verified.**
- A local SQLite paper trading journal. **The recorded trade price is only the latest candle's reference price**, not an actual market execution.
- Two optional OpenAI analysts for news and earnings, with independent evidence review, source citations, and execution status. AI output cannot change the score or risk limits.
- Automated tests.
- Automatic retrieval of official NVIDIA and Coherent announcements alongside Alpaca news, with no additional API key and no dependence on OpenAI credits. Publication dates and sources are displayed separately. [Guide and limitations](docs/company-news.md)

## Run Locally

The **Market & Smart Money Intelligence (MSMI)** module is available at `/intelligence`. It includes official and optional sources, evidence history, explainable scores, local alerts, and historical event studies. See the [setup guide, required keys, and coverage limitations](docs/msmi.md) and the [architecture and implementation plan](docs/msmi-plan.md). Automatic monitoring is off by default. Paid sources require configured access before they can be used.

Requires Python 3.11 or later.

```bash
cd financial-agent-mvp
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .venv\Scripts\Activate.ps1
pip install -r requirements.txt
# Optional: regenerate the bundled synthetic fixtures
# python scripts/generate_demo.py
python -m uvicorn app.server:app --host 127.0.0.1 --port 8000
```

Open the [main dashboard](http://127.0.0.1:8000) in your browser.

API documentation: [Interactive API docs](http://127.0.0.1:8000/docs).

`requirements.txt` installs the `tzdata` timezone database for Windows.

API tests use temporary files and mocked provider responses.

```bash
python -m pytest -q
```

## Run from the CLI (No Browser Required)

```bash
python -m app.cli --symbol NVDA --mode demo
python -m app.cli --symbol NVDA --mode imported --capital 5000 --max-loss 200
```

## Data Sources

- All `data/demo/*.csv` files and demo text are **synthetic and fictional**, provided only to demonstrate the software.
- **Provider** mode retrieves historical Alpaca data using account credentials and a conservative publication delay. See the [market data guide](docs/market-data.md) for credential setup, feed coverage, and validation rules.
- Import data through the web interface, or save files at `data/imported/SYMBOL.csv` using the required format below.
- Required columns: `timestamp,open,high,low,close,volume`. Timestamps must use ISO 8601 and include a timezone.
- Candles must be **daily, completed, and in chronological order**. The application checks ordering. The importer is responsible for confirming candle completeness, trading sessions, and source authenticity.
- Optional news and fundamentals can be supplied through `data/imported/news.json` and `data/imported/fundamentals.json`, respectively, using the demo files as format examples. These remain user-supplied data.

## Configure AI Research (Optional)

```bash
export OPENAI_API_KEY="your-key-here"
export OPENAI_MODEL="a-model-id-available-in-your-API-account"
# Windows PowerShell:
# $env:OPENAI_API_KEY="..."
# $env:OPENAI_MODEL="..."
```

To save these settings permanently, put `OPENAI_API_KEY=your-key-here` and `OPENAI_MODEL=your-model-id` in the local `.env` file at the project root. This file is excluded from Git. Nonempty server environment variables take precedence over values in the file. Restart the server after code changes, then enable **Optional AI news and earnings analysis with evidence review** in the dashboard. New AI interpretations are requested in English; exact source quotations are preserved. The integration uses the official SDK and Responses API. For the CLI, add `--llm`.

The news and earnings agents run in parallel. Cited values are then checked against the input data, and an independent agent reviews the interpretations. Unapproved findings are withheld, with an explanation. Missing credentials, an unconfigured model, or insufficient evidence produce explicit statuses; deterministic analysis continues to work. Do not put API keys in the repository or public files.

Sharing commercial provider data with the model is disabled by default. Configuration, request limits, estimated costs, and analytical limitations are described in the [Phase 4 AI research guide](docs/ai-research.md). Live OpenAI connectivity has not been verified by the automated tests; the end-to-end Demo test uses the real SDK with mocked responses.

## Architecture

The dashboard requests one report per symbol through FastAPI. The orchestrator loads the data and runs the technical, news, and earnings workers in parallel. The deterministic risk engine calculates a hypothetical position size, then the report's score and status are assigned. When AI research is enabled, two LLM analysts and an independent evidence review stage run, and their results are appended to the report. Final synthesis is rule-based. Users can separately record a simulated buy or sell in the local SQLite journal.

- [Baseline architecture at the end of Phase 1](docs/current-architecture.md)
- [Phase 2 market data architecture and configuration](docs/market-data.md)
- [Phase 3 news, SEC filings, and earnings](docs/company-research.md)
- [Official company website news: NVDA and COHR](docs/company-news.md)
- [Alpha Vantage earnings, consensus, and free API key setup](docs/alpha-vantage.md)
- [Phase 4 AI agents and configuration](docs/ai-research.md)
- [Target architecture and diagram](docs/target-architecture.md)
- [Development roadmap](docs/development-roadmap.md)

## Current Limitations

- Demo data is fictional. Imported data is supplied by the user, and the application does not verify its source. These two modes use a freshness threshold of four calendar days. Provider mode checks freshness against the trading session and the latest expected completed minute.
- In Provider mode, company news, SEC filings, earnings calendars, results, analyst consensus, and management guidance depend on source availability and access. See the [news and earnings guide](docs/company-research.md) for configuration and coverage limitations. Demo and Imported modes continue to read local data.
- Daily data alone is insufficient for session VWAP or time-adjusted intraday RVOL.
- Scores are based on research rules. Stops, targets, and position sizes are educational estimates.
- The paper journal records the latest candle's closing price. Execution simulation, position management, P&L tracking, and full trading strategy backtesting remain on the roadmap.
- The application is designed to run locally at `127.0.0.1`. The API has no authentication and no brokerage connection.
