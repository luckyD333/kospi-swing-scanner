"""
test_naver_etf.py — NaverSource.get_tickers("ETF") 검증.

실제 네이버 호출 금지. ETF 목록 JSON API 응답을 mock으로 주입.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from core.data_sources.naver import NaverSource

_FAKE_ETF_RESPONSE = {
    "resultCode": "success",
    "result": {
        "etfItemList": [
            # amonut: 네이버 응답 표기 그대로인 거래대금(백만원) 필드
            {"itemcode": "069500", "itemname": "KODEX 200", "etfTabCode": 1, "marketSum": 10000, "quant": 500, "amonut": 20},
            {"itemcode": "360750", "itemname": "TIGER 미국S&P500", "etfTabCode": 1, "marketSum": 5000, "quant": 3000, "amonut": 60},
            {"itemcode": "396500", "itemname": "TIGER 반도체TOP10", "etfTabCode": 2, "marketSum": 3000, "quant": 1000, "amonut": 30},
        ]
    },
}

_FAKE_ETF_WITH_ETN_RESPONSE = {
    "resultCode": "success",
    "result": {
        "etfItemList": [
            {"itemcode": "069500", "itemname": "KODEX 200", "marketSum": 10000, "quant": 500},
            {"itemcode": "700020", "itemname": "삼성 레버리지 ETN", "marketSum": 2000, "quant": 800},
            {"itemcode": "360750", "itemname": "TIGER 미국S&P500", "marketSum": 5000, "quant": 3000},
            {"itemcode": "590010", "itemname": "신한 ETN 원유", "marketSum": 1000, "quant": 200},
        ]
    },
}


def _make_json_response(data: dict) -> MagicMock:
    fake = MagicMock()
    fake.json.return_value = data
    fake.raise_for_status = MagicMock()
    return fake


def test_get_tickers_etf_returns_itemcodes():
    """get_tickers('ETF') → 거래대금 내림차순 itemcode 목록 반환."""
    src = NaverSource()
    with patch(
        "core.data_sources.naver.requests.get",
        return_value=_make_json_response(_FAKE_ETF_RESPONSE),
    ):
        tickers = src.get_tickers("ETF", "20260503")

    # 거래대금 내림차순: 360750(60) > 396500(30) > 069500(20)
    assert tickers == ["360750", "396500", "069500"]


def test_get_tickers_etf_calls_correct_url():
    """ETF_LIST_URL에 etfType=0 파라미터로 호출한다."""
    src = NaverSource()
    with patch(
        "core.data_sources.naver.requests.get",
        return_value=_make_json_response(_FAKE_ETF_RESPONSE),
    ) as mock_get:
        src.get_tickers("ETF", "20260503")

    call_kwargs = mock_get.call_args
    assert call_kwargs[0][0] == NaverSource.ETF_LIST_URL
    assert call_kwargs[1]["params"] == {"etfType": 0}


def test_get_tickers_etf_empty_list():
    """빈 ETF 목록 응답 → 빈 리스트 반환."""
    src = NaverSource()
    empty_response = {"resultCode": "success", "result": {"etfItemList": []}}
    with patch(
        "core.data_sources.naver.requests.get",
        return_value=_make_json_response(empty_response),
    ):
        tickers = src.get_tickers("ETF", "20260503")

    assert tickers == []


def test_get_tickers_etf_sorted_by_trading_value():
    """거래량 순서와 무관하게 거래대금 내림차순으로 정렬한다."""
    src = NaverSource()
    unsorted_response = {
        "resultCode": "success",
        "result": {
            "etfItemList": [
                {"itemcode": "C", "quant": 9000, "amonut": 100},
                {"itemcode": "A", "quant": 100, "amonut": 9000},
                {"itemcode": "B", "quant": 500, "amonut": 500},
            ]
        },
    }
    with patch(
        "core.data_sources.naver.requests.get",
        return_value=_make_json_response(unsorted_response),
    ):
        tickers = src.get_tickers("ETF", "20260503")

    assert tickers == ["A", "B", "C"]


def test_get_tickers_etf_top200_limit():
    """get_tickers('ETF')는 거래대금 상위 200개만 반환한다."""
    src = NaverSource()
    items = [
        {"itemcode": str(i).zfill(6), "quant": 1000 - i, "amonut": 1000 - i}
        for i in range(400)
    ]
    response = {"resultCode": "success", "result": {"etfItemList": items}}
    with patch(
        "core.data_sources.naver.requests.get",
        return_value=_make_json_response(response),
    ):
        tickers = src.get_tickers("ETF", "20260503")

    assert len(tickers) == 200
    assert tickers[0] == "000000"  # 거래대금 최대값


def test_get_tickers_etf_excludes_etn():
    """get_tickers('ETF')는 코드 7xxxxx 또는 종목명 'ETN' 포함 항목을 제외한다."""
    src = NaverSource()
    with patch(
        "core.data_sources.naver.requests.get",
        return_value=_make_json_response(_FAKE_ETF_WITH_ETN_RESPONSE),
    ):
        tickers = src.get_tickers("ETF", "20260503")

    assert "700020" not in tickers  # 코드 7xxxxx → 제외
    assert "590010" not in tickers  # 종목명 'ETN' 포함 (55xxxx 코드) → 제외
    assert "360750" in tickers
    assert "069500" in tickers


def test_get_etf_list_includes_etn():
    """get_etf_list()는 PR-B 분류기용으로 ETN을 포함한 전체 명단을 반환한다."""
    src = NaverSource()
    with patch(
        "core.data_sources.naver.requests.get",
        return_value=_make_json_response(_FAKE_ETF_WITH_ETN_RESPONSE),
    ):
        etf_set = src.get_etf_list("20260503")

    assert "700020" in etf_set  # ETN 포함 — classify()가 정확히 분류하려면 필요
    assert "360750" in etf_set
