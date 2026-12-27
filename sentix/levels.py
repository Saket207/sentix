"""Support / resistance and simple technicals from daily bars."""
from __future__ import annotations

import numpy as np
import pandas as pd


def pivots(df: pd.DataFrame) -> dict:
    """Classic floor-trader pivots from the last completed bar that had a real range
    (a half-day or data-glitch bar with high == low would make every level identical)."""
    ranged = df[(df["high"] - df["low"]) > 0]
    bar = ranged.iloc[-1] if len(ranged) else df.iloc[-1]
    h, l, c = bar["high"], bar["low"], bar["close"]
    p = (h + l + c) / 3
    return {"P": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + (h - l), "S2": p - (h - l)}


def swing_levels(df: pd.DataFrame, window: int = 3, lookback: int = 90, tol: float = 0.015):
    """Cluster recent swing highs/lows (local extrema) into price zones.

    Returns (supports below price, resistances above price), nearest first, each with a touch count.
    """
    d = df.tail(lookback)
    hi, lo = d["high"].to_numpy(), d["low"].to_numpy()
    pts = []
    for i in range(window, len(d) - window):
        if hi[i] == hi[i - window:i + window + 1].max():
            pts.append(hi[i])
        if lo[i] == lo[i - window:i + window + 1].min():
            pts.append(lo[i])
    pts.sort()
    zones: list[list[float]] = []
    for x in pts:
        if zones and abs(x - np.mean(zones[-1])) / x <= tol:
            zones[-1].append(x)
        else:
            zones.append([x])
    price = float(d["close"].iloc[-1])
    levels = [(float(np.mean(z)), len(z)) for z in zones]
    sup = sorted([z for z in levels if z[0] < price], key=lambda z: price - z[0])[:3]
    res = sorted([z for z in levels if z[0] > price], key=lambda z: z[0] - price)[:3]
    return sup, res


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    diff = close.diff()
    up = diff.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-diff.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()
