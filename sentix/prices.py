"""Daily OHLCV bars from Yahoo Finance's public chart endpoint (no key needed)."""
from __future__ import annotations

import pandas as pd

from .config import PRICE_HISTORY
from .sources.common import get


def daily_bars(ticker: str, rng: str = PRICE_HISTORY) -> pd.DataFrame:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
    j = get(url, params={"range": rng, "interval": "1d", "includePrePost": "false"}).json()
    res = j["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    tz = res["meta"].get("exchangeTimezoneName", "UTC")
    idx = pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert(tz).normalize().date
    df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"],
                       "close": q["close"], "volume": q["volume"]}, index=pd.Index(idx, name="date"))
    df = df.dropna(subset=["close"])
    df = df[~df.index.duplicated(keep="last")]
    df.attrs["currency"] = res["meta"].get("currency")
    df.attrs["name"] = res["meta"].get("longName") or res["meta"].get("shortName")
    df.attrs["last_price"] = res["meta"].get("regularMarketPrice")
    df.attrs["last_time"] = res["meta"].get("regularMarketTime")
    return df
