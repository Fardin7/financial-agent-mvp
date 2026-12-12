# Phase 4: optional AI research

Phase 4 adds an OpenAI-backed News Analysis Agent, Earnings Intelligence Agent, and independent Evidence Review Agent. The existing technical/news/earnings workers and risk calculations still run first. AI research is opt-in and appends separate results; it cannot change the score, signal status, risk budget, indicators, or paper ledger. No broker execution is available.

## Implemented flow

```mermaid
flowchart TD
    UI["Dashboard or CLI: enable AI research"] --> ORCH["Existing orchestrator"]
    ORCH --> BASE["Deterministic workers, score and risk"]
    BASE --> REPORT["Base research report"]
    REPORT --> PACK["Bounded evidence packets and source-sharing filter"]
    PACK --> NEWS["LLM news specialist"]
    PACK --> EARN["LLM earnings specialist"]
    NEWS --> CHECK["Deterministic citation, value and date validation"]
    EARN --> CHECK
    CHECK --> REVIEW["Independent LLM evidence review"]
    REVIEW --> SYNTH["Rule-based synthesis of accepted findings"]
    SYNTH --> RESULT["Appended findings, sources, warnings and traces"]
    REPORT --> RESULT
```

The two specialists execute concurrently in two threads. Each receives only its own evidence through one read-only `read_evidence` tool. The host retrieves news, SEC metadata, earnings and guidance using the Phase 3 workers before the LLM runs. The tool exposes that retrieved snapshot; it cannot fetch arbitrary URLs, run code, modify limits, or write trades. This intentionally bounded workflow has no recursive research loop.

The independent review is a separate model call with its own instructions, no tools, both evidence packets and the proposed interpretations. It is independent of the specialist conversation, but uses the same configured model, so correlated mistakes remain possible. Final synthesis is deterministic aggregation of accepted interpretations, not another model call. Opposing bullish and bearish catalysts are flagged rather than resolved by inventing certainty.

Implementation: `app/llm.py` owns schemas and the provider protocol/SDK adapter; `app/ai_research.py` owns handoffs, validation, review and synthesis; `app/engine.py` appends the workflow after the base report. `app/static/app.js` displays results. The original one-call optional critique has been replaced.

Both dashboards use English labels and left-to-right layouts. New AI interpretations and review explanations are requested in English, while exact source quotations remain unchanged. Previously saved findings are not automatically translated. Display dates use English Gregorian formatting with the Europe/Berlin timezone.

## Configure and run

Install the updated requirements in the Python environment that runs the app:

```powershell
python -m pip install -r requirements.txt
$env:OPENAI_API_KEY = "your-api-key"
$env:OPENAI_MODEL = "a-model-id-available-in-your-API-account"
python -m uvicorn app.server:app --host 127.0.0.1 --port 8000
```

Set a model that supports Responses function calling and strict JSON-schema outputs. No model is silently selected. To persist the key and model across terminal sessions, put `OPENAI_API_KEY=your-api-key` and `OPENAI_MODEL=your-model-id` in the ignored repository-root `.env` file. These two settings are read at request time; nonempty process environment values take precedence. Other LLM tuning settings still use the process environment. Restart the server once after updating the Python code. Never put real keys in tracked source or documentation.

In the dashboard, select Demo, Imported or Provider, enter a symbol, and enable **تحلیل اختیاری اخبار و درآمد با هوش مصنوعی و بررسی شواهد** before running analysis. Without the checkbox, no OpenAI calls occur. Alternatives:

```powershell
python -m app.cli --symbol NVDA --mode demo --llm
# API: GET /api/analyze/NVDA?mode=demo&llm=true
```

| Setting | Default and bounds |
|---|---|
| `OPENAI_API_KEY` | Required for AI research; never returned in reports |
| `OPENAI_MODEL` | Required; explicit account-accessible model identifier |
| `FINAGENTS_LLM_TIMEOUT` | 15 seconds per HTTP operation; allowed 1–30 |
| `FINAGENTS_LLM_RETRIES` | 1; allowed 0 or 1; connection/timeouts and server errors only |
| `FINAGENTS_LLM_INPUT_USD_PER_M` | Optional nonnegative input price per million tokens |
| `FINAGENTS_LLM_OUTPUT_USD_PER_M` | Optional nonnegative output price per million tokens |
| `FINAGENTS_LLM_LICENSED_SOURCES` | Empty; optional comma-separated source names such as `alpaca,massive,alphavantage`. Read from the process environment or ignored `.env`; nonempty environment values take precedence. |

Source data sent to a model is a separate use from displaying it locally. Provider-mode Alpaca news and Massive/Benzinga earnings/guidance are excluded from AI packets by default. Set the relevant source names only when your access terms permit sharing the limited metadata with OpenAI. SEC filing metadata is available without this vendor opt-in. This setting records your configuration; it does not verify or grant a license. Demo and Imported evidence can be used with AI when requested, but retain their simulated/unverified provenance. Imported evidence is then sent to OpenAI.

Alpha Vantage is also supported as an earnings source. Its EPS history, statement actuals and current estimate snapshots remain distinct. Add `alphavantage` to the optional source-sharing list only when permitted by your access terms. See [the provider guide](alpha-vantage.md) for configuration and comparison limitations.

