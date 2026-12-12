"""Documented read-only connectors; one failure does not invalidate other sources."""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import base64
import hmac
import json
import math
import re
from typing import Protocol
from xml.etree import ElementTree as ET

from .. import local_settings
from ..company_news import OfficialCompanyNews, SITES
from ..research_sources import AlpacaNews, SourceError, timestamp
from .models import Category, Event, Evidence, Settings, Verification, event_id, now
from .registry import SOURCES, access
from .transport import request


@dataclass
class Result:
    events: list[Event] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class Connector(Protocol):
    source_id: str
    def fetch(self, tickers: list[str], since: datetime, settings: Settings) -> Result: ...


def numeric(value):
    try:
        if isinstance(value, bool) or value is None:
            return None
        v = float(str(value).replace(",", ""))
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def make(source, record, headline, url, category, **fields):
    spec = SOURCES[source]
    verified = fields.pop("authenticated", spec.official)
    original = fields.get("original_document_url") or url
    return Event(event_id=event_id(source, str(record)), source_record_id=str(record), event_type=fields.pop("event_type", "announcement"),
                 category=category, headline=headline[:600], source_id=source, source_name=spec.name,
                 source_url=url, official=spec.official, authenticated=verified,
                 verification_status=fields.pop("verification_status", Verification.DIRECT if verified else Verification.SINGLE),
                 evidence=[Evidence(source_id=source, url=original, claim=headline[:600], original_id=str(record),
                                    publisher_family=source, authenticated=verified)], **fields)


def safe_rows(rows):
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise SourceError("invalid_data", "Expected a list of provider records.")
    return rows[:500]


