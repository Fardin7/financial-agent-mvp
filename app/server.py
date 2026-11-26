"""Local research-only API. No broker API, no order execution endpoint."""
from __future__ import annotations
from pathlib import Path
from datetime import date
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .datasource import DataError, import_csv, list_symbols, normalize_symbol
from .engine import Orchestrator
from .paper import record_paper_trade, list_paper_trades
from .intelligence import earnings_report, news_report

ROOT=Path(__file__).resolve().parents[1]
app=FastAPI(title="Financial Agent Research MVP",version="0.1.0",description="Research and paper trading. Historical provider data with no broker order execution.")
app.mount("/static",StaticFiles(directory=str(ROOT/"app"/"static")),name="static")


class CSVPayload(BaseModel):
    symbol:str=Field(min_length=1,max_length=16)
    csv_text:str=Field(min_length=1,max_length=2_000_000)
    source_name:str=Field(min_length=1,max_length=120)
    source_url:str|None=None


class PaperOrder(BaseModel):
    symbol:str
    side:str
    quantity:int=Field(ge=1,le=100000)
    mode:str="demo"


@app.get("/")
def home():
    return FileResponse(ROOT/"app"/"static"/"index.html")


@app.get("/api/health")
def health():
    return {"status":"ok","mode":"RESEARCH_ONLY","live_feed":False,"broker_execution":False}


@app.get("/api/symbols")
def symbols(mode: str = "demo"):
    try:
        return {"mode":mode,"symbols":list_symbols(mode)}
    except DataError as e:
        raise HTTPException(status_code=400,detail=str(e))


@app.get("/api/analyze/{symbol}")
def analyze(symbol:str, mode:str="demo", capital_usd:float=Query(5000,gt=0,le=1000000),max_loss_usd:float=Query(200,gt=0,le=1000000),llm:bool=False):
    try:
        return Orchestrator(use_llm=llm).analyze(symbol,mode,capital_usd,max_loss_usd)
    except (DataError,ValueError) as e:
        raise HTTPException(status_code=400,detail=str(e))


@app.post("/api/import/csv")
def import_data(data:CSVPayload):
    try:
        return import_csv(data.symbol,data.csv_text,data.source_name,data.source_url)
    except (DataError, ValueError) as e:
        raise HTTPException(status_code=400,detail=str(e))


@app.get("/api/research/{symbol}")
def research(symbol: str, start: date | None = None, end: date | None = None):
    """Company research alone. Optional inclusive UTC dates apply to news."""
    try:
        ticker = normalize_symbol(symbol)
        return {"symbol": ticker, "news": news_report(ticker, start, end), "earnings": earnings_report(ticker)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/paper/trades")
def paper_trade(data:PaperOrder):
    try:
        return record_paper_trade(data.symbol,data.side,data.quantity,data.mode)
    except (DataError, ValueError) as e:
        raise HTTPException(status_code=400,detail=str(e))


@app.get("/api/paper/trades")
def paper_trades():
    return {"trades":list_paper_trades(),"note":"PAPER ONLY. Last completed bar is used as a reference price, not an executable price."}
