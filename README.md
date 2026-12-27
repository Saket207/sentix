# sentix

**Retail-crowd sentiment for Hong Kong and Korean stocks, turned into a next-session price forecast and checked out of sample.**

sentix scrapes 10 days of social posts about 5 HKEX and 5 KRX stocks with Apify, adds recent news from Exa, scores every post in Cantonese, Chinese, Korean and English, lines each post up with the exchange's closing bell, and forecasts the close of the next trading session (n+1). It then tests itself with a walk-forward backtest and saves every live forecast so it can be scored later.

**Live report:** https://saket207.github.io/sentix/ · **Demo video (54 s):** https://saket207.github.io/sentix/sentix-demo.mp4

![sentix report](docs/preview.png)

---

## What it does

| Step | What happens |
|---|---|
| 1. Ingest social posts | Apify actors scrape **2 sources per exchange**: **LIHKG + Telegram** for Hong Kong, **Naver 종목토론실 + Telegram** for Korea. Searches use tickers, cashtags (`$0700`) and local names (騰訊, 삼성전자). |
| 2. Ingest news | Exa returns the last 10 days of news per stock. Exa's summary gives each article a one-word stance (Bullish / Bearish / Neutral). |
| 3. Ingest prices | Daily OHLCV bars from Yahoo Finance (6 months). |
| 4. Align (no look-ahead) | Each post is stored with a UTC timestamp, its text, likes, dislikes, views, replies and channel followers. It is assigned to the **first session whose close (HK 08:00 UTC, KRX 06:30 UTC) comes after the post**, so a post written after today's close only counts toward tomorrow. |
| 5. Score | Lexicon sentiment with negation handling (唔會升 counts as negative), weighted by engagement: `1 + log(1 + views/100 + likes + replies + 2·reposts)`, scaled up by channel followers. |
| 6. Extract per ticker | Ticker, name, current price, mentions, sentiment score, direction (Bullish / Neutral / Bearish), crowd momentum (Rising / Steady / Fading), suggested position with entry, stop and target, swing support and resistance levels, floor pivots, ATR and RSI. |
| 7. Report | A visual report for each exchange, sorted by mentions and then by sentiment score: [`docs/index.html`](docs/index.html). |
| 8. Predict and check | Forecasts the n+1 close, runs a walk-forward backtest against a random walk, and keeps a forecast ledger that `python -m sentix check` scores after the close. |

## Latest run (27 Dec 2026, window 17–27 Dec)

11,626 posts and 80 news articles were scored. The next session after the 24 Dec close is **28 Dec 2026** (both exchanges were closed on 25 Dec).

| Exch. | Stock | Close | Mentions | Score | Direction | n+1 forecast | Position |
|---|---|---:|---:|---:|---|---:|---|
| HK | Alibaba `9988.HK` | 83.65 | 19 | +0.112 | Bullish | 83.47 (−0.21%) | Flat |
| HK | Tencent `0700.HK` | 358.80 | 17 | −0.039 | Neutral | 357.36 (−0.40%) | Short |
| HK | HSBC `0005.HK` | 123.50 | 11 | +0.193 | Bullish | 122.96 (−0.44%) | Flat |
| HK | Meituan `3690.HK` | 71.40 | 5 | +0.260 | Bullish | 71.11 (−0.41%) | Flat |
| HK | Xiaomi `1810.HK` | 25.22 | 5 | +0.225 | Bullish | 25.12 (−0.38%) | Flat |
| KR | Samsung Electronics `005930.KS` | 183,700 | 3,038 | +0.091 | Bullish | 182,928 (−0.42%) | Flat |
| KR | SK hynix `000660.KS` | 1,178,000 | 3,026 | +0.174 | Bullish | 1,178,381 (+0.03%) | Flat |
| KR | Hyundai Motor `005380.KS` | 326,500 | 2,737 | +0.234 | Bullish | 320,524 (−1.85%) | Flat |
| KR | NAVER `035420.KS` | 158,500 | 2,333 | −0.050 | Neutral | 157,367 (−0.72%) | Short |
| KR | Kakao `035720.KS` | 30,900 | 435 | −0.085 | Bearish | 30,683 (−0.70%) | Short |

The position is "Long" or "Short" only when the forecast and the crowd point the same way. The stop goes at the nearest swing level and the target at the next level.

## Does it work? Out-of-sample results

Walk-forward test: for each day in the sentiment window, the models are trained only on rows whose outcome was already known, then they predict that day. All three models are scored on the same **50 forecasts**.

