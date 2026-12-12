"""Bounded collection, command routing, reports and optional AI interpretation."""
import asyncio
from datetime import datetime, timedelta
import json
from time import perf_counter
from threading import Lock
from zoneinfo import ZoneInfo

from ..research_sources import SourceError
from ..datasource import normalize_symbol
from .. import local_settings
from ..ai_research import check_finding
from ..llm import configured_llm, LLMError, Meter, Draft, Review
from .analysis import analyze_event, consolidate, related_effects
from .connectors import NewsConnector, FedConnector, FredConnector, CisaConnector, QuiverConnector, UnusualWhalesConnector, WhaleWisdomConnector
from .sec import SecConnector
from .models import Category, Event, Settings, now
from .registry import SOURCES
from .store import Store

CONNECTORS = {"company": lambda: NewsConnector("company"), "alpaca": lambda: NewsConnector("alpaca"),
              "sec": SecConnector, "fed": FedConnector, "cisa": CisaConnector, "fred": FredConnector, "quiver": QuiverConnector,
              "unusual_whales": UnusualWhalesConnector, "whalewisdom": WhaleWisdomConnector}


def command(text, settings):
    words = text.upper().strip().split()
    if not words or words[0] != "START":
        raise ValueError("Use START INTELLIGENCE [ticker(s) or sector], START CONGRESS, START INSIDERS, START SHORTS, START MACRO, or START SMART MONEY")
    rest = " ".join(words[1:])
    categories = {"CONGRESS": [Category.CONGRESS], "INSTITUTIONS": [Category.INSTITUTIONS], "INSIDERS": [Category.INSIDERS],
                  "SENTIMENT": [Category.SENTIMENT], "SHORTS": [Category.POSITIONING], "BREAKING NEWS": [Category.NEWS],
                  "MACRO": [Category.MACRO], "SMART MONEY": [Category.CONGRESS, Category.INSTITUTIONS, Category.INSIDERS, Category.SENTIMENT, Category.POSITIONING]}
    if rest in categories:
        return {"tickers": settings.watchlist, "categories": categories[rest], "scope": rest}
    if len(words) < 2 or words[1] != "INTELLIGENCE":
        raise ValueError("Unknown research command")
    args = words[2:]
    if not args:
        return {"tickers": settings.watchlist, "categories": list(Category), "scope": "MARKET"}
    if len(args) == 1 and args[0] in settings.sectors:
        return {"tickers": settings.sectors[args[0]], "categories": list(Category), "scope": args[0]}
    if len(args) > 30:
        raise ValueError("At most 30 tickers per research command")
    return {"tickers": list(dict.fromkeys(normalize_symbol(t) for t in args)), "categories": list(Category), "scope": "STOCKS"}


_sync_lock = Lock()


class Intelligence:
    def __init__(self, store=None):
        self.store = store or Store()

    def sources(self):
        health = self.store.health()
        settings = self.store.settings()
        return [{**s.public(), "enabled": s.source_id in settings.enabled_sources,
                 "health": health.get(s.source_id, {"status": "not_checked", "last_successful_sync": None})} for s in SOURCES.values()]

    async def sync(self, tickers=None, category=None, offset=0):
        if not _sync_lock.acquire(blocking=False):
            raise ValueError("An intelligence synchronization is already running")
        try:
            return await self._sync(tickers, category, offset)
        finally:
            _sync_lock.release()

    async def _sync(self, tickers=None, category=None, offset=0):
        settings = self.store.settings()
        requested = list(dict.fromkeys(normalize_symbol(t) for t in (tickers or settings.watchlist)))
        # A visible rolling batch protects provider quotas on a market-wide watchlist.
        selected = requested[offset:offset + 5]
        if not selected:
            raise ValueError("No tickers in selected synchronization batch")
        before = self.store.health()
        gate = asyncio.Semaphore(3)
        since = now() - timedelta(days=89)

        async def run(source):
            async with gate:
                started = perf_counter()
                previous = before.get(source)
                if previous and previous["status"] in ("available", "partial", "empty", "rate_limited", "access_denied") and previous.get("tickers") == selected and (now() - datetime.fromisoformat(previous["checked_at"])).total_seconds() < SOURCES[source].min_interval:
                    return {"source": source, "status": "cached", "previous_status": previous["status"], "events": 0}
                try:
                    result = await asyncio.to_thread(CONNECTORS[source]().fetch, selected, since, settings)
                    changed = 0
                    for event in result.events:
                        if event.first_available_at and event.first_available_at > now():
                            result.warnings.append("Future public-availability timestamp omitted.")
                            continue
                        revision, fresh = self.store.put(event)
                        changed += int(fresh)
                        if fresh:
                            scored = analyze_event(event.model_dump(mode="json"), settings)
                            self.store.alert(event, revision, scored["quality_score"], settings, scored["score_components"]["materiality"])
                    status = "partial" if result.warnings else "available" if result.events else "empty"
                    details = {"events": len(result.events), "changed": changed, "warnings": result.warnings[:40], "tickers": selected}
                except SourceError as exc:
                    status, details = exc.status, {"events": 0, "warnings": [str(exc)], "tickers": selected}
                except Exception:
                    status, details = "invalid_data", {"events": 0, "warnings": ["Provider result rejected; no raw response or secrets logged."], "tickers": selected}
                details["duration_ms"] = round((perf_counter() - started) * 1000, 1)
                self.store.record_health(source, status, details)
                return {"source": source, "status": status, **details}

        selected_sources = [s for s in settings.enabled_sources if s in CONNECTORS and
                            (not category or category in SOURCES[s].categories)]
        results = await asyncio.gather(*(run(s) for s in selected_sources))
        report = {"started_at": now().isoformat(), "requested_tickers": requested, "synced_tickers": selected,
                  "next_offset": offset + len(selected) if offset + len(selected) < len(requested) else None,
                  "sources": results, "warning": "Bounded synchronization; market-wide coverage accumulates across batches. Provider absence is not evidence of no activity."}
        self.store.record_run(report)
        return report

    def report(self, tickers=None, categories=None, as_of=None, technical=None, llm=False, provider=None):
        at = as_of or now()
        if at > now():
            raise ValueError("Replay cutoff cannot be in the future")
        settings = self.store.settings(at) if as_of else self.store.settings()
        rows = related_effects(self.store.events(at), self.store.relationships(at), at)
        requested = tickers or settings.watchlist
        rows = [r for r in rows if (not categories or r["category"] in categories) and
                (r["ticker"] in requested or set(r["related_tickers"]) & set(requested) or r["category"] == "macro" or
                 (not r["ticker"] and not tickers))]
        reports = {}
        for ticker in requested:
            subset = [r for r in rows if r["ticker"] == ticker or ticker in r["related_tickers"] or r["category"] == "macro"]
            reports[ticker] = consolidate(subset, settings, at, ticker, (technical or {}).get(ticker))
        overall = consolidate(rows, settings, at)
        result = {"scope": "MARKET" if not tickers else "STOCKS", "as_of_utc": at.isoformat(),
                  "as_of_berlin": at.astimezone(ZoneInfo("Europe/Berlin")).isoformat(), "overall": overall,
                  "reports": reports, "sources": self.sources(), "replay": bool(as_of),
                  "history_warning": "Replay uses locally observed versions, not a reconstruction of uncollected historical knowledge."}
        if llm:
            if as_of:
                raise ValueError("LLM interpretation is disabled for historical replay; it is not a historical knowledge source")
            # One selected symbol per AI request; other reports stay deterministic.
            selected = requested[0]
            result["ai"] = ai_interpret(reports[selected], selected, provider)
        if not as_of:
            prior = self.store.history("score_history", 1)
            old = json.loads(prior[0]["payload"]).get("tickers", {}) if prior else {}
            result["sentiment_changes"] = {ticker: {"previous": old[ticker]["sentiment"], "current": report["sentiment"],
                 "difference": report["sentiment"] - old[ticker]["sentiment"]} for ticker, report in reports.items()
                 if ticker in old and old[ticker].get("sentiment") is not None and report["sentiment"] is not None}
            self.store.record_scores({"timestamp": at.isoformat(), "overall": {k: v for k, v in overall.items() if k != "events"},
                                     "tickers": {t: {k: v for k, v in r.items() if k != "events"} for t, r in reports.items()}})
        return result


