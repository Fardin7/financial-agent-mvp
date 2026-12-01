"""Quick command-line run: python -m app.cli --symbol MU --mode demo"""
from __future__ import annotations
import argparse
import json
from .engine import Orchestrator


def main():
    parser=argparse.ArgumentParser(description='Financial multi-agent research — no live quotes or real orders')
    parser.add_argument('--symbol',default='NVDA')
    parser.add_argument('--mode',choices=['demo','imported','provider'],default='demo')
    parser.add_argument('--capital',type=float,default=5000)
    parser.add_argument('--max-loss',type=float,default=200)
    parser.add_argument('--llm',action='store_true',help='Run optional AI research and evidence review')
    opts=parser.parse_args()
    report=Orchestrator(use_llm=opts.llm).analyze(opts.symbol,opts.mode,opts.capital,opts.max_loss)
    summary={k:report[k] for k in ('symbol','status','score','generated_at_berlin','metadata','warnings')}
    summary['metrics']=report['agents']['technical']['metrics']
    summary['risk']=report['agents']['risk']['metrics']
    summary['trace']=report['trace']
    if opts.llm:
        summary["ai_research"] = {name: report["agents"][name] for name in
                                  ("news_ai", "earnings_ai", "evidence_review", "synthesis")}
    if opts.mode == 'provider':
        summary.update(news=report['agents']['news'], earnings=report['agents']['earnings'])
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