def xml(text):
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I) or "\x00" in text:
        raise SourceError("invalid_data", "Unsafe XML declarations rejected.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise SourceError("invalid_data", "Invalid XML source.") from None
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    return root


class NewsConnector:
    def __init__(self, source_id):
        self.source_id = source_id

    def fetch(self, tickers, since, settings):
        access(self.source_id)
        result = Result()
        provider = OfficialCompanyNews() if self.source_id == "company" else AlpacaNews()
        for ticker in tickers:
            if self.source_id == "company" and ticker not in SITES:
                result.warnings.append(f"{ticker}: no official newsroom reader registered.")
                continue
            try:
                batch = provider.articles(ticker, since.date(), now().date())
                result.warnings.extend(batch.warnings)
                for row in batch.records:
                    published = timestamp(row.get("published_at"))
                    result.events.append(make(self.source_id, row.get("id") or row["source_url"], row["title"], row["source_url"], Category.NEWS,
                        ticker=ticker, publication_date=day(row.get("published_date") or row.get("published_at")),
                        published_at=published, first_available_at=published, date_precision="instant" if published else "day",
                        original_document_url=row["source_url"], primary_entity=ticker,
                        risk_flags=["Headline metadata only; full article not reviewed."] + (["Company-issued statement, not independent journalism."] if self.source_id == "company" else [])))
            except SourceError as exc:
                result.warnings.append(f"{ticker}: {exc.status}: {exc}")
        return result


class FedConnector:
    source_id = "fed"

    def fetch(self, tickers, since, settings):
        root = xml(request("https://www.federalreserve.gov/feeds/press_all.xml", text=True))
        result = Result()
        from urllib.parse import urlsplit
        for item in root.findall("./channel/item")[:60]:
            title, url = item.findtext("title", ""), item.findtext("link", "")
            try:
                stamp = parsedate_to_datetime(item.findtext("pubDate", ""))
                if stamp.utcoffset() is None or urlsplit(url).hostname != "www.federalreserve.gov":
                    raise ValueError()
                if not since <= stamp <= now():
                    continue
                result.events.append(make("fed", url, title, url, Category.MACRO, published_at=stamp, first_available_at=stamp,
                    publication_date=stamp.date(), date_precision="instant", primary_entity="Federal Reserve",
                    verification_status=Verification.OFFICIAL, risk_flags=["Official release headline; policy text not parsed."]))
            except (ValueError, TypeError):
                result.warnings.append("Skipped release with invalid link or publication date.")
        return result


class FredConnector:
    source_id = "fred"

    def fetch(self, tickers, since, settings):
        key, = access("fred")
        result = Result()
        for series in settings.fred_series:
            payload = request("https://api.stlouisfed.org/fred/series/observations", params={"api_key": key,
                "file_type": "json", "series_id": series, "sort_order": "desc", "limit": 2}, ttl=3600)
            rows = safe_rows(payload.get("observations"))
            if not rows:
                continue
            latest = rows[0]
            actual = numeric(latest.get("value"))
            if actual is None:
                result.warnings.append(f"{series}: latest observation is missing.")
            result.events.append(make("fred", f"{series}:{latest['date']}", f"{series}: economic observation", f"https://fred.stlouisfed.org/series/{series}",
                Category.MACRO, event_type="economic_observation", event_date=day(latest["date"]), primary_entity=series,
                facts={"actual": actual, "previous": numeric(rows[1].get("value")) if len(rows) > 1 else None,
                       "consensus": None, "surprise": None, "vintage_start": latest.get("realtime_start"),
                       "units": "Series-native units; not normalized across series"},
                risk_flags=["Observation period is not publication time; original release time and consensus unavailable.",
                            "Current vintage may revise earlier observations; historical replay uses local observation time."],
                verification_status=Verification.OFFICIAL))
        return result


class CisaConnector:
    source_id = "cisa"

    def fetch(self, tickers, since, settings):
        url = "https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json"
        payload = request(url, ttl=3600)
        if not isinstance(payload.get("vulnerabilities"), list):
            raise SourceError("invalid_data", "Invalid CISA catalog")
        result = Result()
        for row in sorted(payload["vulnerabilities"], key=lambda r: r.get("dateAdded", ""), reverse=True):
            added = day(row.get("dateAdded"))
            cve = row.get("cveID", "")
            if not added or not since.date() <= added <= now().date() or not re.fullmatch(r"CVE-\d{4}-\d{4,19}", cve):
                continue
            result.events.append(make("cisa", cve, f"{cve}: {row['vulnerabilityName']}",
                "https://www.cisa.gov/known-exploited-vulnerabilities-catalog", Category.INDUSTRY,
                event_type="known_exploited_vulnerability", primary_entity=row.get("vendorProject"), sector="CYBERSECURITY",
                publication_date=added, date_precision="day", verification_status=Verification.OFFICIAL,
                original_document_url=f"https://www.cve.org/CVERecord?id={cve}", original_event_key=cve,
                facts={"product": row.get("product"), "catalog_date_added": str(added), "due_date": row.get("dueDate"),
                       "ransomware_use": row.get("knownRansomwareCampaignUse")},
                risk_flags=["Catalog entry confirms known exploitation; revenue impact, ticker exposure and original disclosure time are not established."]))
            if len(result.events) >= 100:
                result.warnings.append("CISA result bounded to 100 recent catalog additions.")
                break
        return result


class QuiverConnector:
    source_id = "quiver"

    def fetch(self, tickers, since, settings):
        key, = access("quiver")
        headers = {"Authorization": f"Bearer {key}"}
        result = Result()
        political, = local_settings("MSMI_POLITICAL_USE_CONFIRMED")
        if political.lower() == "true":
            rows = safe_rows(request("https://api.quiverquant.com/beta/live/congresstrading", headers=headers, ttl=3600))
            for row in rows:
                if row.get("Ticker") not in tickers:
                    continue
                happened, reported = day(row.get("TransactionDate")), day(row.get("ReportDate"))
                if reported and reported < since.date():
                    continue
                # Amount is a provider lower bound, never an exact transaction value.
                amounts = re.findall(r"\d[\d,]*", str(row.get("Range", "")))
                lo, hi = (numeric(amounts[0]), numeric(amounts[1])) if len(amounts) == 2 else (None, None)
                identity = "|".join(str(row.get(k, "")) for k in ("BioGuideID", "Representative", "Ticker", "TransactionDate", "Transaction", "Range", "ReportDate"))
                result.events.append(make("quiver", identity, f"Disclosed {row.get('Transaction', 'transaction')} involving {row['Ticker']}",
                    "https://www.quiverquant.com/congresstrading/", Category.CONGRESS, event_type="political_transaction",
                    ticker=row["Ticker"], primary_entity=row.get("Representative"), actual_transaction_owner=None,
                    entity_role="Disclosing official; transaction owner not supplied by this endpoint",
                    transaction_type=row.get("Transaction"), event_date=happened, publication_date=reported,
                    date_precision="day", transaction_value_min=lo, transaction_value_max=hi, transaction_currency="USD",
                    instrument_type=row.get("TickerType"), facts={"disclosed_range": str(row.get("Range", ""))},
                    risk_flags=["Owner and original filing link unavailable; do not attribute spouse/dependent trades to the official.",
                                "Historical disclosure; no inference of wrongdoing or confidential information."]))
        else:
            result.warnings.append("Political collection disabled: applicable disclosure-use confirmation is missing.")
        rows = safe_rows(request("https://api.quiverquant.com/beta/live/sec13f", headers=headers, ttl=3600))
        for row in rows:
            if row.get("Ticker") not in tickers:
                continue
            period = day(row.get("ReportPeriod"))
            identity = "|".join(str(row.get(k, "")) for k in ("Fund", "CUSIP", "Class", "Put/Call", "ReportPeriod"))
            result.events.append(make("quiver", identity, f"{row.get('Fund', 'Manager')}: disclosed holding in {row['Ticker']}",
                "https://www.quiverquant.com/", Category.INSTITUTIONS, event_type="13f_holding", ticker=row["Ticker"],
                primary_entity=row.get("Fund"), company_name=row.get("Name"), reporting_period_end=period,
                filing_date=day(row.get("Date")), instrument_type=row.get("Put/Call") or row.get("Class"),
                shares=numeric(row.get("Shares")), claim_type="snapshot", facts={"cusip": row.get("CUSIP"), "vendor_value": numeric(row.get("Value"))},
                risk_flags=["Historical 13F snapshot; trade date, cost basis, corporate-action adjustments and original filing link are unavailable."]))
        return result


class UnusualWhalesConnector:
    source_id = "unusual_whales"

    def fetch(self, tickers, since, settings):
        key, = access(self.source_id)
        result = Result()
        for ticker in tickers:
            cursor = None
            for page in range(2):
                params = {"ticker_symbol": ticker, "limit": 50, "newer_than": str(int(since.timestamp()))}
                if cursor:
                    params["older_than"] = cursor
                payload = request("https://api.unusualwhales.com/api/option-trades/flow-alerts", headers={"Authorization": f"Bearer {key}"}, params=params)
                rows = safe_rows(payload.get("data"))
                for row in rows:
                    if row.get("ticker") != ticker:
                        continue
                    stamp = timestamp(row.get("created_at"))
                    if not stamp or not since <= stamp <= now():
                        continue
                    identity = str(row.get("id") or f"{ticker}:{row.get('option_chain')}:{row['created_at']}")
                    result.events.append(make(self.source_id, identity, f"{ticker}: reported {row.get('type', 'option')} flow alert",
                        "https://unusualwhales.com/flow", Category.POSITIONING, event_type="options_flow", ticker=ticker,
                        event_occurred_at=stamp, published_at=stamp, first_available_at=stamp, date_precision="instant",
                        instrument_type=row.get("type"), facts={k: numeric(row.get(k)) for k in
                            ("total_premium", "open_interest", "volume", "volume_oi_ratio", "iv", "total_size")},
                        risk_flags=["Options prints may be hedges, closing trades or spreads; direction and investor identity are unknown."]))
                if len(rows) < 50:
                    break
                stamp = timestamp(rows[-1].get("created_at"))
                new_cursor = str(int(stamp.timestamp())) if stamp else None
                if new_cursor == cursor or not new_cursor:
                    break
                cursor = new_cursor
            if len(rows) >= 50:
                result.warnings.append(f"{ticker}: bounded to two pages of option flow; coverage may be incomplete.")
        return result


class WhaleWisdomConnector:
    source_id = "whalewisdom"

    def fetch(self, tickers, since, settings):
        shared, secret = access(self.source_id)
        if not settings.whalewisdom_filer_ids:
            raise SourceError("configuration_required", "Set whalewisdom_filer_ids from the provider's filer directory.")
        args = json.dumps({"command": "holdings", "filer_ids": settings.whalewisdom_filer_ids,
                           "include_13d": 0, "limit": "500", "columns": [0, 1, 3, 4, 5, 14, 15, 16, 17]}, separators=(",", ":"))
        stamp = now().strftime("%Y-%m-%dT%H:%M:%SZ")
        signature = base64.b64encode(hmac.digest(secret.encode(), (args + "\n" + stamp).encode(), "sha1")).decode()
        payload = request("https://whalewisdom.com/shell/command.json", params={"args": args,
            "api_shared_key": shared, "api_sig": signature, "timestamp": stamp}, ttl=3600)
        rows = safe_rows(payload if isinstance(payload, list) else payload.get("data"))
        result = Result(warnings=["WhaleWisdom response schema requires live entitlement validation; absent named fields are rejected."])
        for row in rows:
            if row.get("stock_ticker") not in tickers:
                continue
            identity = f"{row.get('filer_id')}:{row['stock_ticker']}:{row.get('source_date')}:{row.get('security_type')}"
            result.events.append(make(self.source_id, identity, f"{row.get('filer_name', 'Manager')}: reported holding in {row['stock_ticker']}",
                "https://whalewisdom.com/", Category.INSTITUTIONS, event_type="13f_holding", ticker=row["stock_ticker"],
                primary_entity=row.get("filer_name"), company_name=row.get("stock_name"), claim_type="snapshot",
                instrument_type=row.get("security_type"), shares=numeric(row.get("current_shares")),
                facts={"source_date": str(row.get("source_date", "")), "previous_shares": numeric(row.get("previous_shares"))},
                risk_flags=["Provider source date is not assumed to be publication or quarter-end; no inferred buy/sell timing."]))
        if len(rows) >= 500:
            result.warnings.append("Holdings response reached the 500-record bound.")
        return result