## Bounds and errors

- Each specialist can make one allowed tool call and two successful Responses requests; the reviewer makes one request. At most five logical requests, ten HTTP attempts with the default retry limit, two tool executions, and 1,800 output tokens per request are permitted per symbol. There are no retries for authentication failures, rate limits, malformed output or denied tools. Analyzing several symbols multiplies these limits.
- Requests use the official OpenAI SDK, explicit API endpoint, `store=False`, strict structured outputs, and disabled SDK retries so application limits are authoritative. The timeout controls transport operations, not a strict overall wall-clock deadline. Existing market/news retrieval has its own bounds.
- Packets contain at most six records per evidence kind. Only whitelisted primitive fields are sent; strings longer than 600 characters are omitted. Raw reports, risk settings, credentials, original URLs and full article/filing bodies are excluded. Source links are resolved locally from supplied record IDs. Truncation is reported.
- Unconfigured credentials/model, invalid configuration, unavailable SDK, timeouts, rate limits and other provider failures produce explicit statuses. No AI text is invented as a fallback. The deterministic report remains usable. A failed specialist does not discard successful independent research. A failed or incomplete review withholds the pending findings.
- Usage includes request/tool counts, input/output tokens and model identity. Cost is an estimate only when both prices are configured and token usage is complete; otherwise it is null. Failed attempts may be billable without returned usage. The simple estimate does not apply cached-token discounts or other billing adjustments.

## Evidence and outputs

Every reported agent has a typed host envelope: identifier, symbol, origin, status, assessment, evidence references, source timestamps, warnings, missing information, findings, usage and duration. Existing deterministic metric/evidence fields remain in the API. The host assigns identity and references; a model cannot redefine them.

Specialist outputs contain up to four conditional interpretations, company/sector scope, possible direction, limited confidence and exact citations. Each citation names a supplied record, an allowed field and its value. Numeric citations are matched deterministically using decimal equality. New numeric claims and URLs in interpretation text are rejected; new calculations belong in the deterministic data layer. A score or qualitative confidence is never presented as a probability of profit.

The host rejects unknown references, changed values, missing citations, conflicting/stale records, and Provider records without source links or publication/event dates. Age limits are 30 days for news, 400 days for filing metadata and 120 days for earnings/guidance; future earnings-calendar dates remain possible. Missing source dates in local fixtures are surfaced as a limitation. Source warnings and unresolved-data needs remain visible. The review rejects unsupported inferences, conflicts, stale information and requests more evidence where needed. Only `supported` findings enter the synthesis.

Evidence and model output are untrusted data. Prompts prohibit following embedded instructions; the only executable tool is the argument-free evidence reader, and schema validation rejects extra output fields. HTML is escaped in the dashboard and source links allow HTTP(S) only. These constraints prevent tools from acquiring trade/risk permissions; they do not prove every natural-language conclusion true. Human source inspection remains necessary, especially for indirect or written-out numeric claims.

## Coverage and remaining limitations

- Official NVIDIA and Coherent headline metadata can enter the opted-in news workflow without the commercial Alpaca sharing flag. Records carry company-issued attribution and publication date precision. This is not independent confirmation or full-release analysis; the same 30-day news freshness rule applies. See [official company news](company-news.md).

- News analysis uses retrieved headlines and metadata, not full article text. It cannot establish events absent from that evidence.
- SEC evidence currently consists of filing metadata and original links. Filing-body, exhibit and XBRL extraction were not added. Agents must not infer financial-statement contents from a filing title or form.
- Earnings comparisons depend on supplied compatible actual/consensus figures, fiscal periods, currencies and methodologies. Guidance and prior-period values are interpreted only when available. Missing consensus is not filled from SEC filings.
- Demo data stays fictional and Imported data stays unauthenticated. Enabling an LLM does not upgrade provenance. The base report's market freshness warnings still apply.
- Results and traces are returned in memory/API responses (and CLI output); no durable AI trace database was introduced. The existing SQLite paper journal is unchanged.
- Signal redesign, simulated position management and backtesting remain Phases 5 and 6.

## Validation

```powershell
python -B -m pytest -q -p no:cacheprovider
node --test tests/dashboard-ai.test.cjs
```

Python tests cover parallel handoffs, structured outputs, citations and numeric checks, stale/conflicting/missing evidence, source-sharing filters, failures, bounded retries/tools, malformed review, prompt-injection attempts and offline configuration. The Demo end-to-end test calls FastAPI with AI enabled and uses the real OpenAI SDK over `httpx.MockTransport`, exercising two specialists, their tools and independent review. It verifies unchanged deterministic score/risk/technical values. Node renderer tests check source links, dates, configuration errors and escaping; Node is only needed for these frontend tests, not for running the application.

**Live OpenAI connectivity and model quality have not been verified in this phase.** Automated validation is fully offline and does not require paid credentials. A configured account, compatible model and any required provider data-sharing permissions are still needed for live AI use.

API contract references: [OpenAI function calling](https://developers.openai.com/api/docs/guides/function-calling) and [structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs).