| Model | MAE of predicted close | RMSE | Direction hit |
|---|---:|---:|---:|
| Random walk (close = last close) | **1.91%** | 3.02% | – |
| Price-only ridge (returns, RSI, MA gap, volume) | 2.11% | 3.19% | 38% |
| Price + sentiment overlay | 2.57% | 3.86% | 32% |

**Honest read:** on this 10-day sample, neither model beat the random walk. The sentiment overlay did not improve on price alone. With only about 5 test sessions per stock, this test is small and noisy, and it can't show that sentiment has no value. It does show that the signal is not strong enough to trade on from 10 days of data. The live forecast uses the model with the lower out-of-sample error (price-only), and the report shows both models side by side.

One change was made after seeing results, and it is recorded here: the first sentiment model was a separate ridge trained only on the sentiment days (MAE 2.95%). I replaced it with the price model plus a heavily shrunk sentiment overlay (MAE 2.57%). I did not tune it any further, to avoid fitting to the test days.

## Sources, actors and what each one returned

| Exchange | Source | Apify actor | Posts used |
|---|---|---|---:|
| HK | LIHKG 財經台 | [`claude_code_reviewer/lihkg-scraper-en`](https://apify.com/claude_code_reviewer/lihkg-scraper-en) (mode `thread-list`, cat 15) | 1 via Apify |
| HK | Telegram | [`lofomachines/telegram-keyword-search-scraper`](https://apify.com/lofomachines/telegram-keyword-search-scraper) (mode `channel`) | 8 via Apify + 48 direct |
| KR | Naver 종목토론실 | [`hgservices/naver-stock-discussion-scraper`](https://apify.com/hgservices/naver-stock-discussion-scraper) | 319 via Apify + 10,969 direct |
| KR | Telegram | [`lofomachines/telegram-keyword-search-scraper`](https://apify.com/lofomachines/telegram-keyword-search-scraper) (mode `channel`) | 277 via Apify + 4 direct |
| both | News | Exa `/search` with `summary` | 80 articles |

**Why "direct" as well:** the Apify free plan has $5 of credit a month. One Naver run with 400 posts cost about $0.80, which only covers a few hours of Samsung's board. So when an actor's results are thin, or don't reach back to the start of the window, sentix tops them up with a small free reader of the **same public page** (`sentix/sources/direct.py`). Every post records `via = apify | direct`, and the report counts both.

**Hong Kong is thin.** LIHKG's search for single stocks finds few threads in 10 days, and its public API began refusing repeated requests during testing. Futu, AAStocks and ETNet have no working Apify actor. The Hong Kong social signal is therefore built mostly from Telegram channels (ETNet, Sing Tao, RTHK, Jin10, FT Chinese, Zaobao, Yicai).

## Run it

```bash
python -m venv .venv && .venv\Scripts\activate          # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env                                     # add APIFY_TOKEN and EXA_API_KEY

python -m sentix run                 # scrape (Apify + top-ups), score, backtest, forecast -> docs/data.js
python -m sentix run --reuse-apify   # read the latest finished Apify runs instead of paying for new ones
python -m sentix run --cached        # re-score saved posts and news: no scraping, no credit
python -m sentix run --no-apify      # free direct readers only
python -m sentix check               # score saved forecasts against the real closes
python tests/test_core.py            # offline tests (sentiment, alignment, levels, ridge, walk-forward)
```

Open `docs/index.html` in a browser, or see the live link above.

## Project layout

```
sentix/
  config.py        stocks, keywords, Telegram channels, Apify actor IDs, holidays
  sources/apify.py Apify actor runs (and free reuse of finished runs)
  sources/direct.py free readers of the same public pages (Naver, LIHKG, Telegram web preview)
  news.py          Exa news + stance
  prices.py        Yahoo Finance daily bars
  sentiment.py     multilingual lexicon scorer + engagement weight
  features.py      UTC session alignment and daily aggregation
  levels.py        swing support/resistance, pivots, RSI, ATR
  model.py         ridge models, walk-forward backtest, scoring
  pipeline.py      end-to-end run, report data, forecast ledger, check
docs/              the visual report (static, GitHub Pages)
data/              panel, backtest, forecasts (raw posts stay local and are not committed)
tests/             offline tests
```

## Limits

- 10 days of sentiment is a small sample, so the backtest has only 50 forecasts.
- The lexicon scorer is easy to trace, but it misses sarcasm and context. A multilingual transformer would be the next step.
- Naver's busiest boards (Samsung, SK hynix) post more than 3,000 times in 10 days. The free reader stops at 3,000 posts, so for those boards it covers the most recent days.
- Holiday calendars are hard-coded for late 2026 and early 2027.
- This is not investment advice.
