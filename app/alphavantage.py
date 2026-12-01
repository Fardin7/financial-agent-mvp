"""Alpha Vantage company research with a persistent, quota-conscious response cache."""
from __future__ import annotations

from hashlib import sha256
import json
import math
from datetime import date
from pathlib import Path
import sqlite3
from threading import Lock
from time import time, sleep

from . import local_settings
from .research_sources import Batch, SourceError, collect, request_json, utcnow


CACHE_DB = Path(__file__).resolve().parents[1] / "data" / "research-cache.sqlite3"
CACHE_SECONDS = 6 * 60 * 60
_lock = Lock()
FUNCTIONS = {"EARNINGS", "INCOME_STATEMENT", "EARNINGS_ESTIMATES"}
REQUEST_SPACING = 12.0


def provider_error(payload):
    """Upstream error bodies may contain credentials; return fixed messages only."""
    if not isinstance(payload, dict):
        return SourceError("invalid_data", "Alpha Vantage returned an invalid response.")
    for field in ("Error Message", "Note", "Information"):
        if field not in payload:
            continue
        message = str(payload[field]).lower()
        if any(term in message for term in ("rate limit", "call frequency", "requests per day", "call volume")):
            return SourceError("rate_limited", "Alpha Vantage request allowance reached; retrieval is paused for 24 hours.")
        if any(term in message for term in ("premium", "subscribe", "subscription", "api key", "apikey")):
            return SourceError("access_denied", "Alpha Vantage denied this endpoint; check key and free-plan access. No paid fallback was used.")
        return SourceError("unavailable", "Alpha Vantage did not return the requested dataset.")
    return None


def fetch(function, symbol):
    """Return (payload, original retrieval time, cache hit), never a credential-bearing URL."""
    if function not in FUNCTIONS:
        raise ValueError("Unsupported Alpha Vantage function")
    key, = local_settings("ALPHAVANTAGE_API_KEY")
    if not key:
        raise SourceError("unconfigured", "Set ALPHAVANTAGE_API_KEY for Alpha Vantage earnings data.")
    identity = sha256(key.encode()).hexdigest()
    with _lock:
        CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(CACHE_DB) as db:
            db.execute("CREATE TABLE IF NOT EXISTS responses (identity TEXT, function TEXT, symbol TEXT, "
                       "expires REAL, retrieved TEXT, status TEXT, body TEXT, PRIMARY KEY(identity,function,symbol))")
            db.execute("CREATE TABLE IF NOT EXISTS quota (identity TEXT, day TEXT, calls INTEGER, "
                       "last_request REAL, PRIMARY KEY(identity,day))")
            now = time()
            saved = db.execute("SELECT retrieved,status,body FROM responses WHERE identity=? AND function=? "
                               "AND symbol=? AND expires>?", (identity, function, symbol, now)).fetchone()
            if saved:
                stamp, status, body = saved
                if status != "ok":
                    raise SourceError(status, body)
                return json.loads(body), stamp, True
            paused = db.execute("SELECT body FROM responses WHERE identity=? AND function='*' AND symbol='*' "
                                "AND expires>?", (identity, now)).fetchone()
            if paused:
                raise SourceError("rate_limited", paused[0])
            day = utcnow().date().isoformat()
            usage = db.execute("SELECT calls,last_request FROM quota WHERE identity=? AND day=?",
                               (identity, day)).fetchone()
            if usage and usage[0] >= 25:
                raise SourceError("rate_limited", "Local Alpha Vantage daily allowance of 25 requests reached.")
            if usage:
                sleep(max(0, REQUEST_SPACING - (time() - usage[1])))
            db.execute("INSERT OR REPLACE INTO quota VALUES (?,?,?,?)",
                       (identity, day, (usage[0] if usage else 0) + 1, time()))
            db.commit()
            stamp = utcnow().isoformat()
            error = None
            try:
                payload = request_json("https://www.alphavantage.co/query", {},
                                       {"function": function, "symbol": symbol, "apikey": key})
                error = provider_error(payload)
                if error is None:
                    # Validate JSON serializability before caching; NaN must not escape to reports.
                    body = json.dumps(payload, allow_nan=False)
            except SourceError as exc:
                error = exc
            except (ValueError, TypeError):
                error = SourceError("invalid_data", "Alpha Vantage returned invalid JSON data.")
            if error:
                duration = 86400 if error.status in ("rate_limited", "access_denied") else 300
                db.execute("INSERT OR REPLACE INTO responses VALUES (?,?,?,?,?,?,?)",
                           (identity, function, symbol, now + duration, stamp, error.status, str(error)))
                if error.status == "rate_limited":
                    db.execute("INSERT OR REPLACE INTO responses VALUES (?,?,?,?,?,?,?)",
                               (identity, "*", "*", now + duration, stamp, error.status, str(error)))
                db.commit()
                raise error
            db.execute("INSERT OR REPLACE INTO responses VALUES (?,?,?,?,?,?,?)",
                       (identity, function, symbol, now + CACHE_SECONDS, stamp, "ok", body))
            return payload, stamp, False


