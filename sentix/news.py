"""Recent news per asset from Exa, with a one-word stance from Exa's summary."""
from __future__ import annotations

import os
from datetime import datetime

import requests

from . import sentiment
from .config import Asset

EXA_URL = "https://api.exa.ai/search"


def fetch(asset: Asset, since: datetime, n: int = 8) -> list[dict]:
    key = os.getenv("EXA_API_KEY")
    if not key:
        return []
    q = (f"{asset.name} ({asset.ticker}) stock news")
    body = {
        "query": q, "numResults": n, "type": "auto",
        "startPublishedDate": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "contents": {
            "text": {"maxCharacters": 1200},
            "summary": {"query": (f"Start with exactly one word - Bullish, Bearish or Neutral - for "
                                  f"{asset.name} shares, then one short sentence why.")},
        },
    }
    try:
        r = requests.post(EXA_URL, json=body, headers={"x-api-key": key}, timeout=60)
        r.raise_for_status()
        results = r.json().get("results", [])
    except requests.RequestException as e:
        print(f"  [exa] {asset.ticker}: {e}")
        return []
    out = []
    for x in results:
        summ = (x.get("summary") or "").strip()
        first = summ.split()[0].strip(".,:;*").lower() if summ else ""
        if first in ("bullish", "bearish", "neutral"):
            s = {"bullish": 1.0, "bearish": -1.0, "neutral": 0.0}[first]
            method = "exa-summary"
        else:
            s, _ = sentiment.score(f"{x.get('title', '')} {x.get('text', '')}")
            method = "lexicon"
        out.append({"ticker": asset.ticker, "title": x.get("title") or "", "url": x.get("url"),
                    "published": x.get("publishedDate"), "summary": summ, "score": s,
                    "method": method})
    return out
