from __future__ import annotations

from datetime import date, datetime, timezone
from enum import StrEnum
from hashlib import sha256
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from ..datasource import normalize_symbol


def now():
    return datetime.now(timezone.utc)


class Category(StrEnum):
    CONGRESS = "congress"
    INSTITUTIONS = "institutions"
    INSIDERS = "insiders"
    SENTIMENT = "sentiment"
    POSITIONING = "positioning"
    NEWS = "news"
    MACRO = "macro"
    INDUSTRY = "industry"


class Verification(StrEnum):
    OFFICIAL = "OFFICIALLY_CONFIRMED"
    DIRECT = "DIRECTLY_DISCLOSED"
    CORROBORATED = "CORROBORATED_REPORT"
    SINGLE = "SINGLE_SOURCE_REPORT"
    RUMOR = "UNVERIFIED_RUMOR"
    DISPUTED = "DISPUTED"
    CORRECTED = "CORRECTED"
    RETRACTED = "RETRACTED"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)


class Evidence(Model):
    source_id: str = Field(max_length=80)
    url: str = Field(max_length=2000)
    claim: str = Field(max_length=2000)
    original_id: str | None = Field(default=None, max_length=200)
    publisher_family: str | None = Field(default=None, max_length=120)
    authenticated: bool = False

    @field_validator("url")
    @classmethod
    def safe_url(cls, value):
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            raise ValueError("An original HTTP(S) source URL is required")
        return value


class Event(Model):
    event_id: str = Field(min_length=1, max_length=100)
    source_record_id: str = Field(min_length=1, max_length=300)
    event_type: str = Field(max_length=80)
    category: Category
    subcategory: str | None = Field(default=None, max_length=100)
    headline: str = Field(min_length=1, max_length=600)
    summary: str = Field(default="", max_length=3000)
    primary_entity: str | None = Field(default=None, max_length=200)
    related_entities: list[str] = Field(default_factory=list, max_length=30)
    entity_role: str | None = Field(default=None, max_length=100)
    actual_transaction_owner: str | None = Field(default=None, max_length=200)
    company_name: str | None = Field(default=None, max_length=200)
    ticker: str | None = None
    exchange: str | None = Field(default=None, max_length=30)
    sector: str | None = Field(default=None, max_length=80)
    industry: str | None = Field(default=None, max_length=80)
    related_tickers: list[str] = Field(default_factory=list, max_length=30)
    transaction_type: str | None = Field(default=None, max_length=80)
    transaction_code: str | None = Field(default=None, max_length=8)
    instrument_type: str | None = Field(default=None, max_length=80)
    position_direction: str | None = Field(default=None, max_length=30)
    shares: float | None = Field(default=None, ge=0)
    price: float | None = Field(default=None, ge=0)
    holdings_after: float | None = Field(default=None, ge=0)
    transaction_value_min: float | None = Field(default=None, ge=0)
    transaction_value_max: float | None = Field(default=None, ge=0)
    transaction_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    event_occurred_at: datetime | None = None
    event_date: date | None = None
    reporting_period_end: date | None = None
    filed_at: datetime | None = None
    filing_date: date | None = None
    published_at: datetime | None = None
    publication_date: date | None = None
    first_available_at: datetime | None = None
    first_observed_at: datetime = Field(default_factory=now)
    retrieved_at: datetime = Field(default_factory=now)
    last_updated_at: datetime = Field(default_factory=now)
    date_precision: Literal["instant", "day", "unknown"] = "unknown"
    source_id: str = Field(max_length=80)
    source_name: str = Field(max_length=120)
    source_url: str = Field(max_length=2000)
    original_document_url: str | None = Field(default=None, max_length=2000)
    filing_accession_number: str | None = Field(default=None, max_length=40)
    evidence: list[Evidence] = Field(min_length=1, max_length=30)
    verification_status: Verification = Verification.SINGLE
    claim_type: Literal["fact", "opinion", "forecast", "rumor", "intention", "announced_position", "snapshot", "proposed_transaction"] = "fact"
    authenticated: bool = False
    official: bool = False
    planned_trade: bool | None = None
    passive_investment: bool | None = None
    materiality: float | None = Field(default=None, ge=0, le=100)
    reported_sentiment: float | None = Field(default=None, ge=-100, le=100)
    impact_horizon: Literal["intraday", "next_session", "days", "weeks", "months", "unknown"] = "unknown"
    priced_in_assessment: str = Field(default="Unknown; price response does not establish whether information is fully priced in.", max_length=600)
    risk_flags: list[str] = Field(default_factory=list, max_length=60)
    facts: dict[str, str | float | bool | None] = Field(default_factory=dict)
    original_event_key: str | None = Field(default=None, max_length=300)
    revision_note: str | None = Field(default=None, max_length=600)
    provenance: Literal["PROVIDER", "IMPORTED", "SIMULATED"] = "PROVIDER"

    @field_validator("ticker")
    @classmethod
    def symbol(cls, value):
        return normalize_symbol(value) if value else None

    @field_validator("related_tickers")
    @classmethod
    def symbols(cls, value):
        return list(dict.fromkeys(normalize_symbol(s) for s in value))

    @field_validator("source_url", "original_document_url")
    @classmethod
    def url(cls, value):
        return Evidence.safe_url(value) if value else value

    @field_validator("event_occurred_at", "filed_at", "published_at", "first_available_at",
                     "first_observed_at", "retrieved_at", "last_updated_at")
    @classmethod
    def utc(cls, value):
        if value is not None:
            if value.utcoffset() is None:
                raise ValueError("Timestamps must include timezone; date-only data belongs in date fields")
            return value.astimezone(timezone.utc)
        return value

    @field_validator("facts")
    @classmethod
    def bounded_facts(cls, value):
        if len(value) > 50 or any(len(k) > 80 or isinstance(v, str) and len(v) > 2000 for k, v in value.items()):
            raise ValueError("Evidence facts exceed limits")
        return value

    @model_validator(mode="after")
    def bounds(self):
        if self.transaction_value_min is not None and self.transaction_value_max is not None and self.transaction_value_min > self.transaction_value_max:
            raise ValueError("Invalid disclosed value range")
        return self


