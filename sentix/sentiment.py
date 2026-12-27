"""Multilingual finance sentiment (Cantonese / Chinese, Korean, English).

A transparent lexicon scorer: every score can be traced to the words that caused it.
Scores are in [-1, 1]; 0 means no signal words were found.
"""
from __future__ import annotations

import math
import re

POS = {
    # Chinese / Cantonese
    "升", "漲", "涨", "買入", "買", "加倉", "加仓", "利好", "突破", "反彈", "反弹", "新高", "看好",
    "唱好", "抄底", "跑贏", "增長", "增长", "回購", "回购", "派息", "超預期", "超预期", "強勁", "强劲",
    "上調", "上调", "炒上", "爆升", "起飛", "發達", "牛市", "大漲", "大涨", "看漲", "看涨", "增持",
    "盈利", "創新高", "收復", "企穩", "利潤增", "急升", "飆升", "飙升",
    # Korean
    "상승", "급등", "매수", "호재", "반등", "신고가", "돌파", "떡상", "가즈아", "수익", "상한가",
    "강세", "저평가", "실적개선", "흑자", "오른다", "올라", "오름", "불기둥", "줍줍", "사자",
    "목표가 상향", "상향", "최고", "기대",
    # English
    "beat", "beats", "surge", "surges", "rally", "rallies", "gain", "gains", "bullish", "upgrade",
    "upgraded", "record high", "outperform", "buy", "strong", "growth", "buyback", "rebound",
    "soar", "soars", "jump", "jumps", "raise", "raised", "tops", "profit",
}

NEG = {
    # Chinese / Cantonese
    "跌", "沽", "賣出", "利淡", "暴跌", "插水", "新低", "看淡", "唱淡", "蝕", "下調", "下调", "衰",
    "爆煲", "減持", "减持", "虧損", "亏损", "裁員", "裁员", "罰款", "罚款", "調查", "调查", "跌穿",
    "套牢", "坐艇", "接火棒", "韭菜", "熊市", "看跌", "急跌", "大跌", "沽壓", "拋售", "抛售", "見頂",
    # Korean
    "하락", "급락", "매도", "악재", "폭락", "손절", "떡락", "물렸", "하한가", "약세", "고평가",
    "적자", "팔자", "망했", "개미털기", "손실", "공매도", "내린다", "떨어", "파란불", "하향",
    "탈출", "쓰레기", "최저",
    # English
    "miss", "misses", "plunge", "plunges", "fall", "falls", "drop", "drops", "bearish", "downgrade",
    "downgraded", "sell", "weak", "loss", "losses", "probe", "fine", "fined", "slump", "slumps",
    "cut", "cuts", "lawsuit", "decline", "declines", "tumble", "tumbles", "warning", "selloff",
}

_NEGATORS = ("不", "唔", "冇", "未", "안 ", "못 ", "not ", "no ", "never ")
_EMOJI_POS = ("🚀", "📈", "🔥", "💰", "🐂")
_EMOJI_NEG = ("📉", "💀", "😭", "🐻", "🩸")
_ASCII = re.compile(r"^[a-z ]+$")


def _hits(text: str, words) -> list[str]:
    found = []
    for w in words:
        if _ASCII.match(w):
            if re.search(rf"\b{re.escape(w)}\b", text):
                found.append(w)
        elif w in text:
            found.append(w)
    return found


def _negated(text: str, word: str) -> bool:
    i = text.find(word)
    window = text[max(0, i - 4):i]
    return any(n in window for n in _NEGATORS)


def score(text: str) -> tuple[float, list[str]]:
    """Return (score in [-1, 1], matched words)."""
    t = (text or "").lower()
    pos, neg, why = 0.0, 0.0, []
    for w in _hits(t, POS):
        if _negated(t, w):
            neg += 1; why.append(f"¬{w}")
        else:
            pos += 1; why.append(f"+{w}")
    for w in _hits(t, NEG):
        if _negated(t, w):
            pos += 0.5; why.append(f"¬{w}")
        else:
            neg += 1; why.append(f"-{w}")
    pos += sum(t.count(e) for e in _EMOJI_POS) * 0.5
    neg += sum(t.count(e) for e in _EMOJI_NEG) * 0.5
    if pos + neg == 0:
        return 0.0, []
    # (pos-neg)/(pos+neg+1) keeps one-word posts from being fully +1/-1
    return max(-1.0, min(1.0, (pos - neg) / (pos + neg + 1))), why


def engagement_weight(post: dict) -> float:
    """How much one post counts: more readers and reactions -> more weight, with diminishing returns."""
    def num(k):
        v = post.get(k)
        try:
            v = float(v)
        except (TypeError, ValueError):
            return 0.0
        return 0.0 if math.isnan(v) else v
    reach = num("views") / 100 + num("likes") + num("dislikes") + num("reposts") * 2 + num("replies")
    w = 1.0 + math.log1p(max(reach, 0))
    f = num("author_followers")
    if f > 0:
        w *= 1.0 + 0.25 * math.log10(1 + f)
    return w


def label(s: float, band: float = 0.05) -> str:
    return "Bullish" if s > band else "Bearish" if s < -band else "Neutral"
