"""공개 응답에서 수식으로 계산한 진입·손절·목표 가격과 그 문장을 뺀다.

모두 새 dict 를 돌려준다. 저장 파일, loader 캐시, 주문과 원장이 읽는 원본은 바꾸지 않는다.
화면과의 호환을 위해 필드는 남기고 값만 null 로 바꾼다.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection
from typing import Any

from .public_text import has_second_target_price

_PLAN = frozenset({"entry", "stop", "target"})
# derived 의 손절폭·목표 수익률은 현재가와 함께 쓰면 가격을 되돌릴 수 있다
_TRADE_PLAN = frozenset({"entry", "stop", "target_1", "target_2", "max_chase", "derived"})
# 돌파선은 R3 의 청산 기준이다
_ORDER = _PLAN | {"breakout_line"}
# 투표 수 집계. 저장 원본에만 남긴다
_VOTE_COUNTS = frozenset({"expert1_votes", "expert2_votes", "judges24"})

_UNIT = (
    r"\s*(?:억|조(?!정)|만\s*주|천\s*주|주(?!가|변|위)|%|퍼센트|년|월|일(?!부)|배|점|포인트|건|명|개|봉|계좌|위(?!에|로|쪽))"
)
# 지수에는 쓰지 않는 표기. '6.8만으로'처럼 '원'을 생략한 값도 찾고, '100만 주' 같은 수량은 뺀다
_WON = re.compile(
    r"\d\s*(?:만|천|백|십)?\s*원(?!칙|인|자재|유|화)"
    r"|\d\s*만(?:\s*\d[\d,]*\s*천?)?(?=\s*(?:으로|에|을|이(?:다|며|고)|선|대(?:에|까지|로)|까지|부터|부근|근처|안팎"
    r"|이하|이상|아래|위|이탈|돌파|[.,!?~)/]|$))"
)
_PRICE = re.compile(
    rf"(?<![\d.,])[1-9]\d{{0,2}}(?:,\d{{3}})+(?!\d|,\d|{_UNIT})"
    rf"|(?<![\d.,-])[1-9]\d{{2,6}}(?!\d|,\d|\.\d|-\d\d?-|{_UNIT})"
    rf"|{_WON.pattern}"
)
_STRONG = re.compile(
    r"손절|익절|추격|청산|스톱|스탑|(?:진입|목표|매수|매도|매입|지정)\s*가(?!능|치|세|속)"
    r"|(?<![a-z])(?:entry|stop|target)(?![a-z])"
    r"|원\s*(?:대|선|부근|근처|이하|아래|이내|안팎)?\s*(?:에서|에|까지)?\s*(?:분할\s*)?(?:매수|매도)",
    re.IGNORECASE,
)
_WEAK = re.compile(r"진입|목표|(?<!순)(?<!공개)(?:매수|매도|매입)(?!세|우위|심리|잔량|호가)")
# '외국인 매수로 71,200원까지 올랐다' 의 매수는 우리 계획이 아니다
_FLOW = re.compile(
    r"(?:외국인|외인|기관|개인|연기금|투신|사모펀드|프로그램|자사주)(?:\s*투자자)?들?(?:이|가|은|는|도|의)?\s*"
    r"(?:(?:\d+(?:거래)?일|연속|동반|동시|대량|집중|대거|최근|오늘|전일)(?:에|째|간|으로)?\s*)*(?:매수|매도|매입)"
)
_FX = re.compile(r"환율(?:이|은|도)?\s*(?:(?:장중|한때|다시)\s*)?[\d,.]+\s*원")
_INDEX_LEVEL = re.compile(
    r"(?:코스피|코스닥|KOSPI|KOSDAQ|지수|환율|나스닥|S&P)(?:가|이|는|은|도)?\s*"
    r"(?:(?:장중|한때|다시)\s*)?[\d,.]+(?:선|대|포인트)?", re.IGNORECASE,
)
_BREAK = re.compile(r"((?<=[.!?])\s+|\n+)")


def _is_price_sentence(sentence: str) -> bool:
    text = _FX.sub(" ", unicodedata.normalize("NFKC", sentence))
    if not _PRICE.search(text):
        return False
    if _STRONG.search(text):
        return True
    # '코스피 2,600선 진입' 은 시장 설명이다
    if not _WEAK.search(_FLOW.sub(" ", text)):
        return False
    return bool(_WON.search(text) or _PRICE.search(_INDEX_LEVEL.sub(" ", text)))


def strip_price_text(text: str) -> str:
    """진입·매수·매도·손절·목표 가격이 든 문장만 뺀다. 없으면 받은 문자열 그대로다."""
    parts = _BREAK.split(text)  # 문장, 구분자, 문장, ...
    kept = [
        parts[i] + (parts[i + 1] if i + 1 < len(parts) else "")
        for i in range(0, len(parts), 2) if not _is_price_sentence(parts[i])
    ]
    return text if len(kept) == len(parts[::2]) else "".join(kept).strip()


def _blank(row: dict[str, Any], keys: Collection[str]) -> dict[str, Any]:
    return {key: None if key in keys else value for key, value in row.items()}


def _component(component: dict[str, Any]) -> dict[str, Any]:
    """전략 7의 추세 전환 값에는 손절가 하한인 추적 손절선이 들어 있다."""
    if component.get("key") == "dir_flip" and "tsl" in (component.get("value") or ""):
        return {**component, "value": "하락 → 상승"}
    return component


def public_signal(row: dict[str, Any]) -> dict[str, Any]:
    """/api/signals 의 신호, 종목 상세의 최상위와 matches 항목."""
    out = _blank(row, {"breakout_line"})
    if out.get("trade_plan"):
        out["trade_plan"] = _blank(out["trade_plan"], _TRADE_PLAN)
    if out.get("signal_freshness"):  # 괴리율과 현재가로 진입가를 되돌릴 수 있다
        out["signal_freshness"] = _blank(out["signal_freshness"], {"price_drift_pct"})
    if out.get("signal_components"):
        out["signal_components"] = [_component(component) for component in out["signal_components"]]
    if out.get("matches"):
        out["matches"] = [public_signal(match) for match in out["matches"]]
    return out


def _screen_stock(stock: dict[str, Any]) -> dict[str, Any]:
    out = stock.copy()
    if isinstance(stock.get("plan"), dict):
        out["plan"] = _blank(stock["plan"], _PLAN)
    # 매수 우세 필터와 거장 대표 의견만 공개한다.
    for key in ("votes24", "masters"):
        votes = stock.get(key)
        if isinstance(votes, dict):
            public = {}
            if key == "masters" and isinstance(votes.get("representative"), str):
                public["representative"] = votes["representative"]
            if isinstance(votes.get("buy"), int) and isinstance(votes.get("sell"), int):
                public["buy_dominant"] = votes["buy"] > votes["sell"]
            out[key] = public
    return out


def public_screen(body: dict[str, Any]) -> dict[str, Any]:
    """/api/judge-screen. 지지·저항과 돌파선은 계획 가격이 아니라 차트 값이라 남긴다."""
    return {
        **body,
        "algorithms": [_blank(row, {"exit"}) for row in body["algorithms"]],
        "stocks": [_screen_stock(stock) for stock in body["stocks"]],
    }


def optional_text(value: str | None) -> str | None:
    return (strip_price_text(value) or None) if value else value


def _clean_strings(value: Any) -> Any:
    """stage, core_matches, 화자명 등에도 자유 형식의 문장이 올 수 있다."""
    if isinstance(value, str):
        text = strip_price_text(value)
        # 비율이나 줄을 나눠 적은 2차 목표 가격은 문장 단위로 빼지 못하므로 전체를 비운다.
        return "" if has_second_target_price(text) else text
    if isinstance(value, list):
        return [_clean_strings(item) for item in value]
    if isinstance(value, dict):
        return {key: _clean_strings(item) for key, item in value.items()}
    return value


def public_muse(result: dict[str, Any]) -> dict[str, Any]:
    """/api/muse-results 의 추천 1건. 투표 수 집계와 가격 문장뿐인 발언도 뺀다."""
    out = _clean_strings(result)
    for pick in out["picks"]:
        for key in _VOTE_COUNTS:
            pick.pop(key, None)
        for key in _PLAN.intersection(pick):
            pick[key] = None
        if "stage" in pick and not pick["stage"]:
            pick["stage"] = None
        if "core_matches" in pick:
            pick["core_matches"] = [text for text in pick["core_matches"] if text]
        if pick.get("group_conclusions"):
            pick["group_conclusions"] = {key: text or None for key, text in pick["group_conclusions"].items()}
        for members in (pick.get("votes_detail") or {}).values():
            for member in members or []:
                member["reason"] = member.get("reason") or None
    if "discussion" in out:
        out["discussion"] = [turn for turn in out["discussion"] if turn["text"]]
    return out


def public_plan_trade(trade: dict[str, Any]) -> dict[str, Any]:
    """/api/plan-performance 의 거래. 체결가와 청산가는 계획의 진입·손절·목표 가격과 같은 값이다."""
    return _blank(trade, _PLAN | {"fill_price", "exit_price"})


def public_account(account: dict[str, Any]) -> dict[str, Any]:
    """/api/performance 의 계좌. 평균 단가는 시가 체결 결과라 남긴다."""
    return {
        **account,
        "pending_orders": [_blank(row, _ORDER) for row in account["pending_orders"]],
        "positions": [_blank(row, _ORDER) for row in account["positions"]],
        "trades": [_blank(row, _ORDER | {"exit_price"}) for row in account["trades"]],
    }
