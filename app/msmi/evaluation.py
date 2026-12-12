"""Reproducible event studies using completed, timestamped price bars."""
from datetime import date, datetime, timedelta
from typing import Literal
from pydantic import Field, field_validator, model_validator
from .models import Model, Event, now
from ..datasource import normalize_symbol


class PriceBar(Model):
    starts_at: datetime
    ends_at: datetime
    session: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)

    @field_validator("session")
    @classmethod
    def calendar_day(cls, value):
        date.fromisoformat(value)
        return value

    @field_validator("starts_at", "ends_at")
    @classmethod
    def aware(cls, value):
        return Event.utc(value)

    @model_validator(mode="after")
    def valid(self):
        if self.starts_at >= self.ends_at or not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError("Invalid completed candle")
        return self


class Study(Model):
    ticker: str
    bars: list[PriceBar] = Field(min_length=2, max_length=10000)
    benchmark: list[PriceBar] = Field(default_factory=list, max_length=10000)
    sector: list[PriceBar] = Field(default_factory=list, max_length=10000)
    timeframe: Literal["daily", "minute"] = "daily"
    source: str = Field(min_length=1, max_length=150)
    corporate_actions_checked: bool = False
    fee_bps_per_side: float = Field(default=1, ge=0, le=100)
    slippage_bps_per_side: float = Field(default=5, ge=0, le=500)
    train_end: datetime
    evaluated_at: datetime = Field(default_factory=now)
    # Optional historical baseline, each signal timestamp must precede entry.
    technical_signals: dict[str, dict] = Field(default_factory=dict)
    market_regime: str = Field(default="unclassified", max_length=80)

    @field_validator("ticker")
    @classmethod
    def symbol(cls, value):
        return normalize_symbol(value)

    @field_validator("train_end", "evaluated_at")
    @classmethod
    def aware(cls, value):
        return Event.utc(value)

    @model_validator(mode="after")
    def chronological(self):
        if self.train_end >= self.evaluated_at or self.evaluated_at > now():
            raise ValueError("Training cutoff must precede the historical evaluation cutoff")
        for series in (self.bars, self.benchmark, self.sector):
            if any(b.ends_at > self.evaluated_at for b in series) or any(a.ends_at > b.starts_at for a, b in zip(series, series[1:])):
                raise ValueError("Bars must be completed, nonoverlapping and chronologically sorted")
            if self.timeframe == "minute" and any((b.ends_at - b.starts_at).total_seconds() != 60 for b in series):
                raise ValueError("Minute event studies require one-minute candles")
            if self.timeframe == "daily" and any(a.session >= b.session for a, b in zip(series, series[1:])):
                raise ValueError("Daily bars must contain one chronological bar per session")
            if any(a.session > b.session for a, b in zip(series, series[1:])):
                raise ValueError("Session dates cannot move backwards")
        return self


