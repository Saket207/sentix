"""End-to-end run: scrape -> score -> align -> model -> backtest -> report data."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import features, levels, model, news, prices, sentiment
from .config import EXCHANGES, HOLIDAYS, LOOKBACK_DAYS, TELEGRAM_CHANNELS, Exchange
from .sources import apify, direct

ROOT = Path(__file__).resolve().parents[1]
DATA, DOCS = ROOT / "data", ROOT / "docs"


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip())


# ------------------------------------------------------------------ collection
def collect_posts(ex: Exchange, since: datetime, use_apify: bool, min_per_source: int = 5) -> pd.DataFrame:
    assets = list(ex.assets)
    posts: list[dict] = []
    if use_apify:
        print(f"  apify: {ex.sources}")
        for src in ex.sources:
            if src == "naver":
                posts += apify.naver(assets, since)
            elif src == "lihkg":
                posts += apify.lihkg(assets, since)
            elif src == "telegram":
                posts += apify.telegram(ex.key, assets, TELEGRAM_CHANNELS[ex.key], since)
    # top up (source, asset) pairs that are thin or do not reach back to the window start
    # with the free direct reader of the same site
    for a in assets:
        for src in ex.sources:
            mine = [p["ts_utc"] for p in posts if p["ticker"] == a.ticker and p["source"] == src]
            covers = bool(mine) and min(mine) <= (since + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            if len(mine) >= min_per_source and covers:
                continue
            try:
                if src == "naver":
                    extra = direct.naver(a, since)
                elif src == "lihkg":
                    extra = direct.lihkg(a, since)
                else:
                    extra = direct.telegram(a, ex.key, TELEGRAM_CHANNELS[ex.key], since)
            except Exception as e:  # one broken page must not stop the run
                print(f"  [direct:{src}] {a.ticker}: {e}")
                extra = []
            print(f"  direct {src:<8} {a.ticker:<10} +{len(extra)}")
            posts += extra
    df = pd.DataFrame(posts)
    if df.empty:
        return df
    return df.drop_duplicates(subset=["ticker", "post_id"]).reset_index(drop=True)


def next_session(d, ex_key: str = "") -> str:
    n = pd.Timestamp(d) + pd.offsets.BDay(1)
    while n.strftime("%Y-%m-%d") in HOLIDAYS.get(ex_key, set()) or n.weekday() >= 5:
        n += pd.Timedelta(days=1)
    return n.strftime("%Y-%m-%d")


# ------------------------------------------------------------------ main run
def run(days: int = LOOKBACK_DAYS, use_apify: bool | None = None, cached: bool = False) -> dict:
    load_env()
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    use_apify = bool(apify.token()) if use_apify is None else use_apify
    (DATA / "raw").mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(exist_ok=True)

    panel_rows, per_ticker, all_news, source_counts = [], {}, [], {}
    for ex in EXCHANGES:
        print(f"[{ex.key}] collecting posts since {since:%Y-%m-%d %H:%M} UTC")
        raw = DATA / "raw" / f"posts_{ex.key}.csv"
        if cached and raw.exists():   # re-score saved posts: no scraping, no Apify credit
            got = pd.read_csv(raw, encoding="utf-8-sig", keep_default_na=False)
            got = got[[c for c in got.columns if c not in ("sent", "why", "weight")]]
            for c in ("likes", "dislikes", "reposts", "views", "replies"):
                got[c] = pd.to_numeric(got[c], errors="coerce").fillna(0).astype(int)
            got["author_followers"] = pd.to_numeric(got["author_followers"], errors="coerce")
            got["author_followers"] = got["author_followers"].astype(object).where(got["author_followers"].notna(), None)
            print(f"  cached posts: {len(got)}")
        else:
            got = collect_posts(ex, since, use_apify)
            got.to_csv(raw, index=False, encoding="utf-8-sig")
        posts = features.score_posts(got)
        for a in ex.assets:
            bars = prices.daily_bars(a.ticker)
            p = posts[posts["ticker"] == a.ticker] if not posts.empty else posts
            soc = features.daily_social(p, bars, ex)
            ncache = DATA / "raw" / f"news_{a.ticker}.json"
            if cached and ncache.exists():
                nws = json.loads(ncache.read_text(encoding="utf-8"))
            else:
                nws = news.fetch(a, since)
                ncache.write_text(json.dumps(nws, ensure_ascii=False), encoding="utf-8")
            all_news += nws
            f = model.price_features(bars)
            f["ticker"], f["exchange"] = a.ticker, ex.key
            f["date"] = f.index
            win = [d for d in bars.index if pd.Timestamp(d) >= pd.Timestamp(since.date())]
            f["has_sent"] = f["date"].isin(win)
            f["mentions"] = soc["mentions"].reindex(f.index).fillna(0) if not soc.empty else 0.0
            f["sent_w"] = soc["sent_w"].reindex(f.index).fillna(0) if not soc.empty else 0.0
            lm = np.log1p(f.loc[f["has_sent"], "mentions"].astype(float))
            f["mention_z"] = ((np.log1p(f["mentions"].astype(float)) - lm.mean()) / (lm.std() + 1e-9)).where(f["has_sent"], 0)
            f["news_s"] = _news_by_day(nws, f.index, ex.close_utc)
            panel_rows.append(f)
            per_ticker[a.ticker] = {"asset": a, "ex": ex, "bars": bars, "posts": p, "soc": soc,
                                    "news": nws}
            for _, r in p.iterrows():
                key = (ex.key, r["source"], r["via"])
                source_counts[key] = source_counts.get(key, 0) + 1
            print(f"  {a.ticker:<10} posts={len(p):>5} news={len(nws)} bars={len(bars)}")

    panel = pd.concat(panel_rows, ignore_index=True)
    panel.to_csv(DATA / "panel.csv", index=False)

    # ---- out-of-sample check: walk forward over every sentiment-window day with a known outcome
    win_days = sorted(panel.loc[panel["has_sent"] & panel["y"].notna(), "date"].unique())
    bt = model.walk_forward(panel, win_days)
    scores = model.score_table(bt)
    bt.to_csv(DATA / "backtest.csv", index=False)
    best = min((s for s in scores if s["model"] != "naive"), key=lambda s: s["mae_pct"], default=None)

    price_m, sent_m = model.fit_final(panel)
    report = _assemble(per_ticker, panel, price_m, sent_m, best, now, since)
    report["backtest"] = {"scores": scores, "rows": bt.assign(date=bt["date"].astype(str)).round(6).to_dict("records") if not bt.empty else [],
                          "chosen": best["model"] if best else "price"}
    report["news"] = all_news
    report["sources"] = [{"exchange": k[0], "source": k[1], "via": k[2], "posts": v}
                         for k, v in sorted(source_counts.items())]
    _ledger(report)
    (DOCS / "data.js").write_text("window.SENTIX = " + json.dumps(report, ensure_ascii=False, default=str) + ";\n",
                                  encoding="utf-8")
    (DATA / "latest.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("report -> docs/data.js")
    return report


def _news_by_day(nws: list[dict], days, close_utc: str) -> pd.Series:
    hh, mm = map(int, close_utc.split(":"))
    vals = []
    for d in days:
        close = datetime(d.year, d.month, d.day, hh, mm, tzinfo=timezone.utc)
        s = [n["score"] for n in nws if n.get("published")
             and close - timedelta(days=3) <= pd.Timestamp(n["published"]).to_pydatetime() < close]
        vals.append(float(np.mean(s)) if s else 0.0)
    return pd.Series(vals, index=days)


def _position(pred_ret: float, sent: float, price: float, sup, res, atr_v: float) -> dict:
    if pred_ret > 0.003 and sent >= 0:
        side = "Long"
    elif pred_ret < -0.003 and sent <= 0:
        side = "Short"
    else:
        return {"side": "Flat", "reason": "model and crowd do not agree strongly enough"}
    if side == "Long":
        stop = sup[0][0] if sup else price - 1.5 * atr_v
        target = res[0][0] if res else price + 2 * atr_v
    else:
        stop = res[0][0] if res else price + 1.5 * atr_v
        target = sup[0][0] if sup else price - 2 * atr_v
    rr = abs(target - price) / max(abs(price - stop), 1e-9)
    return {"side": side, "entry": price, "stop": stop, "target": target, "rr": rr,
            "reason": "forecast and sentiment point the same way"}


def _assemble(per_ticker, panel, price_m, sent_m, best, now, since) -> dict:
    exchanges = {}
    for t, d in per_ticker.items():
        a, ex, bars, p, soc = d["asset"], d["ex"], d["bars"], d["posts"], d["soc"]
        last = panel[(panel["ticker"] == t)].iloc[-1]
        xp = last[model.PRICE_FEATS].to_numpy(dtype=float).reshape(1, -1)
        pr = float(np.clip(price_m.predict(np.nan_to_num(xp)), -0.08, 0.08)[0])
        sr = None
        if sent_m is not None:
            xs = last[model.SOCIAL_FEATS].to_numpy(dtype=float).reshape(1, -1)
            raw = price_m.predict(np.nan_to_num(xp)) + sent_m.predict(np.nan_to_num(xs))
            sr = float(np.clip(raw, -0.08, 0.08)[0])
        use = sr if (best and best["model"] == "sentiment" and sr is not None) else pr
        close = float(bars["close"].iloc[-1])
        sup, res = levels.swing_levels(bars)
        piv = levels.pivots(bars)
        atr_v = float(levels.atr(bars).iloc[-1])
        social_s = float(np.average(p["sent"], weights=p["weight"])) if len(p) else 0.0
        recent = p[pd.to_datetime(p["ts_utc"]) >= pd.Timestamp(now - timedelta(days=3))] if len(p) else p
        recent_s = float(np.average(recent["sent"], weights=recent["weight"])) if len(recent) else 0.0
        news_s = float(np.mean([n["score"] for n in d["news"]])) if d["news"] else 0.0
        combo = 0.7 * social_s + 0.3 * news_s
        pos_n = int((p["sent"] > 0).sum()) if len(p) else 0
        neg_n = int((p["sent"] < 0).sum()) if len(p) else 0
        tops = p.assign(rank=p["weight"] * p["sent"].abs()).sort_values("rank", ascending=False) if len(p) else p
        top_posts = [{"source": r["source"], "ts": r["ts_utc"], "sent": round(r["sent"], 3),
                      "why": r["why"], "text": r["text"][:220], "url": r["url"],
                      "views": int(r["views"]), "likes": int(r["likes"])}
                     for _, r in tops.head(6).iterrows() if r["sent"] != 0]
        daily = []
        for dd, r in soc.iterrows():
            daily.append({"session": str(dd), "mentions": int(r["mentions"]), "sent": round(float(r["sent_w"]), 4)})
        exchanges.setdefault(ex.key, {"key": ex.key, "name": ex.name, "currency": ex.currency,
                                      "sources": list(ex.sources), "tickers": []})
        exchanges[ex.key]["tickers"].append({
            "ticker": t, "code": a.code, "name": a.name, "price": close,
            "price_date": str(bars.index[-1]), "change_1d": float(bars["close"].pct_change().iloc[-1]),
            "mentions": int(len(p)), "by_source": p["source"].value_counts().to_dict() if len(p) else {},
            "social_sent": social_s, "recent_sent": recent_s, "news_sent": news_s,
            "score": combo, "direction": sentiment.label(combo),
            "momentum": "Rising" if recent_s > social_s + 0.03 else "Fading" if recent_s < social_s - 0.03 else "Steady",
            "pos_posts": pos_n, "neg_posts": neg_n,
            "pred": {"session": next_session(bars.index[-1], ex.key), "ret": use, "price": close * float(np.exp(use)),
                     "ret_price_model": pr, "ret_sent_model": sr,
                     "model": best["model"] if best else "price"},
            "levels": {"support": [[round(x, 4), n] for x, n in sup], "resistance": [[round(x, 4), n] for x, n in res],
                       "pivot": {k: round(float(v), 4) for k, v in piv.items()}, "atr": atr_v},
            "position": _position(use, combo, close, sup, res, atr_v),
            "rsi": float(last["rsi_c"] * 50 + 50) if pd.notna(last["rsi_c"]) else None,
            "history": [{"d": str(i), "c": round(float(v), 4)} for i, v in bars["close"].tail(60).items()],
            "daily": daily, "top_posts": top_posts,
            "news": [{"title": n["title"], "url": n["url"], "published": n["published"],
                      "score": n["score"], "summary": n["summary"][:240]} for n in d["news"]],
        })
    for e in exchanges.values():
        e["tickers"].sort(key=lambda x: (-x["mentions"], -x["score"]))
    return {"generated_utc": now.strftime("%Y-%m-%d %H:%M UTC"), "window_from": since.strftime("%Y-%m-%d"),
            "lookback_days": LOOKBACK_DAYS, "exchanges": list(exchanges.values())}


def _ledger(report: dict):
    """Append each live forecast so `python -m sentix check` can score it once the day closes."""
    path = DATA / "predictions.csv"
    rows = [{"made_utc": report["generated_utc"], "ticker": t["ticker"], "base_date": t["price_date"],
             "base_close": t["price"], "target_session": t["pred"]["session"],
             "pred_close": t["pred"]["price"], "pred_ret": t["pred"]["ret"], "model": t["pred"]["model"]}
            for e in report["exchanges"] for t in e["tickers"]]
    new = pd.DataFrame(rows)
    if path.exists():
        old = pd.read_csv(path)
        new = pd.concat([old, new]).drop_duplicates(subset=["ticker", "target_session"], keep="first")
    new.to_csv(path, index=False)


def check() -> pd.DataFrame:
    """Score saved forecasts against the real close of their target session."""
    path = DATA / "predictions.csv"
    if not path.exists():
        print("no predictions yet - run first")
        return pd.DataFrame()
    led = pd.read_csv(path)
    out = []
    for _, r in led.iterrows():
        bars = prices.daily_bars(r["ticker"], "1mo")
        later = bars[[str(i) > str(r["base_date"]) for i in bars.index]]
        if later.empty:
            out.append({**r, "actual_close": None, "abs_err_pct": None, "direction_ok": None})
            continue
        act = float(later["close"].iloc[0])
        out.append({**r, "actual_session": str(later.index[0]), "actual_close": act,
                    "abs_err_pct": abs(r["pred_close"] - act) / act * 100,
                    "direction_ok": bool(np.sign(r["pred_close"] - r["base_close"]) == np.sign(act - r["base_close"]))})
    res = pd.DataFrame(out)
    res.to_csv(DATA / "checked.csv", index=False)
    done = res.dropna(subset=["actual_close"])
    print(res.to_string(index=False) if len(res) < 40 else res.tail(20).to_string(index=False))
    if len(done):
        print(f"\nscored {len(done)}: MAE {done['abs_err_pct'].mean():.2f}%  direction {done['direction_ok'].mean():.0%}")
    return res
