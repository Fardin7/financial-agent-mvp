"""Bounded, metadata-only readers for explicitly registered official newsrooms."""
from copy import deepcopy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import re
from threading import Lock
from time import monotonic
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

import httpx

from .research_sources import Batch, SourceError, utcnow


# Add sites only after checking their official listing, format and access rules.
SITES = {
    "NVDA": ("NVIDIA Newsroom", "https://nvidianews.nvidia.com/rss.xml",
             {"nvidianews.nvidia.com", "blogs.nvidia.com"}, "rss"),
    "COHR": ("Coherent Newsroom", "https://www.coherent.com/company/newsroom/press-releases",
             {"www.coherent.com", "ir.coherent.com"}, "coherent"),
}
MAX_BYTES = 2_000_000
CACHE_SECONDS = 900
FAILURE_SECONDS = 60
_cache = {}
_locks = {symbol: Lock() for symbol in SITES}


def fetch_listing(url):
    """Only called with registry URLs. No redirects, credentials or article bodies."""
    try:
        started = monotonic()
        with httpx.stream("GET", url, timeout=8, follow_redirects=False,
                          headers={"User-Agent": "FinAgents/0.1 (public newsroom metadata reader)"}) as response:
            code = response.status_code
            if code != 200:
                status = "rate_limited" if code == 429 else "access_denied" if code in (401, 403) else "unavailable"
                raise SourceError(status, f"Official newsroom returned HTTP {code}; no access bypass attempted.")
            content = bytearray()
            for chunk in response.iter_bytes():
                content.extend(chunk)
                if len(content) > MAX_BYTES or monotonic() - started > 15:
                    raise SourceError("unavailable", "Official newsroom exceeded the response size or time limit.")
            return content.decode("utf-8-sig")
    except (httpx.HTTPError, UnicodeError):
        raise SourceError("unavailable", "Official newsroom connection or text decoding failed.") from None


class CoherentListing(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.row = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "li" and "events-press-item" in classes:
            self.row = {"title": "", "date": "", "url": ""}
        if self.row is not None:
            if tag == "p" and "events-eyebrow" in classes:
                self.field = "date"
            elif tag == "a":
                self.row["url"] = attrs.get("href", "")
                self.field = "title"

    def handle_data(self, value):
        if self.row is not None and self.field:
            self.row[self.field] += value

    def handle_endtag(self, tag):
        if tag in ("p", "a"):
            self.field = None
        if tag == "li" and self.row is not None:
            self.rows.append(self.row)
            self.row, self.field = None, None


def parse_listing(symbol, text):
    name, listing, hosts, format_ = SITES[symbol]
    if format_ == "rss":
        if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I) or "\x00" in text:
            raise SourceError("invalid_data", "Unsafe XML declaration in official feed.")
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            raise SourceError("invalid_data", "Official RSS feed could not be parsed.") from None
        items = root.findall("./channel/item")
        rows = [{"title": item.findtext("title", ""), "url": item.findtext("link", ""),
                 "date": item.findtext("pubDate", "")} for item in items]
    else:
        parser = CoherentListing()
        parser.feed(text)
        rows = parser.rows
    if not rows:
        raise SourceError("invalid_data", "Official listing contained no recognizable announcements; its format may have changed.")
    batch = Batch()
    seen = set()
    now = utcnow()
    for row in rows[:200]:
        try:
            title = " ".join(row["title"].split())
            url = urljoin(listing, row["url"].strip())
            target = urlsplit(url)
            if (not title or len(title) > 600 or not row["url"].strip() or target.scheme != "https"
                    or target.hostname not in hosts or target.username or target.password or target.port not in (None, 443)):
                raise ValueError()
            if format_ == "rss":
                published = parsedate_to_datetime(row["date"])
                if published.utcoffset() is None:
                    raise ValueError()
                published = published.astimezone(timezone.utc)
                day = published.date()
                if published > now:
                    continue
            else:
                # The listing supplies a calendar date, not an instant or timezone.
                day = datetime.strptime(row["date"].strip(), "%B %d, %Y").date()
                published = None
            if day > now.date():
                continue
            identity = (re.sub(r"\W+", "", title.casefold()), day.isoformat())
            if url in seen or identity in seen:
                continue
            seen.update((url, identity))
            batch.records.append({"kind": "company_announcement", "provider_id": "company_website",
                "symbol": symbol, "title": title, "source_name": name, "source_url": url,
                "listing_url": listing, "published_at": published.isoformat() if published else None,
                "published_date": day.isoformat(), "date_precision": "instant" if published else "day",
                "retrieved_at": now.isoformat(), "company_issued": True})
        except (ValueError, TypeError, OverflowError):
            batch.warnings.append("An official announcement with invalid title, date or URL was omitted.")
    batch.warnings = list(dict.fromkeys(batch.warnings))
    batch.records.sort(key=lambda r: r["published_at"] or r["published_date"], reverse=True)
    return batch


class OfficialCompanyNews:
    def articles(self, symbol, start, end):
        symbol = symbol.upper()
        if symbol not in SITES:
            raise SourceError("unsupported", f"No official newsroom reader is registered for {symbol}.")
        with _locks[symbol]:
            cached = _cache.get(symbol)
            hit = cached is not None and monotonic() < cached[0]
            if not hit:
                try:
                    value = parse_listing(symbol, fetch_listing(SITES[symbol][1]))
                    ttl = CACHE_SECONDS
                except SourceError as exc:
                    value, ttl = (exc.status, str(exc)), FAILURE_SECONDS
                _cache[symbol] = (monotonic() + ttl, value)
            else:
                value = cached[1]
            if isinstance(value, tuple):
                raise SourceError(*value)
            batch = deepcopy(value)
        batch.records = [r for r in batch.records if str(start) <= r["published_date"] <= str(end)][:20]
        for row in batch.records:
            row.update(cached=hit, stale=(utcnow().date() - datetime.fromisoformat(row["published_date"]).date()).days > 30)
        return batch
