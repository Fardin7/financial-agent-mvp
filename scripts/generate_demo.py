"""Produce clearly fictional daily OHLCV demo fixtures. No real market data."""
from __future__ import annotations
import csv
import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data"/"demo"
OUT.mkdir(parents=True,exist_ok=True)
END=datetime(2026,11,20,21,0,tzinfo=timezone.utc)
dates=[]
current=END
while len(dates)<255:
    if current.weekday()<5:dates.append(current)
    current-=timedelta(days=1)
dates.reverse()
configs={"NVDA":(154,0.0011,1),"MU":(220,0.0015,2),"COHR":(181,0.0006,3),"PANW":(295,-0.0002,4)}
for symbol,(start,drift,seed) in configs.items():
    rand=random.Random(seed)
    prev=start
    rows=[]
    for i,date in enumerate(dates):
        noise=rand.gauss(0,0.016)
        close=max(1,prev*(1+drift+noise+0.005*math.sin(i/13+seed)))
        op=prev*(1+rand.gauss(0,0.004))
        high=max(op,close)*(1+rand.uniform(.002,.017))
        low=min(op,close)*(1-rand.uniform(.002,.017))
        vol=int((8000000+seed*3000000)*rand.uniform(.65,1.50))
        if i in (254,):vol=int(vol*1.6)
        rows.append({"timestamp":date.isoformat(),"open":round(op,4),"high":round(high,4),"low":round(low,4),"close":round(close,4),"volume":vol})
        prev=close
    with (OUT/f"{symbol}.csv").open("w",newline="",encoding="utf-8") as fh:
        writer=csv.DictWriter(fh,fieldnames=["timestamp","open","high","low","close","volume"])
        writer.writeheader();writer.writerows(rows)

news={s:[{"title":f"SIMULATED: {s} fictional demand update (NOT A REAL NEWS STORY)","published_at":"2026-11-19T14:00:00+00:00","source_url":None,"impact":"positive" if s!="PANW" else "neutral"}] for s in configs}
fund={s:{"period":"SIMULATED Q3 2026","revenue_growth_yoy_pct":21 if s!="PANW" else -2,"eps_surprise_pct":5 if s!="PANW" else -1,"guidance":"up" if s!="PANW" else "flat","source_url":None} for s in configs}
(OUT/"news.json").write_text(json.dumps(news,indent=2),encoding="utf-8")
(OUT/"fundamentals.json").write_text(json.dumps(fund,indent=2),encoding="utf-8")
(OUT/"manifest.json").write_text(json.dumps({s:{"source_name":"SYNTHETIC GENERATED DATA - NOT LIVE","source_url":None} for s in configs},indent=2),encoding="utf-8")
print("Wrote fictional demo CSVs:",", ".join(configs))
