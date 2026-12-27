"""python -m sentix run | check"""
import argparse

from . import pipeline


def main():
    ap = argparse.ArgumentParser(prog="sentix", description="HK + KR social sentiment -> n+1 price")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="scrape, score, backtest, forecast, write docs/data.js")
    r.add_argument("--days", type=int, default=10)
    r.add_argument("--no-apify", action="store_true", help="use only the free direct readers")
    r.add_argument("--reuse-apify", action="store_true",
                   help="read the latest finished Apify runs instead of starting new ones (free)")
    r.add_argument("--cached", action="store_true", help="re-use data/raw posts (no scraping, no credit)")
    sub.add_parser("check", help="score saved forecasts against real closes")
    a = ap.parse_args()
    if a.cmd == "run":
        if getattr(a, "reuse_apify", False):
            import os
            os.environ["SENTIX_REUSE_APIFY"] = "1"
        pipeline.run(days=a.days, use_apify=False if a.no_apify else None, cached=a.cached)
    else:
        pipeline.check()


if __name__ == "__main__":
    main()
