"""Static settings: which assets, which sources, which Apify actors."""
from __future__ import annotations

from dataclasses import dataclass, field

LOOKBACK_DAYS = 10          # social + news window the brief asks for
PRICE_HISTORY = "6mo"       # longer price history for levels and technical context


@dataclass(frozen=True)
class Asset:
    ticker: str             # Yahoo Finance symbol
    code: str               # local exchange code
    name: str
    keywords: tuple[str, ...]  # ticker / cashtag / local-name searches
    lihkg: tuple[str, ...] = ()  # forum search terms (titles are short, so local names work best)


@dataclass(frozen=True)
class Exchange:
    key: str
    name: str
    tz: str
    close_utc: str          # regular session close in UTC, "HH:MM"
    currency: str
    sources: tuple[str, str]
    assets: tuple[Asset, ...] = field(default_factory=tuple)


HKEX = Exchange(
    key="HK",
    name="Hong Kong (HKEX)",
    tz="Asia/Hong_Kong",
    close_utc="08:00",       # 16:00 HKT
    currency="HKD",
    sources=("lihkg", "telegram"),
    assets=(
        Asset("0700.HK", "00700", "Tencent", ("騰訊", "腾讯", "$0700", "Tencent"), ("騰訊", "0700")),
        Asset("9988.HK", "09988", "Alibaba", ("阿里巴巴", "阿里", "$9988", "Alibaba"), ("阿里", "9988")),
        Asset("3690.HK", "03690", "Meituan", ("美團", "美团", "$3690", "Meituan"), ("美團", "3690")),
        Asset("1810.HK", "01810", "Xiaomi", ("小米", "$1810", "Xiaomi"), ("小米", "1810")),
        Asset("0005.HK", "00005", "HSBC", ("匯豐", "滙豐", "汇丰", "$0005", "HSBC"), ("匯豐", "滙豐")),
    ),
)

KRX = Exchange(
    key="KR",
    name="Korea (KRX)",
    tz="Asia/Seoul",
    close_utc="06:30",       # 15:30 KST
    currency="KRW",
    sources=("naver", "telegram"),
    assets=(
        Asset("005930.KS", "005930", "Samsung Electronics", ("삼성전자", "$005930", "Samsung Electronics")),
        Asset("000660.KS", "000660", "SK hynix", ("하이닉스", "$000660", "SK hynix")),
        Asset("035420.KS", "035420", "NAVER", ("네이버", "$035420", "NAVER")),
        Asset("035720.KS", "035720", "Kakao", ("카카오", "$035720", "Kakao")),
        Asset("005380.KS", "005380", "Hyundai Motor", ("현대차", "$005380", "Hyundai Motor")),
    ),
)

EXCHANGES = (HKEX, KRX)

# Exchange holidays near the run window, so "n+1" is the real next session.
HOLIDAYS = {
    "HK": {"2026-12-25", "2026-12-26", "2027-01-01", "2027-02-08", "2027-02-09", "2027-02-10"},
    "KR": {"2026-12-25", "2026-12-31", "2027-01-01", "2027-02-08", "2027-02-09", "2027-02-10"},
}

# Public Telegram channels that discuss each market (checked to have a public web preview).
TELEGRAM_CHANNELS = {
    "HK": ("etnet_news", "singtaonews", "rthk_new_c", "jin10", "jin10news", "ftchinese", "zaobaosg", "yicai"),
    "KR": ("FastStockNews", "corevalue", "hedgehara", "survival_DoPB", "YeouidoStory2",
           "sejongdata2013", "hanaresearch", "insidertracking"),
}

# Apify Store actors used when APIFY_TOKEN is set (see README for inputs).
APIFY_ACTORS = {
    "naver": "hgservices/naver-stock-discussion-scraper",
    "lihkg": "claude_code_reviewer/lihkg-scraper-en",
    "telegram": "lofomachines/telegram-keyword-search-scraper",
}
