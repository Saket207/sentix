"""Free fallback readers for the same public pages the Apify actors scrape.

Used when APIFY_TOKEN is not set, so the pipeline still runs end to end.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..config import Asset
from .common import clean_text, get, iso_utc, make_post, to_int

KST = ZoneInfo("Asia/Seoul")


# ---------------------------------------------------------------- Naver 종목토론실
def naver(asset: Asset, since: datetime, max_pages: int = 30) -> list[dict]:
    url = "https://m.stock.naver.com/front-api/discussion/list"
    out, offset = [], None
    for _ in range(max_pages):
        params = {"discussionType": "domesticStock", "itemCode": asset.code, "pageSize": 100,
                  "isHolderOnly": "false", "excludesItemNews": "false",
                  "isItemNewsOnly": "false", "isCleanbotPassed": "false"}
        if offset:
            params["offset"] = offset
        res = get(url, params=params).json().get("result") or {}
        posts = res.get("posts") or []
        if not posts:
            break
        oldest = None
        for p in posts:
            ts = datetime.fromisoformat(p["writtenAt"]).replace(tzinfo=KST)
            oldest = ts
            if ts < since:
                continue
            if p.get("postType") not in (None, "normal"):
                continue  # skip automatic price alerts / news reposts
            w = p.get("writer") or {}
            text = (p.get("title") or "") + "\n" + clean_text(p.get("contentSwReplaced"))
            out.append(make_post(
                source="naver", via="direct", exchange="KR", ticker=asset.ticker,
                post_id=p["id"], ts_utc=iso_utc(ts), text=text,
                likes=p.get("recommendCount"), dislikes=p.get("notRecommendCount"),
                views=p.get("viewCount"), replies=p.get("commentCount"),
                author=w.get("nickname", ""), author_followers=None,
                url=f"https://stock.naver.com/domestic/stock/{asset.code}/discussion/{p['id']}"))
        offset = res.get("lastOffset")
        if oldest is None or oldest < since or not offset:
            break
    return out


# ---------------------------------------------------------------- LIHKG
def lihkg(asset: Asset, since: datetime, max_pages: int = 4, bodies: int = 12) -> list[dict]:
    hdr = {"Referer": "https://lihkg.com/", "X-LI-DEVICE-TYPE": "browser"}
    seen, out = set(), []
    for term in asset.lihkg:
        for page in range(1, max_pages + 1):
            try:
                j = get("https://lihkg.com/api_v2/thread/search", headers=hdr, params={
                    "q": term, "page": page, "count": 30, "sort": "desc_create_time",
                    "type": "thread"}).json()
            except Exception:
                break
            items = (j.get("response") or {}).get("items") or []
            if not items:
                break
            stop = False
            for it in items:
                ts = datetime.fromtimestamp(int(it["create_time"]), timezone.utc)
                if ts < since:
                    stop = True
                    continue
                tid = str(it["thread_id"])
                if tid in seen:
                    continue
                seen.add(tid)
                out.append(make_post(
                    source="lihkg", via="direct", exchange="HK", ticker=asset.ticker,
                    post_id=tid, ts_utc=iso_utc(ts), text=it.get("title", ""),
                    likes=it.get("like_count"), dislikes=it.get("dislike_count"),
                    replies=it.get("no_of_reply"), views=None,
                    author=(it.get("user") or {}).get("nickname", it.get("user_nickname", "")),
                    url=f"https://lihkg.com/thread/{tid}/page/1"))
            if stop:
                break
    # add the opening post text for the most-discussed threads
    for p in sorted(out, key=lambda x: -x["replies"])[:bodies]:
        tid = p["post_id"].split(":", 1)[1]
        try:
            j = get(f"https://lihkg.com/api_v2/thread/{tid}/page/1", headers=hdr,
                    params={"order": "reply_time"}).json()
            items = ((j.get("response") or {}).get("item_data")) or []
            if items:
                p["text"] = (p["text"] + "\n" + clean_text(items[0].get("msg")))[:4000]
        except Exception:
            pass
    return out


# ---------------------------------------------------------------- Telegram (public web preview)
_followers: dict[str, int | None] = {}


def _channel_followers(channel: str) -> int | None:
    if channel not in _followers:
        try:
            t = get(f"https://t.me/{channel}").text
            m = re.search(r'tgme_page_extra">([\d\s,.KM]+)\s*(?:subscribers|members)', t)
            _followers[channel] = to_int(m.group(1).replace(" ", "")) if m else None
        except Exception:
            _followers[channel] = None
    return _followers[channel]


def _parse_tg(page: str):
    for block in page.split("tgme_widget_message_wrap")[1:]:
        pid = re.search(r'data-post="([^"]+)"', block)
        dt = re.search(r'datetime="([^"]+)"', block)
        if not pid or not dt:
            continue
        txt = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
        views = re.search(r'tgme_widget_message_views">([^<]+)', block)
        yield (pid.group(1), datetime.fromisoformat(dt.group(1)),
               clean_text(txt.group(1)) if txt else "", views.group(1) if views else 0)


def telegram(asset: Asset, exchange: str, channels, since: datetime, max_pages: int = 3) -> list[dict]:
    out, seen = [], set()
    terms = [k for k in asset.keywords if not k.startswith("$")][:3]
    for ch in channels:
        followers = _channel_followers(ch)
        for term in terms:
            before = None
            for _ in range(max_pages):
                params = {"q": term}
                if before:
                    params["before"] = before
                try:
                    page = get(f"https://t.me/s/{ch}", params=params).text
                except Exception:
                    break
                rows = list(_parse_tg(page))
                if not rows:
                    break
                for pid, ts, text, views in rows:
                    if ts < since or pid in seen or term.lower() not in text.lower():
                        continue
                    seen.add(pid)
                    out.append(make_post(
                        source="telegram", via="direct", exchange=exchange, ticker=asset.ticker,
                        post_id=pid, ts_utc=iso_utc(ts), text=text, views=views,
                        author=ch, author_followers=followers, url=f"https://t.me/{pid}"))
                oldest = min(r[1] for r in rows)
                if oldest < since:
                    break
                before = min(int(r[0].rsplit("/", 1)[1]) for r in rows)
    return out


def window_start(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)
