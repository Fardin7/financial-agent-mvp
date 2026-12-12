"""Deterministic category analysts. Scores are heuristics, never probabilities."""
from collections import defaultdict
from datetime import datetime
import math
import re
from urllib.parse import urlsplit, urlunsplit

from .models import Category, Event, Settings, Verification, now
from ..datasource import normalize_symbol


def canonical(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def deduplicate(rows):
    groups, aliases = {}, {}
    for row in rows:
        # Common original URL / explicit claim key collapses syndication; title matching is conservative.
        title = re.sub(r"\W+", "", row["headline"].casefold())
        stamp = row.get("event_date") or row.get("publication_date") or (row.get("published_at") or "")[:10]
        primary = row.get("original_event_key") or canonical(row.get("original_document_url") or row["source_url"])
        # A provider dataset URL is not an article identity.
        if row["source_id"] in ("quiver", "whalewisdom", "unusual_whales") or row["event_type"] in ("insider_transaction", "13f_holding"):
            primary = row["event_id"]
        transaction = row["event_type"] in ("insider_transaction", "13f_holding", "political_transaction", "options_flow")
        key = aliases.get(primary) or (None if transaction else aliases.get((title, stamp, row["category"]))) or row["event_id"]
        aliases[primary] = key
        if not transaction:
            aliases[(title, stamp, row["category"])] = key
        if key not in groups:
            groups[key] = {**row, "duplicate_event_ids": [], "evidence": list(row["evidence"])}
        else:
            old = groups[key]
            evidence = list({(e["source_id"], e["url"], e["claim"]): e for e in old["evidence"] + row["evidence"]}.values())[:30]
            ids = old["duplicate_event_ids"] + [row["event_id"]]
            if row.get("authenticated") and not old.get("authenticated"):
                groups[key] = {**row, "duplicate_event_ids": ids, "evidence": evidence}
            else:
                old.update(duplicate_event_ids=ids, evidence=evidence)
    return list(groups.values())


def verify(event):
    if event.verification_status in (Verification.CORRECTED, Verification.RETRACTED, Verification.DISPUTED):
        return event.verification_status
    if event.claim_type == "rumor":
        return Verification.RUMOR
    if event.authenticated:
        # A direct statement establishes only that the statement/disclosure was made.
        return Verification.OFFICIAL if event.official and event.claim_type == "fact" else Verification.DIRECT
    independent = {e.publisher_family for e in event.evidence if e.authenticated and e.publisher_family and not e.original_id}
    return Verification.CORROBORATED if len(independent) >= 2 else Verification.SINGLE


def analyze_event(row, settings=None, at=None, ticker=None):
    settings, at = settings or Settings(), at or now()
    event = Event.model_validate({k: v for k, v in row.items() if k in Event.model_fields})
    status = verify(event)
    flags = list(event.risk_flags)
    transaction_day = event.event_date or (event.event_occurred_at.date() if event.event_occurred_at else event.reporting_period_end)
    publication_day = event.publication_date or (event.published_at.date() if event.published_at else event.filing_date)
    event_age = max(0, (at.date() - transaction_day).days) if transaction_day else None
    disclosure_age = max(0, (at.date() - publication_day).days) if publication_day else None
    lag = (publication_day - transaction_day).days if publication_day and transaction_day else None
    if lag is not None and lag < 0:
        flags.append("Publication precedes reported event; check date semantics.")
        lag = None
    if event_age is not None and event.category in (Category.CONGRESS, Category.INSTITUTIONS, Category.INSIDERS):
        age = max(event_age, disclosure_age or 0)
    else:
        age = disclosure_age
    freshness = round(100 * math.exp(-age / settings.freshness_days[event.category]), 2) if age is not None else None
    future_publication = publication_day is not None and publication_day > at.date()
    if future_publication:
        freshness = None
        flags.append("Reported publication is in the future; not usable as available evidence.")
    sentiment = None
    code = (event.transaction_code or "").upper()
    transaction = (event.transaction_type or "").casefold()
    if event.category == Category.INSIDERS:
        if code in ("F", "A", "M", "G"):
            sentiment = 0
            flags.append("Tax, compensation, exercise or gift transaction; no directional trading inference.")
        elif code == "P" and not event.planned_trade and event.instrument_type == "equity":
            sentiment = 40
            flags.append("Reported open-market purchase; motivation and future returns remain unknown.")
        elif code == "S":
            flags.append("A sale alone does not establish a bearish view.")
    elif event.category == Category.CONGRESS:
        if event.actual_transaction_owner and "purchase" in transaction:
            sentiment = 20
        flags.append("Historical disclosed activity; retain actual owner and amount range; no inference of wrongdoing.")
    elif event.category == Category.INSTITUTIONS:
        flags.append("13F is a historical snapshot; puts are not proof of an unhedged direct short; missing holdings are not confirmed sales.")
    elif event.category == Category.POSITIONING:
        flags.append("Short-sale volume differs from short interest. Options volume and off-exchange prints do not establish investor intent.")
    elif event.category == Category.SENTIMENT and event.claim_type == "announced_position" and event.authenticated:
        sentiment = -45 if event.position_direction == "short" else 45 if event.position_direction == "long" else None
        flags.append("Authenticated statement about a position; brokerage execution is not independently verified.")
    elif event.authenticated and event.reported_sentiment is not None:
        sentiment = event.reported_sentiment
        flags.append("Direction is an attributed assessment, not a measured future return.")
    if event.claim_type in ("rumor", "intention", "proposed_transaction"):
        flags.append("Claim does not establish an executed transaction or confirmed event.")
        sentiment = None if event.reported_sentiment is None else event.reported_sentiment
    if event.provenance == "IMPORTED":
        flags.append("User-supplied evidence; authentication is not independently established.")
    if status in (Verification.RETRACTED, Verification.DISPUTED):
        sentiment = None
    indirect = bool(ticker and ticker != event.ticker and ticker in event.related_tickers)
    if indirect:
        sentiment = None
        flags.append("Relationship establishes potential indirect exposure, not the same directional effect as the primary company.")
    independence = {e.publisher_family for e in event.evidence if e.authenticated and e.publisher_family and not e.original_id}
    materiality = event.materiality
    if materiality is None and event.authenticated:
        if event.category == Category.INSIDERS and code == "P" and not event.planned_trade:
            value = event.transaction_value_min
            materiality = 85 if value is not None and value >= 1_000_000 else 70 if value is not None and value >= 100_000 else None
            if materiality is not None:
                flags.append("Materiality uses a fixed disclosed-purchase-size heuristic, not company-relative valuation.")
        elif event.category in (Category.NEWS, Category.MACRO):
            if re.search(r"\b(acquisition|merger|export restrictions|export controls|interest rate|fomc|guidance|quarter.*results)\b", event.headline, re.I):
                materiality = 70
                flags.append("Materiality is a headline-keyword heuristic; verify the full announcement.")
    components = {
        "credibility": 90 if event.official and event.authenticated else 70 if event.authenticated else 45,
        "verification": {Verification.OFFICIAL: 95, Verification.DIRECT: 85, Verification.CORROBORATED: 75,
                         Verification.SINGLE: 40, Verification.RUMOR: 10, Verification.DISPUTED: 10,
                         Verification.CORRECTED: 65, Verification.RETRACTED: 0}[status],
        "freshness": freshness,
        "relevance": 100 if ticker and event.ticker == ticker else 60 if ticker and ticker in event.related_tickers else 50 if event.category == Category.MACRO else 80 if not ticker else 0,
        "materiality": materiality,
        "corroboration": min(100, max(0, len(independence) - 1) * 50),
        "impact": materiality,
    }
    coverage = sum(settings.quality_weights[k] for k, v in components.items() if v is not None)
    quality = sum((v or 0) * settings.quality_weights[k] / 100 for k, v in components.items())
    confidence = quality * coverage / 100
    if status in (Verification.RUMOR, Verification.DISPUTED, Verification.RETRACTED) or event.provenance == "IMPORTED":
        confidence = min(confidence, 25)
    if sentiment is None:
        flags.append("Directional evidence is insufficient; missing sentiment is not zero.")
    return {**row, "verification_status": status.value, "sentiment_score": sentiment, "quality_score": round(quality, 2),
            "confidence_score": round(confidence, 2), "coverage_score": coverage, "score_components": components,
            "freshness_score": freshness, "disclosure_delay_days": lag, "underlying_event_age_days": event_age,
            "public_disclosure_age_days": disclosure_age, "risk_flags": list(dict.fromkeys(flags))}


def related_effects(rows, relationships, at):
    result = []
    for row in rows:
        extra, evidence = [], []
        for relation in relationships:
            if (relation["subject"] in (row.get("ticker"), row.get("primary_entity")) and relation["relationship"] != "affiliation"
                    and relation["evidence"]["authenticated"] and (at - datetime.fromisoformat(relation["last_verified_at"])).days <= 180):
                try:
                    target = normalize_symbol(relation["target"])
                except ValueError:
                    continue
                extra.append(target)
                evidence.append({"ticker": relation["target"], "relationship": relation["relationship"],
                                 "source_url": relation["evidence"]["url"], "effect": "Potential indirect exposure; direction unestablished"})
        result.append({**row, "related_tickers": list(dict.fromkeys(row.get("related_tickers", []) + extra))[:30], "indirect_effects": evidence[:30]})
    return result


def consolidate(rows, settings=None, at=None, ticker=None, technical=None):
    settings, at = settings or Settings(), at or now()
    events = [analyze_event(r, settings, at, ticker) for r in deduplicate(rows)]
    groups = defaultdict(list)
    for event in events:
        groups[event["category"]].append(event)
    categories = {}
    for category in Category:
        group = groups[category]
        directional = [r for r in group if r["sentiment_score"] is not None and
                       r["verification_status"] in ("OFFICIALLY_CONFIRMED", "DIRECTLY_DISCLOSED", "CORROBORATED_REPORT", "CORRECTED") and
                       r["provenance"] != "IMPORTED" and (r["freshness_score"] or 0) >= 20]
        def average(key):
            values = [r[key] for r in group if r.get(key) is not None]
            return round(sum(values) / len(values), 2) if values else None
        categories[category.value] = {"events": len(group), "sentiment": round(sum(r["sentiment_score"] for r in directional) / len(directional), 2) if directional else None,
            "quality": average("quality_score"), "confidence": average("confidence_score"), "freshness": average("freshness_score"),
            "coverage": round(100 * len(directional) / len(group), 2) if group else 0,
            "status": "AVAILABLE" if group else "INSUFFICIENT_DATA"}
    available = [c for c in Category if categories[c]["events"]]
    direction = [c for c in Category if categories[c]["sentiment"] is not None]
    def weighted(key, cats):
        weight = sum(settings.category_weights[c] for c in cats)
        return round(sum(categories[c][key] * settings.category_weights[c] for c in cats) / weight, 2) if weight else None
    sentiment = weighted("sentiment", direction)
    positive = sorted([r for r in events if (r["sentiment_score"] or 0) > 0], key=lambda r: r["quality_score"], reverse=True)
    negative = sorted([r for r in events if (r["sentiment_score"] or 0) < 0], key=lambda r: r["quality_score"], reverse=True)
    conflicts = []
    if positive and negative:
        conflicts.append("Source-backed bullish and bearish assessments coexist; inspect the events rather than relying on the average.")
    technical_direction = (technical or {}).get("direction")
    if sentiment and ((sentiment > 0 and technical_direction == "bearish") or (sentiment < 0 and technical_direction == "bullish")):
        conflicts.append("Intelligence direction conflicts with deterministic technical analysis.")
    thesis = "INSUFFICIENT_DATA" if sentiment is None else "MIXED_EVIDENCE" if conflicts or abs(sentiment) <= 30 else "SUPPORTS_BULLISH_THESIS" if sentiment > 0 else "SUPPORTS_BEARISH_THESIS"
    return {"ticker": ticker, "analyzed_at": at.isoformat(), "status": thesis, "sentiment": sentiment,
        "quality": weighted("quality", available), "confidence": round((weighted("confidence", available) or 0) * sum(settings.category_weights[c] for c in available) / 100, 2) if available else None,
        "category_coverage": sum(settings.category_weights[c] for c in available),
        "directional_coverage": sum(settings.category_weights[c] for c in direction), "categories": categories,
        "main_bullish_catalyst": positive[0]["event_id"] if positive else None,
        "main_bearish_catalyst": negative[0]["event_id"] if negative else None,
        "conflicts": conflicts, "events": sorted(events, key=lambda r: r["quality_score"], reverse=True),
        "technical_context": technical, "uncertainties": ["Coverage is limited to enabled sources and retained history.",
          "Source authenticity confirms only what the disclosure establishes; scores are uncalibrated heuristics.",
          "A confirmed opportunity still requires price, volume, sector, volatility and risk/reward checks."],
        "trading_implications": {"thesis": thesis, "confirmed_trade": False,
          "confirmation_needed": ["Current price structure and volume", "Sector and market confirmation", "Risk/reward and gap risk"],
          "invalidation": "A correction, contradictory primary evidence or failure of technical/risk conditions invalidates the thesis.",
          "priced_in": "Unknown without aligned price evidence; a price response alone is inconclusive."}}
