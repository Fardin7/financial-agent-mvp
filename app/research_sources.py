"""Source contracts and read-only HTTP access for company research."""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from . import alpaca_credentials


def utcnow():
    return datetime.now(timezone.utc)


def timestamp(value):
    try:
        dt = datetime.fromisoformat(value)
        if dt.utcoffset() is not None:
            return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def number(value):
    if type(value) in (int, float) and math.isfinite(value):
        return value
    return None


class SourceError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@dataclass
class Batch:
    records: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def collect(source, fetch):
    try:
        batch = fetch()
        state = "available" if batch.records else "empty"
        if batch.warnings:
            state = "partial"
    except SourceError as exc:
        batch, state = Batch(warnings=[str(exc)]), exc.status
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, OverflowError):
        batch, state = Batch(warnings=["Invalid provider response."]), "invalid_data"
    checked = utcnow().isoformat()
    for record in batch.records:
        record.update(provider=source, provenance="PROVIDER-SOURCED")
        record.setdefault("retrieved_at", checked)
    return batch.records, {"provider": source, "status": state, "checked_at": checked, "warnings": batch.warnings}


def request_json(url, headers, params=None):
    try:
        response = httpx.get(url, headers=headers, params=params, timeout=8, follow_redirects=False)
    except httpx.HTTPError:
        raise SourceError("unavailable", "Provider connection failed.") from None
    if response.status_code == 429:
        raise SourceError("rate_limited", "Provider rate limit reached.")
    if response.status_code in (401, 403):
        raise SourceError("access_denied", "Provider denied access. Check credentials and entitlements.")
    if response.status_code != 200:
        raise SourceError("unavailable", f"Provider returned HTTP {response.status_code}.")
    return response.json()


class NewsProvider(Protocol):
    def articles(self, symbol: str, start: date, end: date) -> Batch: ...


class EarningsProvider(Protocol):
    def calendar(self, symbol: str, start: date, end: date) -> Batch: ...
    def guidance(self, symbol: str, start: date, end: date) -> Batch: ...
    def research(self, symbol: str, start: date, end: date) -> tuple[list[dict], list[dict]]: ...


class AlpacaNews:
    def articles(self, symbol, start, end):
        key, secret = alpaca_credentials()
        if not key or not secret:
            raise SourceError("unconfigured", "Alpaca News requires Alpaca API credentials.")
        headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
        now = utcnow()
        params = {"symbols": symbol, "start": f"{start}T00:00:00Z",
                  "end": min(f"{end}T23:59:59.999999+00:00", now.isoformat()),
                  "sort": "desc", "limit": 50, "include_content": "false"}
        result = Batch()
        ids, urls, titles, tokens = set(), set(), set(), set()
        for _ in range(4):
            try:
                page = request_json("https://data.alpaca.markets/v1beta1/news", headers, params)
            except SourceError as exc:
                if not result.records:
                    raise
                result.warnings.append(f"Incomplete news retrieval ({exc.status}): {exc}")
                break
            if not isinstance(page["news"], list):
                raise ValueError("Invalid article list")
            for row in page["news"]:
                published = timestamp(row.get("created_at"))
                if symbol not in (row.get("symbols") or []):
                    continue
                if published and (not start <= published.date() <= end or published > now):
                    continue
                title = (row.get("headline") or "").strip()
                source = (row.get("source") or "").strip()
                url = urlsplit(row.get("url") or "")
                if not (published and title and source and url.scheme in ("https", "http") and url.hostname):
                    if "Skipped incomplete article metadata." not in result.warnings:
                        result.warnings.append("Skipped incomplete article metadata.")
                    continue
                query = [(k, v) for k, v in parse_qsl(url.query) if not k.lower().startswith("utm_")]
                canonical = urlunsplit((url.scheme, url.netloc.lower(), url.path.rstrip("/"), urlencode(query), ""))
                headline = (published.date(), tuple(re.findall(r"\w+", title.casefold())))
                article_id = row.get("id")
                duplicate = canonical in urls or headline in titles or (article_id is not None and article_id in ids)
                urls.add(canonical)
                titles.add(headline)
                ids.add(article_id)
                if not duplicate:
                    result.records.append({"kind": "article", "symbol": symbol, "id": article_id,
                                           "title": title, "source_name": source, "source_url": row["url"],
                                           "published_at": published.isoformat()})
            token = page.get("next_page_token")
            if not token:
                break
            if token in tokens:
                result.warnings.append("Repeated news page token; coverage is incomplete.")
                break
            tokens.add(token)
            params["page_token"] = token
        else:
            result.warnings.append("News page limit reached; coverage is incomplete.")
        result.records.sort(key=lambda r: r["published_at"], reverse=True)
        return result


class MassiveEarnings:
    """Benzinga's paired actuals/estimates and company guidance through Massive."""
    def _records(self, kind, symbol, start, end):
        key = os.getenv("MASSIVE_API_KEY")
        if not key:
            raise SourceError("unconfigured", "MASSIVE_API_KEY and the relevant Benzinga entitlement are required.")
        url = f"https://api.massive.com/benzinga/v1/{kind}"
        params = {"ticker": symbol, "date.gte": str(start), "date.lte": str(end), "limit": 100, "sort": "date.desc"}
        page = request_json(url, {"Authorization": f"Bearer {key}"}, params)
        if page.get("status") != "OK" or not isinstance(page["results"], list):
            raise ValueError("Invalid financial calendar response")
        result = Batch()
        if page.get("next_url"):
            result.warnings.append("Showing the first 100 provider records.")
        for row in page["results"]:
            if row.get("ticker") != symbol or not start <= date.fromisoformat(row["date"]) <= end:
                continue
            record = {k: row.get(k) for k in ("benzinga_id", "date", "time", "fiscal_year", "fiscal_period",
                                              "currency", "eps_method", "revenue_method", "last_updated")}
            record.update(kind=kind, symbol=symbol, source_name="Benzinga via Massive",
                          source_url=url + "?" + urlencode({"ticker": symbol, "date": row["date"]}))
            if kind == "earnings":
                record["date_status"] = row.get("date_status") if row.get("date_status") in ("confirmed", "projected") else "unknown"
                for metric in ("eps", "revenue"):
                    for prefix in ("actual", "estimated", "previous"):
                        key_name = f"{prefix}_{metric}"
                        record[key_name] = number(row.get(key_name))
            else:
                record["release_type"] = row.get("release_type")
                for metric in ("eps", "revenue"):
                    for bound in ("min", "max"):
                        key_name = f"{bound}_{metric}_guidance"
                        record[key_name] = number(row.get(key_name))
            result.records.append(record)
        return result

    def calendar(self, symbol, start, end):
        return self._records("earnings", symbol, start, end)

    def guidance(self, symbol, start, end):
        return self._records("guidance", symbol, start, end)

    def research(self, symbol, start, end):
        events, calendar = collect("Massive / Benzinga Earnings", lambda: self.calendar(symbol, start, end))
        guidance, guide = collect("Massive / Benzinga Guidance",
                                  lambda: self.guidance(symbol, start, min(end, utcnow().date())))
        return events + guidance, [calendar, guide]
