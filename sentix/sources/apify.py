"""Apify Store actors for the social sources (used when APIFY_TOKEN is set)."""
from __future__ import annotations

import os
from datetime import datetime

import requests

from ..config import APIFY_ACTORS, Asset
from .common import clean_text, iso_utc, make_post

API = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"


def token() -> str | None:
    return os.getenv("APIFY_TOKEN") or None


def reuse_items(key: str, match: dict | None = None) -> list[dict] | None:
    """Items of this actor's latest finished run whose input matches `match` (reading costs nothing)."""
    actor = APIFY_ACTORS[key].replace("/", "~")
    base = "https://api.apify.com/v2"
    runs = requests.get(f"{base}/acts/{actor}/runs", params={"token": token(), "desc": 1, "limit": 20},
                        timeout=60).json().get("data", {}).get("items", [])
    for r in runs:
        if r.get("status") not in ("SUCCEEDED", "ABORTED", "TIMED-OUT"):
            continue
        if match:
            rec = requests.get(f"{base}/key-value-stores/{r['defaultKeyValueStoreId']}/records/INPUT",
                               params={"token": token()}, timeout=60)
            inp = rec.json() if rec.ok else {}
            def same(k, v):
                if k == "channels":   # same market if the channel lists overlap
                    return bool(set(inp.get(k) or []) & set(v))
                return inp.get(k) == v
            if not all(same(k, v) for k, v in match.items()):
                continue
        items = requests.get(f"{base}/datasets/{r['defaultDatasetId']}/items",
                             params={"token": token(), "clean": 1, "limit": 20000}, timeout=120).json()
        if isinstance(items, list) and len(items) > 10:
            print(f"  [apify:{key}] reusing run {r['id']} ({r['status']}, {len(items)} items)")
            return items
    return None


def run_actor(key: str, payload: dict, max_charge_usd: float = 0.6, timeout: int = 290) -> list[dict]:
    """Run an actor synchronously and return its dataset items ([] on any failure).

    With SENTIX_REUSE_APIFY=1 the latest finished run with the same main input is read instead
    of starting a new one, so re-building the report spends no Apify credit.
    """
    if os.getenv("SENTIX_REUSE_APIFY") == "1":
        keys = {k: payload[k] for k in ("mode", "stocks", "channels", "catIds") if k in payload}
        got = reuse_items(key, keys)
        if got is not None:
            return got
    actor = APIFY_ACTORS[key].replace("/", "~")
    try:
        r = requests.post(API.format(actor=actor), json=payload, timeout=timeout + 30,
                          params={"token": token(), "timeout": timeout,
                                  "maxTotalChargeUsd": max_charge_usd})
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"  [apify:{key}] failed: {e}")
        return []
    if not isinstance(data, list):
        print(f"  [apify:{key}] error: {str(data)[:200]}")
        return []
    return data


def _mentions(text: str, asset: Asset) -> bool:
    t = text.lower()
    return any(k.lower() in t for k in asset.keywords + asset.lihkg)


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def naver(assets: list[Asset], since: datetime, per_stock: int = 400) -> list[dict]:
    items = run_actor("naver", {"stocks": [a.code for a in assets], "maxResults": per_stock,
                                "dateFrom": since.strftime("%Y-%m-%d")}, max_charge_usd=0.8)
    by_code = {a.code: a for a in assets}
    out = []
    for it in items:
        a = by_code.get(str(it.get("stockCode")))
        if not a or it.get("postType") not in (None, "normal") or not it.get("writtenAt"):
            continue
        ts = _dt(it["writtenAt"])
        if ts < since:
            continue
        out.append(make_post(
            source="naver", via="apify", exchange="KR", ticker=a.ticker, post_id=it.get("postId"),
            ts_utc=iso_utc(ts), text=f"{it.get('title') or ''}\n{clean_text(it.get('text'))}",
            likes=it.get("likes"), dislikes=it.get("dislikes"), views=it.get("views"),
            author=it.get("author", ""), author_followers=None, url=it.get("url", "")))
    return out


def lihkg(assets: list[Asset], since: datetime, max_items: int = 400) -> list[dict]:
    """财經台 (category 15) thread listing, matched to each asset by name / code."""
    items = run_actor("lihkg", {"mode": "thread-list", "catIds": ["15"], "maxItems": max_items,
                                "dateFrom": f"{max(1, (datetime.now(since.tzinfo) - since).days)}d"},
                      max_charge_usd=0.6)
    out = []
    for it in items:
        if not it.get("created_at"):
            continue
        ts = _dt(it["created_at"])
        text = f"{it.get('title') or ''}\n{it.get('own_text') or it.get('content') or ''}"
        for a in assets:
            if ts >= since and _mentions(text, a):
                out.append(make_post(
                    source="lihkg", via="apify", exchange="HK", ticker=a.ticker,
                    post_id=it.get("thread_id"), ts_utc=iso_utc(ts), text=text,
                    likes=it.get("like_count"), dislikes=it.get("dislike_count"),
                    replies=it.get("reply_count"), author=it.get("author", ""),
                    url=it.get("thread_url", "")))
    return out


def telegram(exchange: str, assets: list[Asset], channels, since: datetime,
             per_channel: int = 300) -> list[dict]:
    items = run_actor("telegram", {"mode": "channel", "channels": list(channels),
                                   "channelMaxMessages": per_channel,
                                   "channelAfterDate": since.strftime("%Y-%m-%d")},
                      max_charge_usd=0.8)
    out = []
    for it in items:
        if not it.get("date"):
            continue
        ts = _dt(it["date"])
        text = it.get("text") or ""
        if ts < since:
            continue
        reactions = sum((it.get("reactions") or {}).values()) if isinstance(it.get("reactions"), dict) else 0
        for a in assets:
            if _mentions(text, a):
                out.append(make_post(
                    source="telegram", via="apify", exchange=exchange, ticker=a.ticker,
                    post_id=f"{it.get('source_id')}/{it.get('id')}", ts_utc=iso_utc(ts), text=text,
                    likes=reactions, views=it.get("view_count"),
                    author=it.get("source_name", ""),
                    author_followers=(it.get("channel_info") or {}).get("subscribers"),
                    url=it.get("source_url", "")))
    return out
