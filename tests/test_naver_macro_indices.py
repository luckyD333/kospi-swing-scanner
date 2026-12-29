"""test_naver_macro_indices.py — productDetail JSON → usd_krw / wti / kr_treasury_3y.

실제 네이버 호출 금지. 구형 marketindex HTML 페이지가 2026-09-10 폐쇄되어 JSON API 로 교체.
국고채3Y 는 기존 의미를 유지해 change_pct 자리에 절대 변화량(fluctuations)을 담는다.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from core.data_sources.naver import NaverSource


def _detail(close: str, ratio: str, fluct: str) -> MagicMock:
    fake = MagicMock()
    fake.json.return_value = {
        "isSuccess": True,
        "result": {"closePrice": close, "fluctuationsRatio": ratio, "fluctuations": fluct},
    }
    fake.raise_for_status = MagicMock()
    return fake


def test_macro_indices_parses_three_products():
    """환율·WTI 는 등락률, 국고채는 절대 변화량을 change_pct 로 담는다."""
    def fake_get(url, params=None, **kwargs):
        return {
            "FX_USDKRW": _detail("1,367.40", "0.27", "3.70"),
            "CLcv1": _detail("104.92", "-0.86", "-0.91"),
            "KR3YT=RR": _detail("4.0570", "-1.05", "-0.0430"),
        }[params["reutersCode"]]

    with patch("core.data_sources.naver.requests.get", side_effect=fake_get):
        out = NaverSource().get_macro_indices()

    assert out["usd_krw"] == {"value": 1367.40, "change_pct": 0.27}
    assert out["wti"] == {"value": 104.92, "change_pct": -0.86}
    assert out["kr_treasury_3y"] == {"value": 4.057, "change_pct": -0.043}


def test_macro_indices_skips_failed_item():
    """한 항목이 실패해도 나머지는 수집한다."""
    def fake_get(url, params=None, **kwargs):
        if params["reutersCode"] == "CLcv1":
            raise RuntimeError("timeout")
        return _detail("1.0", "0.0", "0.0")

    with patch("core.data_sources.naver.requests.get", side_effect=fake_get):
        out = NaverSource().get_macro_indices()

    assert "wti" not in out
    assert {"usd_krw", "kr_treasury_3y"} <= set(out)


def test_macro_indices_skips_unsuccessful_payload():
    """isSuccess=false 는 값으로 취급하지 않는다."""
    fake = MagicMock()
    fake.json.return_value = {"isSuccess": False, "result": {}}
    fake.raise_for_status = MagicMock()
    with patch("core.data_sources.naver.requests.get", return_value=fake):
        assert NaverSource().get_macro_indices() == {}


def test_macro_indices_computes_change_from_last_close_when_missing():
    """변화량이 "-" 이면 전일 종가로 등락률을 계산한다 (WTI 실제 응답 형태)."""
    fake = _detail("80.12", "-", "-")
    fake.json.return_value["result"]["marketIndexTotalInfos"] = [
        {"code": "lastClosePrice", "value": "80.93"},
    ]
    with patch("core.data_sources.naver.requests.get", return_value=fake):
        out = NaverSource().get_macro_indices()

    assert out["wti"] == {"value": 80.12, "change_pct": -1.0009}
    assert out["kr_treasury_3y"]["change_pct"] == -0.81


def test_macro_indices_skips_item_without_change_and_last_close():
    """변화량도 전일 종가도 없으면 0% 로 꾸미지 않고 제외한다."""
    with patch("core.data_sources.naver.requests.get", return_value=_detail("80.12", "-", "-")):
        assert NaverSource().get_macro_indices() == {}
