"""Local-only paper order log; uses historical last-close for illustration, never broker execution."""
from __future__ import annotations
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from .datasource import DATA, read_bars, normalize_symbol

DB_PATH=DATA/"paper.sqlite3"


def _connection(db: Path = DB_PATH):
    db.parent.mkdir(parents=True,exist_ok=True)
    connection=sqlite3.connect(db)
    connection.row_factory=sqlite3.Row
    connection.execute("""CREATE TABLE IF NOT EXISTS paper_trades (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      created_at_utc TEXT NOT NULL,
      symbol TEXT NOT NULL,
      side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),
      quantity INTEGER NOT NULL CHECK(quantity > 0),
      fill_price_reference REAL NOT NULL,
      source_candle_utc TEXT NOT NULL,
      mode TEXT NOT NULL CHECK(mode IN ('demo','imported')),
      note TEXT NOT NULL)""")
    return connection


def record_paper_trade(symbol: str, side: str, quantity: int, mode: str = "demo", db: Path = DB_PATH) -> dict:
    symbol=normalize_symbol(symbol)
    side=side.upper()
    if side not in {"BUY","SELL"}:
        raise ValueError("side must be BUY or SELL")
    if not isinstance(quantity,int) or isinstance(quantity,bool) or quantity < 1 or quantity > 100000:
        raise ValueError("quantity must be an integer in [1,100000]")
    bars, meta=read_bars(symbol,mode)
    # NEVER execute with a broker. A bookkeeping illustration based on a completed candle.
    row={"created_at_utc":datetime.now(timezone.utc).isoformat(),"symbol":symbol,"side":side,"quantity":quantity,
         "fill_price_reference":bars[-1]["close"],"source_candle_utc":bars[-1]["timestamp"],"mode":mode,
         "note":"PAPER-ONLY: historical reference close, no market fill, slippage or fees."}
    con=_connection(db)
    try:
        with con:
            cur=con.execute("INSERT INTO paper_trades (created_at_utc,symbol,side,quantity,fill_price_reference,source_candle_utc,mode,note) VALUES (:created_at_utc,:symbol,:side,:quantity,:fill_price_reference,:source_candle_utc,:mode,:note)",row)
            row["id"]=cur.lastrowid
    finally:
        con.close()
    return row


def list_paper_trades(db: Path = DB_PATH) -> list[dict]:
    con=_connection(db)
    try:
        return [dict(x) for x in con.execute("SELECT * FROM paper_trades ORDER BY id DESC LIMIT 100")]
    finally:
        con.close()
