"""Local-only MSMI API; no brokerage actions or secret-returning routes."""
from datetime import datetime
import json
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import Field

from .models import Category, Event, Model, Relationship, Settings, now
from .analysis import analyze_event, consolidate
from .evaluation import Study, event_study
from .registry import SOURCES
from .service import Intelligence, command
from .store import Store


def local_only(request: Request):
    if request.client and request.client.host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "MSMI is configured for local access only")
    origin = request.headers.get("origin")
    if request.method != "GET" and origin and (urlsplit(origin).netloc != request.url.netloc or urlsplit(origin).scheme != request.url.scheme):
        raise HTTPException(403, "Cross-origin changes are not allowed")


router = APIRouter(prefix="/api/msmi", tags=["Market & Smart Money Intelligence"], dependencies=[Depends(local_only)])


class ResearchRequest(Model):
    command: str = Field(default="START INTELLIGENCE", max_length=400)
    as_of: datetime | None = None
    llm: bool = False


class SyncRequest(Model):
    tickers: list[str] | None = Field(default=None, max_length=100)
    category: Category | None = None
    offset: int = Field(default=0, ge=0, le=100)


class ImportRequest(Model):
    event: Event


@router.get("/sources")
def sources():
    return Intelligence().sources()


@router.get("/settings")
def settings():
    return Store().settings().model_dump(mode="json")


@router.put("/settings")
def update_settings(data: Settings):
    if set(data.enabled_sources) - set(SOURCES):
        raise HTTPException(400, "Unknown source identifier")
    Store().save_settings(data)
    return data.model_dump(mode="json")


@router.post("/sync")
async def sync(data: SyncRequest):
    try:
        return await Intelligence().sync(data.tickers, data.category, data.offset)
    except ValueError:
        raise HTTPException(400, "Invalid synchronization scope") from None


@router.post("/research")
def research(data: ResearchRequest):
    intelligence = Intelligence()
    try:
        scope = command(data.command, intelligence.store.settings())
        cutoff = Event.utc(data.as_of) if data.as_of else None
        result = intelligence.report(scope["tickers"] if scope["scope"] != "MARKET" else None,
                                     scope["categories"], cutoff, llm=data.llm)
        result["scope"] = scope["scope"]
        return result
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/events")
def events(ticker: str | None = None, category: Category | None = None, sector: str | None = None,
           entity: str | None = None, source: str | None = None, verification: str | None = None,
           start: datetime | None = None, end: datetime | None = None, min_confidence: float = 0,
           min_materiality: float = 0, sentiment: str | None = None, as_of: datetime | None = None):
    try:
        cutoff = Event.utc(as_of) if as_of else now()
        lower = Event.utc(start) if start else None
        upper = Event.utc(end) if end else None
        if cutoff > now() or lower and upper and lower > upper:
            raise ValueError("Invalid date interval")
        store = Store()
        cfg = store.settings(cutoff) if as_of else store.settings()
        tickers = [ticker.upper()] if ticker else cfg.sectors.get(sector.upper(), []) if sector else []
        result = []
        for row in store.events(cutoff):
            if tickers and row["ticker"] not in tickers and not set(tickers) & set(row["related_tickers"]):
                continue
            if category and row["category"] != category or source and row["source_id"] != source:
                continue
            if entity and entity.casefold() not in " ".join(str(row.get(k) or "") for k in ("primary_entity", "actual_transaction_owner", "related_entities")).casefold():
                continue
            stamp = datetime.fromisoformat(row["known_at"])
            if lower and stamp < lower or upper and stamp > upper:
                continue
            scored = analyze_event(row, cfg, cutoff, ticker)
            if verification and scored["verification_status"] != verification or scored["confidence_score"] < min_confidence:
                continue
            measured_materiality = scored["score_components"]["materiality"]
            if min_materiality and (measured_materiality is None or measured_materiality < min_materiality):
                continue
            direction = scored["sentiment_score"]
            if sentiment == "bullish" and (direction is None or direction <= 30) or sentiment == "bearish" and (direction is None or direction >= -30):
                continue
            if sentiment == "unknown" and direction is not None:
                continue
            if sentiment == "neutral" and (direction is None or abs(direction) > 30):
                continue
            result.append(scored)
        return {"events": result, "date_filter": "local public-availability/observation time", "limit": 5000}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/events/{event_id}/revisions")
def revisions(event_id: str):
    return Store().revisions(event_id)


@router.post("/events/import")
def import_event(data: ImportRequest):
    event = data.event
    # Importers cannot claim connector-level authentication or bypass political-use gates.
    if event.category == Category.CONGRESS:
        from .. import local_settings
        confirmed, = local_settings("MSMI_POLITICAL_USE_CONFIRMED")
        if confirmed.lower() != "true":
            raise HTTPException(403, "Confirm applicable political disclosure-use permissions before import")
    event.source_id = "manual"
    event.authenticated = False
    event.official = False
    event.provenance = "IMPORTED"
    from .models import Verification, event_id
    event.event_id = event_id("manual", event.source_record_id)
    if event.verification_status not in (Verification.CORRECTED, Verification.RETRACTED, Verification.DISPUTED):
        event.verification_status = Verification.SINGLE
    for evidence in event.evidence:
        evidence.authenticated = False
    store = Store()
    version, changed = store.put(event)
    store.alert(event, version, analyze_event(event.model_dump(mode="json"))["quality_score"], store.settings())
    return {"event_id": event.event_id, "revision": version, "changed": changed, "provenance": "IMPORTED"}


@router.get("/relationships")
def relationships():
    return Store().relationships()


@router.post("/relationships")
def add_relationship(data: Relationship):
    if data.last_verified_at > now():
        raise HTTPException(400, "Relationship verification cannot be future-dated")
    Store().save_relationship(data)
    return {"status": "recorded", "note": "Relationship evidence and authentication are user-reviewed assertions."}


@router.get("/history/{kind}")
def history(kind: str):
    try:
        values = Store().history(kind)
        return [{**r, "payload": json.loads(r["payload"])} if "payload" in r else r for r in values]
    except ValueError:
        raise HTTPException(400, "Unknown history view") from None


@router.post("/evaluation")
def evaluation(data: Study):
    store = Store()
    # Score each retained version only at its availability time, not at today's date.
    rows = store.initial_events(data.evaluated_at)
    scored = [analyze_event(r, store.settings(datetime.fromisoformat(r["known_at"])), datetime.fromisoformat(r["known_at"]), data.ticker) for r in rows]
    return event_study(scored, data)


@router.post("/maintenance/prune")
def prune():
    store = Store()
    return store.prune(store.settings().retention_days)


@router.get("/demo")
def demo():
    from .connectors import make
    from datetime import timedelta
    stamp = now()
    examples = [make("company", "demo-1", "SIMULATED: company raises its demand outlook", "https://example.org/demo/outlook", Category.NEWS,
                     ticker="NVDA", reported_sentiment=65, materiality=80, publication_date=stamp.date(), published_at=stamp, provenance="SIMULATED"),
                make("sec", "demo-2", "SIMULATED: disclosed insider tax-withholding sale", "https://example.org/demo/insider", Category.INSIDERS,
                     ticker="NVDA", transaction_code="F", event_date=(stamp - timedelta(days=2)).date(), publication_date=stamp.date(), provenance="SIMULATED")]
    result = consolidate([e.model_dump(mode="json") for e in examples], ticker="NVDA", technical={"direction": "bearish"})
    return {"mode": "SIMULATED", "warning": "All sample events are fictional and are not saved to provider history.", "report": result}
