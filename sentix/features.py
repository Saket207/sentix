"""Turn posts + news into one row per (ticker, trading day), with no look-ahead.

A post belongs to the first trading session whose close is AFTER the post.
So a post written after today's close only affects tomorrow's row.
"""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import sentiment
from .config import Exchange


def session_for(ts_utc: pd.Timestamp, trading_days: list, close_utc: str) -> object | None:
    hh, mm = map(int, close_utc.split(":"))
    for d in trading_days:
        close = datetime(d.year, d.month, d.day, hh, mm, tzinfo=timezone.utc)
        if ts_utc < close:
            return d
    return None  # after the last known close -> belongs to the next (unknown) session


def score_posts(posts: pd.DataFrame) -> pd.DataFrame:
    if posts.empty:
        return posts.assign(sent=[], why=[], weight=[])
    s = posts["text"].map(sentiment.score)
    posts = posts.copy()
    posts["sent"] = s.map(lambda x: x[0])
    posts["why"] = s.map(lambda x: " ".join(x[1][:6]))
    posts["weight"] = [sentiment.engagement_weight(r) for r in posts.to_dict("records")]
    return posts


def daily_social(posts: pd.DataFrame, bars: pd.DataFrame, ex: Exchange) -> pd.DataFrame:
    """Aggregate scored posts of one ticker onto its trading days (+ a 'next' bucket)."""
    days = list(bars.index)
    if posts.empty:
        return pd.DataFrame(columns=["mentions", "sent_w", "pos_share", "eng"])
    ts = pd.to_datetime(posts["ts_utc"], utc=True)
    posts = posts.assign(session=[session_for(t, days, ex.close_utc) or "next" for t in ts])
    g = posts.groupby("session")
    out = pd.DataFrame({
        "mentions": g.size(),
        "sent_w": g.apply(lambda x: np.average(x["sent"], weights=x["weight"]), include_groups=False),
        "pos_share": g.apply(lambda x: ((x["sent"] > 0).sum() + 1) / ((x["sent"] != 0).sum() + 2),
                             include_groups=False),
        "eng": g["weight"].sum(),
    })
    return out