def ai_interpret(report, ticker, provider=None):
    allowed, = local_settings("MSMI_LLM_SOURCES")
    allowed = {s.strip() for s in allowed.split(",")}
    packet, originals = {}, {}
    for event in report["events"]:
        if event["source_id"] not in ("sec", "company", "fed") and event["source_id"] not in allowed:
            continue
        if len(packet) >= 6:
            break
        ref = f"news-{len(packet) + 1}"
        packet[ref] = {"kind": "msmi_evidence", "title": event["headline"],
                       "comparison_note": "; ".join(event["risk_flags"])[:600], "source_name": event["source_name"],
                       "published_at": event.get("published_at"), "published_date": event.get("publication_date"),
                       "provenance": event["provenance"], "stale": (event.get("freshness_score") or 0) < 20}
        originals[ref] = event
    usage, review_usage = Meter(), Meter()
    result = {"status": "no_evidence", "findings": [], "warnings": [], "evidence": {k: {"event_id": v["event_id"], "source_url": v["source_url"]} for k, v in originals.items()},
              "note": "Optional reviewed interpretation of at most six headlines; cannot change scores, verification or risk."}
    owned = None
    try:
        if packet:
            if provider is None:
                owned = provider = configured_llm()
            draft = Draft.model_validate(provider.analyze("news_ai", ticker, "provider", packet, usage))
            if len(draft.findings) > 4:
                raise LLMError("invalid_output")
            pending = {}
            for i, finding in enumerate(draft.findings):
                issue = check_finding(finding, packet, originals, "provider", now().date())
                if issue:
                    result["warnings"].append(issue)
                else:
                    pending[str(i)] = finding
            if pending:
                review = Review.model_validate(provider.review({"evidence": packet, "findings": {k: f.model_dump() for k, f in pending.items()}}, review_usage))
                if len(review.verdicts) != len(pending) or {v.finding_id for v in review.verdicts} != set(pending):
                    raise LLMError("invalid_review")
                result["findings"] = [pending[v.finding_id].model_dump() for v in review.verdicts if v.decision == "supported"]
            result["status"] = "completed" if result["findings"] else "insufficient_evidence"
    except LLMError as exc:
        result.update(status=str(exc), findings=[])
    except Exception:
        result.update(status="invalid_output", findings=[])
    finally:
        if owned:
            owned.close()
        result["usage"] = usage.model_dump()
        result["review_usage"] = review_usage.model_dump()
    return result


async def monitor(stop):
    offset = 0
    last = None
    while not stop.is_set():
        intelligence = Intelligence()
        settings = intelligence.store.settings()
        if settings.monitor_enabled and (last is None or (now() - last).total_seconds() >= settings.poll_seconds):
            try:
                result = await intelligence.sync(offset=offset)
                offset = result["next_offset"] or 0
            except Exception:
                intelligence.store.record_health("monitor", "failed", {"warnings": ["Monitoring run failed; inspect configuration."]})
            last = now()
        try:
            await asyncio.wait_for(stop.wait(), timeout=10)
        except TimeoutError:
            pass
