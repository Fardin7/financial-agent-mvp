"""python -m app.msmi 'START INTELLIGENCE NVDA' [--sync] [--llm]"""
import argparse
import asyncio
import json
from .service import Intelligence, command


def main():
    parser = argparse.ArgumentParser(description="Local public-market intelligence; no trade execution")
    parser.add_argument("command", nargs="?", default="START INTELLIGENCE")
    parser.add_argument("--sync", action="store_true", help="Refresh one bounded batch from configured sources")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--llm", action="store_true")
    args = parser.parse_args()
    service = Intelligence()
    scope = command(args.command, service.store.settings())
    result = {}
    if args.sync:
        result["sync"] = asyncio.run(service.sync(scope["tickers"], offset=args.offset))
    result["report"] = service.report(scope["tickers"] if scope["scope"] != "MARKET" else None, scope["categories"], llm=args.llm)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
