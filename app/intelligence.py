"""Deterministic research assessments. Each source can fail independently."""
from collections import defaultdict
from datetime import date, timedelta
from math import isfinite
import re

from .edgar import edgar
from .research_sources import AlpacaNews, EarningsProvider, MassiveEarnings, NewsProvider, collect, utcnow


def source_result(records, sources, assessment="insufficient_evidence"):
    reasons = [f"{s['provider']}: {w}" for s in sources for w in s["warnings"]]
    if records:
        status = "available" if all(s["status"] == "available" for s in sources) else "partial"
    else:
        status = "unavailable"
    return {"status": status, "score": None, "reasons": reasons,
            "metrics": {"assessment": assessment, "sources": sources}, "evidence": records}


def news_report(symbol, start=None, end=None, provider: NewsProvider | None = None):
    today = utcnow().date()
    end = end or today
    start = start or end - timedelta(days=6)
    if start > end or end > today or (end - start).days > 90:
        raise ValueError("News dates must form a past or current UTC interval of at most 91 days.")
    provider = provider or AlpacaNews()
    articles, source = collect("Alpaca News", lambda: provider.articles(symbol, start, end))
    result = source_result(articles, [source])
    result["metrics"].update(articles=len(articles), start=str(start), end=str(end))
    result["reasons"].append("Article metadata alone provides insufficient directional evidence.")
    return result


def assess_earnings(records, today):
    grouped = defaultdict(list)
    for row in records:
        grouped[(row["fiscal_year"], row["fiscal_period"])].append(row)
    warnings = []
    for period, group in grouped.items():
        conflicting = len({tuple(row.get(k) for k in (
            "date", "currency", "eps_method", "revenue_method", "actual_eps", "estimated_eps",
            "actual_revenue", "estimated_revenue")) for row in group}) > 1
        if conflicting:
            warnings.append(f"Conflicting calendar records for {period[0]} {period[1]}.")
        for row in group:
            directions = []
            old = (today - date.fromisoformat(row["date"])).days > 120
            row["stale"] = old
            row["conflicting"] = conflicting
            currency = row.get("currency")
            period_valid = (type(period[0]) is int and period[0] > 0
                            and isinstance(period[1], str) and period[1].strip())
            for metric in ("eps", "revenue"):
                actual, estimate = row[f"actual_{metric}"], row[f"estimated_{metric}"]
                surprise = None
                methods = {"gaap", "adj", "ffo"} if metric == "eps" else {"gaap", "adj", "rental"}
                method = str(row.get(f"{metric}_method")).lower()
                if (not conflicting and period_valid and re.fullmatch("[A-Z]{3}", str(currency)) and method in methods
                        and row["date"] <= str(today) and actual is not None and estimate not in (None, 0)):
                    value = (actual - estimate) / abs(estimate) * 100
                    surprise = value if isfinite(value) else None
                row[f"{metric}_surprise_pct"] = surprise
                if surprise:
                    directions.append(1 if surprise > 0 else -1)
            row["assessment"] = "insufficient_evidence"
            if directions and not old:
                row["assessment"] = ("mixed_evidence" if min(directions) != max(directions)
                                     else "positive_evidence" if directions[0] > 0 else "negative_evidence")
    return warnings


def earnings_report(symbol, provider: EarningsProvider | None = None):
    today = utcnow().date()
    provider = provider or MassiveEarnings()
    start = today - timedelta(days=400)
    filings, sec = collect("SEC EDGAR", lambda: edgar.filings(symbol, today))
    events, calendar = collect("Massive / Benzinga Earnings",
                               lambda: provider.calendar(symbol, start, today + timedelta(days=120)))
    guidance, guide = collect("Massive / Benzinga Guidance", lambda: provider.guidance(symbol, start, today))
    events.sort(key=lambda row: row["date"], reverse=True)
    warnings = assess_earnings(events, today)
    latest = next((r for r in events if r["date"] <= str(today)
                   and (r["actual_eps"] is not None or r["actual_revenue"] is not None)), None)
    result = source_result(events + guidance + filings, [calendar, guide, sec],
                           latest["assessment"] if latest else "insufficient_evidence")
    result["reasons"].extend(warnings)
    for metric in ("eps", "revenue"):
        if not latest or latest[f"estimated_{metric}"] is None:
            result["reasons"].append(f"{metric.upper()} consensus is unavailable for the latest reported result.")
    if latest and latest["stale"]:
        result["reasons"].append("The latest reported result is older than 120 days.")
    return result
