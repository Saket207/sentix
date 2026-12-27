"""Offline checks for the parts that decide correctness (no network)."""
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

from sentix import features, levels, model, sentiment
from sentix.config import HKEX, KRX


def test_sentiment_languages_and_negation():
    assert sentiment.score("騰訊今日爆升，突破新高")[0] > 0
    assert sentiment.score("小米插水，跌穿支持")[0] < 0
    assert sentiment.score("삼성전자 급등 가즈아 🚀")[0] > 0
    assert sentiment.score("하이닉스 폭락 손절")[0] < 0
    assert sentiment.score("Tencent beats estimates, shares surge")[0] > 0
    assert sentiment.score("唔會升")[0] < 0            # Cantonese negation flips "rise"
    assert sentiment.score("hello world") == (0.0, [])
    s, _ = sentiment.score("升")
    assert 0 < s < 1                                   # a single word is never a full +1


def test_engagement_weight_grows_with_reach():
    small = sentiment.engagement_weight({"views": 10})
    big = sentiment.engagement_weight({"views": 100000, "likes": 50, "author_followers": 20000})
    assert big > small >= 1


def test_post_goes_to_first_session_closing_after_it():
    days = [date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)]
    before_close = pd.Timestamp("2026-12-23T07:59:00Z")      # HK closes 08:00 UTC
    after_close = pd.Timestamp("2026-12-23T08:01:00Z")
    assert features.session_for(before_close, days, HKEX.close_utc) == date(2026, 12, 23)
    assert features.session_for(after_close, days, HKEX.close_utc) == date(2026, 12, 24)
    late = pd.Timestamp("2026-12-24T07:00:00Z")              # after KRX 06:30 UTC close
    assert features.session_for(late, days, KRX.close_utc) is None   # -> next, unknown session


def _bars(n=120, seed=0):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    idx = pd.Index(pd.bdate_range("2026-06-01", periods=n).date, name="date")
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c,
                         "volume": rng.integers(1e5, 1e6, n)}, index=idx)


def test_levels_are_on_the_right_side_of_price():
    b = _bars()
    sup, res = levels.swing_levels(b)
    price = b["close"].iloc[-1]
    assert all(x < price for x, _ in sup) and all(x > price for x, _ in res)
    p = levels.pivots(b)
    assert p["S2"] <= p["S1"] <= p["P"] <= p["R1"] <= p["R2"]


def test_ridge_recovers_a_simple_relation():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(300, 3))
    y = 0.5 * X[:, 0] - 0.2 * X[:, 2] + rng.normal(0, 0.01, 300)
    m = model.Ridge(alpha=0.1).fit(X, y)
    assert np.allclose(m.w / m.sd, [0.5, 0, -0.2], atol=0.02)


def test_walk_forward_never_trains_on_the_test_day():
    frames = []
    for t in ("A", "B"):
        f = model.price_features(_bars(seed=hash(t) % 100))
        f["ticker"], f["date"] = t, f.index
        f["has_sent"] = f.index >= f.index[-8]
        for c in ("sent_w", "mention_z", "news_s"):
            f[c] = 0.0
        frames.append(f)
    panel = pd.concat(frames, ignore_index=True)
    test_days = sorted(panel.loc[panel["has_sent"] & panel["y"].notna(), "date"].unique())
    bt = model.walk_forward(panel, test_days)
    assert len(bt) == 2 * len(test_days)
    # poison: a leak would let the model see each test row's own target; check training size grows
    sizes = bt.groupby("date")["n_sent_train"].first().tolist()
    assert sizes == sorted(sizes) and sizes[0] == 0
    scores = {s["model"]: s for s in model.score_table(bt)}
    assert scores["naive"]["direction_hit"] is None or scores["naive"]["n"] > 0


if __name__ == "__main__":
    import sys
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                fails += 1; print("FAIL", name, repr(e))
    sys.exit(1 if fails else 0)