def numeric(value):
    """Alpha Vantage represents financial numbers as strings; missing stays missing."""
    if value is None or value in ("", "None", "null", "N/A", "-"):
        return None
    if type(value) not in (str, int, float):
        raise ValueError("Invalid numeric field")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Nonfinite financial value")
    return result


def period(value):
    return date.fromisoformat(value).isoformat()


def base_record(kind, symbol, function, stamp, cached):
    return {"kind": kind, "symbol": symbol, "source_name": "Alpha Vantage", "provider_id": "alphavantage",
            "source_url": "https://www.alphavantage.co/documentation/#" + {
                "EARNINGS": "earnings", "INCOME_STATEMENT": "income-statement",
                "EARNINGS_ESTIMATES": "earnings-estimates"}[function],
            "api_function": function, "retrieved_at": stamp, "cached": cached}


class AlphaVantageEarnings:
    """Keep reported EPS, statements, and estimate snapshots distinct; never guess GAAP or currency."""
    name = "Alpha Vantage Earnings"

    def dataset(self, function, symbol, start, end):
        payload, stamp, cached = fetch(function, symbol)
        if payload.get("symbol") != symbol:
            raise ValueError("Alpha Vantage symbol mismatch")
        container = {"EARNINGS": "quarterlyEarnings", "INCOME_STATEMENT": "quarterlyReports",
                     "EARNINGS_ESTIMATES": "estimates"}[function]
        if not isinstance(payload.get(container), list):
            raise ValueError("Missing Alpha Vantage dataset")
        result = Batch()
        seen = set()
        for raw in payload[container][:500]:
            try:
                if function == "EARNINGS":
                    reported, ending = period(raw["reportedDate"]), period(raw["fiscalDateEnding"])
                    if not start <= date.fromisoformat(reported) <= min(end, utcnow().date()):
                        continue
                    if ending > reported:
                        raise ValueError("Period ends after result date")
                    row = base_record("earnings", symbol, function, stamp, cached)
                    row.update(date=reported, period_end=ending, time=raw.get("reportTime"), date_status="reported",
                               fiscal_year=None, fiscal_period=None, currency=None, eps_method="unspecified",
                               revenue_method="unspecified", actual_eps=numeric(raw.get("reportedEPS")),
                               estimated_eps=numeric(raw.get("estimatedEPS")), previous_eps=None,
                               actual_revenue=None, estimated_revenue=None, previous_revenue=None,
                               provider_eps_surprise_pct=numeric(raw.get("surprisePercentage")),
                               provider_eps_surprise=numeric(raw.get("surprise")),
                               comparison_note="EPS actual and estimate are paired by the provider. Currency and "
                               "accounting basis are unspecified; local surprise calculation is withheld.")
                elif function == "INCOME_STATEMENT":
                    ending = period(raw["fiscalDateEnding"])
                    if not start <= date.fromisoformat(ending) <= min(end, utcnow().date()):
                        continue
                    currency = raw.get("reportedCurrency")
                    if not isinstance(currency, str) or len(currency) != 3 or not currency.isalpha():
                        currency = None
                    row = base_record("income_statement", symbol, function, stamp, cached)
                    row.update(period_end=ending, currency=currency, actual_revenue=numeric(raw.get("totalRevenue")),
                               net_income=numeric(raw.get("netIncome")),
                               revenue_method="provider_normalized_statement", publication_date=None,
                               comparison_note="Period end is not the announcement date. No pre-release revenue "
                               "consensus snapshot is available for a reliable surprise calculation.")
                else:
                    ending = period(raw["date"])
                    if not start <= date.fromisoformat(ending) <= end:
                        continue
                    horizon = raw.get("horizon")
                    if not isinstance(horizon, str) or not horizon.strip() or len(horizon) > 100:
                        raise ValueError("Missing estimate horizon")
                    row = base_record("earnings_estimate", symbol, function, stamp, cached)
                    row.update(period_end=ending, horizon=horizon, currency=None, eps_method="unspecified",
                               revenue_method="unspecified", estimate_as_of=None,
                               estimated_eps=numeric(raw.get("eps_estimate_average")),
                               estimated_revenue=numeric(raw.get("revenue_estimate_average")),
                               eps_analyst_count=numeric(raw.get("eps_estimate_analyst_count")),
                               revenue_analyst_count=numeric(raw.get("revenue_estimate_analyst_count")),
                               comparison_note="Current provider estimate snapshot; date is the fiscal period end, "
                               "not an announcement. Currency, methodology and pre-release timing are unspecified.")
                signature = json.dumps(row, sort_keys=True)
                if signature not in seen:
                    seen.add(signature)
                    result.records.append(row)
            except (KeyError, ValueError, TypeError, AttributeError):
                result.warnings.append(f"{function}: skipped an invalid record.")
        result.records.sort(key=lambda r: r.get("date", r["period_end"]), reverse=True)
        if len(result.records) > 20 or len(payload[container]) > 500:
            result.warnings.append(f"{function}: record limit applied.")
        result.records = result.records[:20]
        # Do not quietly choose one of two incompatible values for the same period.
        groups = {}
        for row in result.records:
            groups.setdefault((row["period_end"], row.get("horizon")), []).append(row)
        for group in groups.values():
            if len(group) > 1:
                result.warnings.append(f"{function}: conflicting records for one reporting period.")
                for row in group:
                    row["conflicting"] = True
        if result.records:
            if function == "EARNINGS":
                result.warnings.append("EPS currency/accounting basis are not supplied; vendor surprise is shown separately from local calculations.")
            elif function == "INCOME_STATEMENT":
                result.warnings.append("Statements have fiscal period-end dates; publication timestamps are unavailable.")
            else:
                result.warnings.append("Estimate snapshots must not be used as pre-release consensus for historical surprises.")
        result.warnings = list(dict.fromkeys(result.warnings))
        return result

    def calendar(self, symbol, start, end):
        # Preserve the existing provider interface, but only reported history is available here.
        return self.dataset("EARNINGS", symbol, start, end)

    def guidance(self, symbol, start, end):
        raise SourceError("unsupported", "Company guidance is not supplied by these Alpha Vantage endpoints.")

    def research(self, symbol, start, end):
        records, states = [], []
        for function, label in (("EARNINGS", "Earnings"), ("INCOME_STATEMENT", "Income statements"),
                                ("EARNINGS_ESTIMATES", "Consensus estimates")):
            rows, state = collect(f"Alpha Vantage {label}",
                                  lambda f=function: self.dataset(f, symbol, start, end))
            records.extend(rows)
            states.append(state)
        states.append({"provider": "Alpha Vantage Guidance", "status": "unsupported",
                       "checked_at": utcnow().isoformat(),
                       "warnings": ["Company guidance is not supplied by this integration; SEC filing links remain available."]})
        return records, states