def event_study(events, study: Study):
    rows = []
    fees = 2 * (study.fee_bps_per_side + study.slippage_bps_per_side) / 100
    for event in events:
        if event.get("ticker") != study.ticker:
            continue
        available = datetime.fromisoformat(event["known_at"])
        eligible = [b for b in study.bars if b.starts_at >= available]
        if not eligible:
            rows.extend({"event_id": event["event_id"], "horizon": h, "status": "INSUFFICIENT_DATA"} for h in ("1h", 1, 3, 5, 10, 20))
            continue
        entry = eligible[0]
        sessions = list(dict.fromkeys(b.session for b in eligible))
        direction = 1 if (event.get("sentiment_score") or 0) > 0 else -1 if (event.get("sentiment_score") or 0) < 0 else None
        for horizon in ("1h", 1, 3, 5, 10, 20):
            row = {"event_id": event["event_id"], "category": event["category"], "known_at": available.isoformat(),
                   "horizon": horizon, "sample": "train" if available <= study.train_end else "out_of_sample", "status": "INSUFFICIENT_DATA",
                   "market_regime": study.market_regime, "source": study.source}
            segment = []
            if horizon == "1h" and study.timeframe == "minute":
                end = entry.starts_at + timedelta(hours=1)
                segment = [b for b in eligible if b.ends_at <= end and b.session == entry.session]
                if len(segment) != 60 or segment[-1].ends_at != end or any(a.ends_at != b.starts_at for a, b in zip(segment, segment[1:])):
                    segment = []
            elif isinstance(horizon, int) and len(sessions) >= horizon:
                segment = [b for b in eligible if b.session <= sessions[horizon - 1]]
                # Daily bars cover a full supplied session; minute studies only expose the exact 1h window.
                if study.timeframe == "minute":
                    segment = []
            if not segment:
                rows.append(row)
                continue
            exit_bar = segment[-1]
            raw = (exit_bar.close / entry.open - 1) * 100
            def relative(series):
                beginning = next((b for b in series if b.starts_at == entry.starts_at), None)
                ending = next((b for b in series if b.ends_at == exit_bar.ends_at), None)
                return raw - (ending.close / beginning.open - 1) * 100 if beginning and ending else None
            high, low = max(b.high for b in segment), min(b.low for b in segment)
            baseline = study.technical_signals.get(event["event_id"], {})
            baseline_at = baseline.get("available_at")
            baseline_direction = baseline.get("direction")
            if baseline_at:
                try:
                    baseline_at = Event.utc(datetime.fromisoformat(baseline_at))
                except (ValueError, TypeError):
                    baseline_at = None
            valid_baseline = baseline_at and baseline_at <= entry.starts_at and type(baseline_direction) is int and baseline_direction in (-1, 0, 1)
            technical_return = baseline_direction * raw - fees if valid_baseline and baseline_direction else 0 if valid_baseline else None
            # Fixed, disclosed comparison: withhold conflicting entries; never optimize weights here.
            enhanced = technical_return if valid_baseline and (direction is None or direction == baseline_direction) else 0 if valid_baseline else None
            sample = "train" if exit_bar.ends_at <= study.train_end else "out_of_sample" if available > study.train_end else "boundary_excluded"
            row.update(status="EVALUATED", sample=sample, direction=direction, entry_at=entry.starts_at.isoformat(), exit_at=exit_bar.ends_at.isoformat(),
                raw_return_pct=raw, benchmark_adjusted_pct=relative(study.benchmark), sector_adjusted_pct=relative(study.sector),
                hypothetical_directional_net_pct=direction * raw - fees if direction else None,
                mfe_pct=(high / entry.open - 1) * 100 if direction != -1 else (1 - low / entry.open) * 100,
                mae_pct=(low / entry.open - 1) * 100 if direction != -1 else (1 - high / entry.open) * 100,
                directional_correct=(direction * raw > 0) if direction else None, costs_pct=fees,
                technical_only_pct=technical_return, intelligence_filtered_pct=enhanced,
                incremental_pct=enhanced - technical_return if enhanced is not None and technical_return is not None else None)
            rows.append(row)
    evaluated = [r for r in rows if r["status"] == "EVALUATED"]
    directional = [r for r in evaluated if r["directional_correct"] is not None]
    def group_metrics(group):
        values = [r["raw_return_pct"] for r in group]
        decisions = [r["directional_correct"] for r in group if r["directional_correct"] is not None]
        nonpositive = [r for r in group if r["direction"] is not None and r["raw_return_pct"] <= 0]
        return {"samples": len(group), "mean_raw_return_pct": sum(values) / len(values) if values else None,
                "directional_accuracy": sum(decisions) / len(decisions) if decisions else None,
                "false_positive_rate": sum(r["direction"] > 0 for r in nonpositive) / len(nonpositive) if nonpositive else None}
    return {"status": "EVALUATED" if evaluated else "INSUFFICIENT_DATA", "observations": rows,
            "coverage_pct": 100 * len(evaluated) / len(rows) if rows else 0,
            "directional_accuracy": sum(r["directional_correct"] for r in directional) / len(directional) if directional else None,
            "false_positive_rate": group_metrics(evaluated)["false_positive_rate"],
            "by_category": {c: group_metrics([r for r in evaluated if r["category"] == c]) for c in {r["category"] for r in evaluated}},
            "by_sample": {s: group_metrics([r for r in evaluated if r["sample"] == s]) for s in ("train", "out_of_sample")},
            "warnings": ["Event study, not a portfolio backtest. Overlapping horizons are not independent samples.",
                         "Entry uses the next supplied bar open after local availability; no claimed executable fill.",
                         "Studies use the first observed event version; later corrections cannot erase the original forecast. Train/test boundary-crossing outcomes are excluded from split metrics.",
                         "Missing prices, benchmark/sector bars and technical baseline remain unavailable.",
                         "Minute data supports 1h; session horizons require daily bars with complete supplied session labels.",
                         "Supplied session labels are not independently validated against an exchange holiday calendar.",
                         "Corporate-action and survivorship completeness require independent validation; current watchlists are not historical universes."] +
                        ([] if study.corporate_actions_checked else ["Corporate-action adjustments have not been verified."])}
