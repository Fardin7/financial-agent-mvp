"""Deterministic research assessments. Each source can fail independently."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from math import isfinite
import re

from .edgar import edgar
from . import local_settings
from .alphavantage import AlphaVantageEarnings
from .company_news import OfficialCompanyNews
from .research_sources import AlpacaNews, EarningsProvider, MassiveEarnings, NewsProvider, SourceError, collect, utcnow


def source_result(records, sources, assessment="insufficient_evidence"):
    reasons = [f"{s['provider']}: {w}" for s in sources for w in s["warnings"]]
    if records:
        status = "available" if all(s["status"] == "available" for s in sources) else "partial"
    else:
        status = "unavailable"
    return {"status": status, "score": None, "reasons": reasons,
            "metrics": {"assessment": assessment, "sources": sources}, "evidence": records}


def news_report(symbol, start=None, end=None, provider: NewsProvider | None = None,
                company_provider: NewsProvider | None = None):
    today = utcnow().date()
    explicit_dates = start is not None or end is not None
    end = end or today
    start = start or end - timedelta(days=6)
    if start > end or end > today or (end - start).days > 90:
        raise ValueError("News dates must form a past or current UTC interval of at most 91 days.")
    provider = provider or AlpacaNews()
    company_provider = company_provider or OfficialCompanyNews()
    official_start = start if explicit_dates else end - timedelta(days=89)
    with ThreadPoolExecutor(max_workers=2) as pool:
        media_task = pool.submit(collect, "Alpaca News", lambda: provider.articles(symbol, start, end))
        official_task = pool.submit(collect, "Official Company News",
                                    lambda: company_provider.articles(symbol, official_start, end))
        articles, source = media_task.result()
        official, official_source = official_task.result()
    # Prefer the original announcement when the same story also arrives through Alpaca.
    def identity(row):
        return (re.sub(r"\W+", "", row.get("title", "").casefold()),
                (row.get("published_at") or row.get("published_date") or "")[:10])
    urls = {r["source_url"].split("?")[0].rstrip("/") for r in official}
    identities = {identity(r) for r in official}
    articles = [r for r in articles if r["source_url"].split("?")[0].rstrip("/") not in urls
                and identity(r) not in identities]
    result = source_result(articles + official, [source, official_source])
    result["metrics"].update(articles=len(articles) + len(official), media_articles=len(articles),
                             official_announcements=len(official), start=str(start), end=str(end),
                             official_start=str(official_start), official_end=str(end))
    result["reasons"].append("Article metadata alone provides insufficient directional evidence.")
    result["reasons"].append("Official announcements are company-issued statements, not independent reporting. "
                             "Only headline metadata is retrieved; article bodies are not analyzed.")
    return result


def assess_earnings(records, today):
    grouped = defaultdict(list)
    for row in records:
        identity = ("period_end", row["period_end"]) if row.get("period_end") else (row["fiscal_year"], row["fiscal_period"])
        grouped[identity].append(row)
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


def configured_earnings():
    selected, alpha_key = local_settings("FINAGENTS_EARNINGS_PROVIDER", "ALPHAVANTAGE_API_KEY")
    selected = selected.lower() or ("alphavantage" if alpha_key else "massive")
    if selected == "alphavantage":
        return AlphaVantageEarnings()
    if selected == "massive":
        return MassiveEarnings()
    raise SourceError("invalid_configuration", "FINAGENTS_EARNINGS_PROVIDER must be alphavantage or massive.")


def earnings_report(symbol, provider: EarningsProvider | None = None):
    today = utcnow().date()
    start = today - timedelta(days=400)
    filings, sec = collect("SEC EDGAR", lambda: edgar.filings(symbol, today))
    try:
        provider = provider or configured_earnings()
        records, sources = provider.research(symbol, start, today + timedelta(days=120))
    except SourceError as exc:
        records, sources = [], [{"provider": "Earnings configuration", "status": exc.status,
                                 "checked_at": utcnow().isoformat(), "warnings": [str(exc)]}]
    events = [row for row in records if row["kind"] == "earnings"]
    events.sort(key=lambda row: row["date"], reverse=True)
    warnings = assess_earnings(events, today)
    latest = next((r for r in events if r["date"] <= str(today)
                   and (r["actual_eps"] is not None or r["actual_revenue"] is not None)), None)
    result = source_result(events + [r for r in records if r["kind"] != "earnings"] + filings, sources + [sec],
                           latest["assessment"] if latest else "insufficient_evidence")
    result["reasons"].extend(warnings)
    for metric in ("eps", "revenue"):
        if not latest or latest[f"estimated_{metric}"] is None:
            result["reasons"].append(f"{metric.upper()} consensus is unavailable for the latest reported result.")
    if latest and latest["stale"]:
        result["reasons"].append("The latest reported result is older than 120 days.")
    if isinstance(provider, AlphaVantageEarnings):
        result["reasons"].append("Alpha Vantage statements and estimate snapshots are displayed separately; "
                                 "no historical revenue surprise is inferred from a current estimate.")
    return result
