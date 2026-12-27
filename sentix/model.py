"""Next-session (n+1) price model with walk-forward, out-of-sample testing.

Three forecasters are compared on exactly the same test rows:
  naive      - tomorrow's close = today's close (random walk; the bar to beat)
  price      - ridge on price features only, trained on ~6 months of all tickers
  sentiment  - the price model plus a sentiment overlay: a heavily shrunk ridge that explains the
               price model's leftover error with social sentiment, mention spikes and news stance,
               trained only on days that have sentiment

Walk-forward: to predict the row of day t, a model may only train on rows whose target
(the close of day t's predecessor's next day) was already known before day t closed.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

PRICE_FEATS = ["r1", "r5", "rsi_c", "ma_gap", "vol_z"]
SOCIAL_FEATS = ["sent_w", "mention_z", "news_s"]
SENT_FEATS = PRICE_FEATS + SOCIAL_FEATS


def price_features(bars: pd.DataFrame) -> pd.DataFrame:
    from .levels import rsi
    c = bars["close"]
    f = pd.DataFrame(index=bars.index)
    f["close"] = c
    f["r1"] = np.log(c / c.shift(1))
    f["r5"] = np.log(c / c.shift(5))
    f["rsi_c"] = (rsi(c) - 50) / 50
    f["ma_gap"] = c / c.rolling(20).mean() - 1
    lv = np.log1p(bars["volume"].astype(float))
    f["vol_z"] = (lv - lv.rolling(20).mean()) / lv.rolling(20).std()
    f["y"] = np.log(c.shift(-1) / c)          # target: next-session log return
    return f


class Ridge:
    """Standardised ridge regression (closed form) - small, stable, no extra dependency."""

    def __init__(self, alpha: float = 5.0):
        self.alpha = alpha

    def fit(self, X: np.ndarray, y: np.ndarray):
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        Z = (X - self.mu) / self.sd
        self.b0 = y.mean()
        A = Z.T @ Z + self.alpha * np.eye(Z.shape[1])
        self.w = np.linalg.solve(A, Z.T @ (y - self.b0))
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        return self.b0 + ((X - self.mu) / self.sd) @ self.w


def _clip(r: np.ndarray, cap: float = 0.08) -> np.ndarray:
    return np.clip(r, -cap, cap)


def walk_forward(panel: pd.DataFrame, test_days: list) -> pd.DataFrame:
    """panel: rows (ticker, date) with PRICE/SENT features, 'y', 'close', 'has_sent'."""
    rows = []
    for d in test_days:
        test = panel[(panel["date"] == d) & panel["y"].notna()]
        if test.empty:
            continue
        past = panel[(panel["date"] < d) & panel["y"].notna()]
        price_m, overlay_m, n_s = _fit(past)
        pr = price_m.predict(np.nan_to_num(test[PRICE_FEATS].to_numpy(dtype=float))) if price_m else np.zeros(len(test))
        ov = overlay_m.predict(test[SOCIAL_FEATS].fillna(0).to_numpy(dtype=float)) if overlay_m else np.zeros(len(test))
        for i, (_, r) in enumerate(test.iterrows()):
            rows.append({"ticker": r["ticker"], "date": d, "close": r["close"],
                         "actual_close": r["close"] * np.exp(r["y"]), "y": r["y"],
                         "naive": 0.0, "price": float(_clip(pr[i:i+1])[0]),
                         "sentiment": float(_clip(pr[i:i+1] + ov[i:i+1])[0]), "n_sent_train": n_s})
    return pd.DataFrame(rows)


def _fit(known: pd.DataFrame):
    """Price ridge on all history + sentiment overlay ridge on the price model's residuals."""
    p = known.dropna(subset=PRICE_FEATS)
    price_m = Ridge(alpha=5).fit(p[PRICE_FEATS].to_numpy(), p["y"].to_numpy()) if len(p) > 30 else None
    s = known[known["has_sent"]].dropna(subset=PRICE_FEATS)
    overlay_m = None
    if price_m is not None and len(s) >= 10:
        resid = s["y"].to_numpy() - price_m.predict(s[PRICE_FEATS].to_numpy())
        overlay_m = Ridge(alpha=50).fit(s[SOCIAL_FEATS].fillna(0).to_numpy(dtype=float), resid)
        overlay_m.b0 = 0.0          # the overlay may only shift a forecast through the sentiment terms
    return price_m, overlay_m, len(s)


def score_table(bt: pd.DataFrame) -> list[dict]:
    out = []
    for m in ("naive", "price", "sentiment"):
        if bt.empty:
            break
        err_pct = (np.exp(bt[m]) - np.exp(bt["y"])).abs() * 100      # abs % error of predicted close
        hit = (np.sign(bt[m]) == np.sign(bt["y"]))[bt[m] != 0]
        out.append({"model": m, "n": int(len(bt)), "mae_pct": float(err_pct.mean()),
                    "rmse_pct": float(np.sqrt((err_pct ** 2).mean())),
                    "direction_hit": None if hit.empty else float(hit.mean())})
    return out


def fit_final(panel: pd.DataFrame):
    """Models trained on every row with a known target, for the live n+1 forecast."""
    price_m, overlay_m, _ = _fit(panel[panel["y"].notna()])
    return price_m, overlay_m
