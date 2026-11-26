"""Recent public filings, including Item 2.02 results disclosures."""
import os
import re
from datetime import date
from threading import Lock
from time import monotonic, sleep
from urllib.parse import quote

from .research_sources import Batch, SourceError, request_json, timestamp


class Edgar:
    def __init__(self):
        self.lock = Lock()
        self.next_request = 0.0
        self.cooldown = 0.0
        self.directory = {}
        self.expires = 0.0

    def _get_locked(self, url, identity):
        # All SEC calls share this lock within the local server process.
        if monotonic() < self.cooldown:
            raise SourceError("rate_limited", "SEC requests paused after an access or rate-limit response.")
        sleep(max(0, self.next_request - monotonic()))
        self.next_request = monotonic() + 0.25
        try:
            return request_json(url, {"User-Agent": identity, "Accept": "application/json"})
        except SourceError as exc:
            if exc.status in ("rate_limited", "access_denied"):
                self.cooldown = monotonic() + 600
            raise

    def filings(self, symbol, today):
        identity = os.getenv("SEC_USER_AGENT", "").strip()
        if not re.search(r"\S+@\S+\.\S+", identity) or "\n" in identity or "\r" in identity:
            raise SourceError("unconfigured", "Set SEC_USER_AGENT to your organization and contact email.")
        with self.lock:
            if monotonic() >= self.expires:
                directory = self._get_locked("https://www.sec.gov/files/company_tickers.json", identity)
                self.directory = {r["ticker"].upper(): int(r["cik_str"]) for r in directory.values()}
                self.expires = monotonic() + 86400
            cik = self.directory.get(symbol.replace(".", "-"))
            if not cik:
                raise SourceError("empty", "Ticker absent from SEC issuer directory.")
            payload = self._get_locked(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", identity)
        if int(payload["cik"]) != cik:
            raise ValueError("Issuer mismatch")
        return parse_filings(payload["filings"]["recent"], cik, symbol, today)


def parse_filings(recent, cik, symbol, today):
    result = Batch()
    columns = ("form", "filingDate", "reportDate", "accessionNumber", "primaryDocument", "items", "acceptanceDateTime")
    counts = {}
    for form, filed, period, accession, document, items, accepted in zip(*(recent[k] for k in columns), strict=True):
        if form.removesuffix("/A") not in ("10-K", "10-Q", "8-K") or date.fromisoformat(filed) > today:
            continue
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(r"[\w.-]+", document) or document in (".", ".."):
            result.warnings.append("Skipped a filing with invalid document metadata.")
            continue
        disclosure = form.startswith("8-K") and "2.02" in re.findall(r"\d+\.\d+", items or "")
        category = "results_8k" if disclosure else form.removesuffix("/A")
        if counts.get(category, 0) >= 3:
            continue
        counts[category] = counts.get(category, 0) + 1
        accepted_at = timestamp(accepted)
        result.records.append({
            "kind": "filing", "symbol": symbol, "form": form, "filing_date": filed,
            "report_date": period or None, "accession": accession, "primary_document": document,
            "published_at": accepted_at.isoformat() if accepted_at else None,
            "items": items, "results_disclosure": disclosure, "source_name": "SEC EDGAR",
            "source_url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{quote(document)}",
        })
    return result


edgar = Edgar()
