"""Shared HTTP session and the one post format every source returns."""
from __future__ import annotations

import html
import re
import time
from datetime import datetime, timezone

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

_session = requests.Session()
_session.headers.update({"User-Agent": UA, "Accept-Language": "en,zh-HK;q=0.8,ko;q=0.7"})


def get(url: str, *, params=None, headers=None, timeout=25, tries=3, pause=0.4):
    """GET with small retry/backoff; returns Response or raises the last error."""
    err = None
    for i in range(tries):
        try:
            r = _session.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"{r.status_code} for {url}")
            time.sleep(pause)
            return r
        except requests.RequestException as e:  # network or retryable status
            err = e
            time.sleep(1.5 * (i + 1))
    raise err


def clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    t = re.sub(r"<br\s*/?>", "\n", raw)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    return re.sub(r"[ \t\r\f\v]+", " ", t).strip()


def to_int(v) -> int:
    """'1.2K' / '3M' / 12 / None -> int."""
    if v is None:
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().replace(",", "").upper()
    mult = 1
    if s.endswith("K"):
        mult, s = 1_000, s[:-1]
    elif s.endswith("M"):
        mult, s = 1_000_000, s[:-1]
    try:
        return int(float(s) * mult)
    except ValueError:
        return 0


def iso_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("naive datetime: convert to UTC first")
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_post(*, source, via, exchange, ticker, post_id, ts_utc, text, likes=0, dislikes=0,
              reposts=0, views=0, replies=0, author="", author_followers=None, url=""):
    return {
        "source": source, "via": via, "exchange": exchange, "ticker": ticker,
        "post_id": f"{source}:{post_id}", "ts_utc": ts_utc, "text": text[:4000],
        "likes": to_int(likes), "dislikes": to_int(dislikes), "reposts": to_int(reposts),
        "views": to_int(views), "replies": to_int(replies), "author": author,
        "author_followers": None if author_followers is None else to_int(author_followers),
        "url": url,
    }
