"""Strict local CSV data adapters; no claims of live quotes or verified vendor feeds."""
from __future__ import annotations
import csv
import io
import json
import math
import re
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.]{0,9}$")
REQUIRED_COLUMNS = {"timestamp", "open", "high", "low", "close", "volume"}


class DataError(ValueError):
    pass


def normalize_symbol(symbol: str) -> str:
    symbol = symbol.upper().strip()
    if not SYMBOL_RE.fullmatch(symbol):
        raise DataError("Invalid symbol: allowed A-Z, digits and dots, max 10 chars.")
    return symbol


def parse_ohlcv(row: dict) -> dict[str, float]:
    keys = ("open", "high", "low", "close", "volume")
    if any(isinstance(row[key], bool) for key in keys):
        raise ValueError("invalid OHLCV value")
    numbers = {key: float(row[key]) for key in keys}
    if not all(math.isfinite(value) for value in numbers.values()):
        raise ValueError("non-finite numeric value")
    o, h, l, c, v = (numbers[key] for key in keys)
    if not (0 < l <= min(o, c) <= max(o, c) <= h and v >= 0):
        raise ValueError("invalid OHLCV values")
    return numbers


def parse_csv(content: str) -> list[dict]:
    if len(content.encode("utf-8")) > 2_000_000:
        raise DataError("CSV exceeds 2 MB limit")
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if not reader.fieldnames or not REQUIRED_COLUMNS <= set(reader.fieldnames):
        raise DataError("CSV requires: timestamp,open,high,low,close,volume")
    bars: list[dict] = []
    previous = None
    now = datetime.now(timezone.utc)
    for row in reader:
        try:
            date = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            if date.tzinfo is None:
                raise ValueError("timezone required")
            date = date.astimezone(timezone.utc)
            if date > now + timedelta(minutes=10):
                raise ValueError("future-dated candle")
            if previous is not None and date <= previous:
                raise ValueError("timestamps must be strictly increasing")
            previous = date
            numbers = parse_ohlcv(row)
            bars.append({"timestamp": date.isoformat(), **numbers})
            if len(bars) > 5000:
                raise ValueError("max 5000 candles")
        except (AttributeError, TypeError, KeyError, ValueError, OverflowError) as e:
            raise DataError(f"Invalid candle on row {len(bars)+2}: {e}") from e
    if not bars:
        raise DataError("CSV has no candles")
    return bars


def read_bars(symbol: str, mode: str = "demo") -> tuple[list[dict], dict]:
    symbol = normalize_symbol(symbol)
    if mode not in {"demo", "imported"}:
        raise DataError("mode must be demo or imported")
    path = DATA / mode / f"{symbol}.csv"
    if not path.exists():
        raise DataError(f"No {mode} candles for {symbol}. Import CSV first.")
    bars = parse_csv(path.read_text(encoding="utf-8"))
    manifest_path = DATA / mode / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    detail = manifest.get(symbol, {})
    last = datetime.fromisoformat(bars[-1]["timestamp"])
    now = datetime.now(timezone.utc)
    # A 4-calendar-day tolerance for daily candles across weekends/holidays; not a vendor verification.
    stale = (now - last) > timedelta(days=4)
    metadata = {
        "symbol": symbol,
        "mode": mode,
        "provenance": "SIMULATED / NOT LIVE" if mode == "demo" else "USER-SUPPLIED / NOT VERIFIED",
        "as_of_utc": last.isoformat(),
        "as_of_berlin": last.astimezone(ZoneInfo("Europe/Berlin")).isoformat(),
        "stale": stale,
        "source_name": detail.get("source_name", "Simulated exercise" if mode == "demo" else "Unspecified CSV"),
        "source_url": detail.get("source_url"),
        "validated_market_feed": False,
        "granularity": "completed daily candles (1d)",
    }
    return bars, metadata


def read_context(symbol: str, mode: str, basename: str) -> dict | list | None:
    symbol = normalize_symbol(symbol)
    if mode == "provider":
        return None
    if basename not in {"news", "fundamentals"} or mode not in {"demo", "imported"}:
        raise DataError("Unknown context source")
    path = DATA / mode / f"{basename}.json"
    if not path.exists():
        return None
    context = json.loads(path.read_text(encoding="utf-8"))
    return context.get(symbol)


def import_csv(symbol: str, csv_text: str, source_name: str, source_url: str | None = None) -> dict:
    symbol = normalize_symbol(symbol)
    if not source_name.strip() or len(source_name) > 120:
        raise DataError("source_name must be nonblank and <=120 characters")
    if source_url is not None and (not source_url.startswith("https://") or len(source_url)>500):
        raise DataError("source_url must be an HTTPS URL or omitted")
    bars = parse_csv(csv_text)
    dest = DATA / "imported"
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f"{symbol}.csv"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["timestamp", "open", "high", "low", "close", "volume"])
    writer.writeheader()
    for row in bars:
        writer.writerow(row)
    target.write_text(buffer.getvalue(), encoding="utf-8")
    manifest_path = dest / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    manifest[symbol] = {"source_name": source_name.strip(), "source_url": source_url}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"symbol":symbol,"rows":len(bars),"as_of_utc":bars[-1]["timestamp"],"verified":False}


def list_symbols(mode: str) -> list[str]:
    if mode == "provider":
        # Suggested starting symbols. Provider analysis also accepts a user-entered symbol.
        return list_symbols("demo")
    if mode not in {"demo", "imported"}:
        raise DataError("Unknown mode")
    return sorted(f.stem for f in (DATA / mode).glob("*.csv") if SYMBOL_RE.fullmatch(f.stem))