def event_id(source, record):
    return sha256(f"{source}:{record}".encode()).hexdigest()[:32]


class Relationship(Model):
    subject: str = Field(max_length=150)
    target: str = Field(max_length=150)
    relationship: Literal["customer", "supplier", "competitor", "technology_partner", "investor", "distributor", "infrastructure_provider", "sector_exposure", "affiliation"]
    evidence: Evidence
    valid_from: date
    valid_to: date | None = None
    last_verified_at: datetime

    @field_validator("last_verified_at")
    @classmethod
    def utc(cls, value):
        return Event.utc(value)

    @model_validator(mode="after")
    def dates(self):
        if self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("Relationship validity interval is reversed")
        return self


CATEGORY_WEIGHTS = dict(zip(Category, [5, 10, 10, 10, 15, 20, 15, 15]))
QUALITY_WEIGHTS = dict(credibility=20, verification=20, freshness=15, relevance=15,
                      materiality=15, corroboration=5, impact=10)
WINDOWS = dict(zip(Category, [30, 120, 30, 21, 2, 3, 21, 90]))
WATCHLIST = "NVDA AMD MU COHR AVGO MRVL LITE DELL ANET ARM TSM ASML AMAT LRCX NBIS CRWV IREN MSFT AMZN GOOGL META CRWD PANW ZS FTNT NET ORCL VRT VST CEG".split()
SECTORS = {
    "SEMICONDUCTORS": "NVDA AMD MU AVGO MRVL ARM TSM ASML AMAT LRCX".split(),
    "OPTICAL_NETWORKING": ["COHR", "LITE", "ANET"],
    "CLOUD_AI": "DELL NBIS CRWV IREN MSFT AMZN GOOGL META ORCL VRT".split(),
    "CYBERSECURITY": "CRWD PANW ZS FTNT NET".split(),
    "ENERGY": ["VST", "CEG"],
}


class SecurityMapping(Model):
    cusip: str = Field(pattern=r"^[A-Z0-9]{9}$")
    ticker: str
    evidence: Evidence
    last_verified_at: datetime

    @field_validator("ticker")
    @classmethod
    def symbol(cls, value):
        return normalize_symbol(value)

    @field_validator("last_verified_at")
    @classmethod
    def utc(cls, value):
        return Event.utc(value)


class Settings(Model):
    watchlist: list[str] = Field(default_factory=lambda: list(WATCHLIST), max_length=100)
    sectors: dict[str, list[str]] = Field(default_factory=lambda: dict(SECTORS))
    category_weights: dict[Category, float] = Field(default_factory=lambda: dict(CATEGORY_WEIGHTS))
    quality_weights: dict[str, float] = Field(default_factory=lambda: dict(QUALITY_WEIGHTS))
    freshness_days: dict[Category, float] = Field(default_factory=lambda: dict(WINDOWS))
    enabled_sources: list[str] = Field(default_factory=lambda: ["company", "alpaca", "sec", "fed", "cisa", "fred", "quiver", "unusual_whales", "whalewisdom"])
    monitor_enabled: bool = False
    poll_seconds: int = Field(default=900, ge=300, le=86400)
    alert_threshold: float = Field(default=65, ge=0, le=100)
    alert_cooldown_seconds: int = Field(default=3600, ge=60, le=604800)
    retention_days: int = Field(default=730, ge=30, le=3650)
    fred_series: list[str] = Field(default_factory=lambda: ["CPIAUCSL", "UNRATE", "DGS10"], max_length=10)
    institution_ciks: list[str] = Field(default_factory=list, max_length=10)
    whalewisdom_filer_ids: list[int] = Field(default_factory=list, max_length=10)
    security_mappings: list[SecurityMapping] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def valid(self):
        if not self.watchlist or any(normalize_symbol(s) != s for s in self.watchlist):
            raise ValueError("Watchlist must contain uppercase stock tickers")
        if len(self.sectors) > 30 or any(len(v) > 100 or any(normalize_symbol(t) != t for t in v) for v in self.sectors.values()):
            raise ValueError("Invalid sector mapping")
        for values, expected in ((self.category_weights, set(Category)), (self.quality_weights, set(QUALITY_WEIGHTS))):
            if set(values) != expected or any(v < 0 for v in values.values()) or abs(sum(values.values()) - 100) > 0.001:
                raise ValueError("Weights must cover every component and total 100")
        if set(self.freshness_days) != set(Category) or any(not 0 < v <= 730 for v in self.freshness_days.values()):
            raise ValueError("Invalid freshness windows")
        if any(not c.isdigit() or len(c) > 10 for c in self.institution_ciks):
            raise ValueError("Institution CIKs must be numeric")
        if any(not s.replace('_', '').isalnum() or len(s) > 40 for s in self.fred_series):
            raise ValueError("Invalid FRED series")
        return self
