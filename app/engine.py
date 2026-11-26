"""Orchestrator: concurrent independent workers; optional LLM is review-only."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from time import perf_counter
from .datasource import read_bars, normalize_symbol
from .agents import TechnicalAgent, NewsAgent, EarningsAgent, RiskAgent, SynthesisAgent
from .marketdata import configured_provider, provider_analysis


class Orchestrator:
    def __init__(self, use_llm: bool = True):
        self.use_llm = use_llm

    def analyze(self, symbol: str, mode: str = "demo", capital_usd: float = 5000, max_loss_usd: float = 200) -> dict:
        symbol=normalize_symbol(symbol)
        if not (0 < capital_usd <= 1_000_000 and 0 < max_loss_usd <= capital_usd):
            raise ValueError("Set capital > 0 and max_loss > 0 and <= capital; capital <=1,000,000")
        intraday = {}
        if mode == "provider":
            bars, metadata, intraday = provider_analysis(configured_provider(), symbol)
        else:
            bars, metadata = read_bars(symbol, mode)
        agents={}
        trace=[]
        workers=[TechnicalAgent(),NewsAgent(),EarningsAgent()]
        with ThreadPoolExecutor(max_workers=3) as executor:
            jobs={executor.submit(worker.run,symbol,mode,bars):worker.name for worker in workers}
            start=perf_counter()
            for future in as_completed(jobs):
                name=jobs[future]
                result=future.result().to_dict()
                agents[name]=result
                trace.append({"agent":name,"status":result["status"],"completion_ms_since_start":round((perf_counter()-start)*1000,1)})
        agents["technical"]["metrics"].update(intraday)
        risk=RiskAgent().run(TechnicalAgent().run(symbol,mode,bars),capital_usd,max_loss_usd).to_dict()
        agents["risk"]=risk
        trace.append({"agent":"risk","status":risk["status"]})
        tech=agents["technical"]
        score=tech["score"]
        if score is not None:
            if agents["news"]["score"] is not None:
                score+=max(-10,min(10,agents["news"]["score"]*3))
            if agents["earnings"]["score"] is not None:
                score+=max(-10,min(10,agents["earnings"]["score"]*3))
            score=max(0,min(100,score))
        if tech["status"]=="insufficient_data":
            status="INSUFFICIENT_DATA"
        elif metadata["stale"]:
            status="STALE_DATA"
        elif mode=="demo":
            status="DEMO_ONLY"
        elif tech["status"]=="weak" or risk["status"] != "ok":
            status="AVOID"
        elif mode == "provider":
            status = "PROVIDER_RESEARCH"
        else:
            status="WATCH_UNVERIFIED"
        warnings=["Research/paper simulator only. No broker orders.",
                  "Prices are from the last completed candle, not real-time executable quotes."]
        if mode == "provider":
            warnings.append("Company research is retrieved at analysis time. Coverage and availability are reported per source.")
        else:
            warnings.append("News/earnings input is simulated or manually supplied and not independently authenticated.")
        for key in ("vwap_reason", "rvol_reason"):
            if tech["metrics"][key]:
                warnings.append(tech["metrics"][key])
        if metadata["stale"]:
            warnings.append("STALE: expected provider daily session is missing." if mode == "provider"
                            else "STALE: last candle is >4 calendar days old; do not act on this analysis.")
        if metadata.get("intraday_stale"):
            warnings.append("STALE INTRADAY: the newest expected completed minute is missing.")
        if mode == "provider":
            warnings.append(f"Alpaca {metadata['feed'].upper()} historical bars use a "
                            f"{metadata['publication_lag_minutes']}-minute cutoff. Coverage depends on the feed.")
        if mode=="demo":
            warnings.insert(0,"SIMULATED DATA: every displayed demo value and headline is fictional.")
        report={
            "symbol":symbol,"status":status,"score":score,
            "generated_at_utc":datetime.now(timezone.utc).isoformat(),
            "generated_at_berlin":datetime.now(ZoneInfo("Europe/Berlin")).isoformat(),
            "metadata":metadata,
            "agents":agents,
            "trace":trace,
            "warnings":warnings,
            "market_data_sample":[{"timestamp":b["timestamp"],"close":b["close"]} for b in bars[-90:]],
            "disclaimer":"Educational analysis, not investment advice. Last close is not a live quote. No guarantee of stops, targets, or profits.",
        }
        synthesis=SynthesisAgent().run(report).to_dict() if self.use_llm else {"agent":"synthesis","status":"disabled","score":None,"reasons":["Optional AI critique disabled for this request."],"metrics":{},"evidence":[]}
        agents["synthesis"]=synthesis
        trace.append({"agent":"synthesis","status":synthesis["status"]})
        return report
