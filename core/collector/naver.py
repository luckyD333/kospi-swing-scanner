"""네이버 수집 구현: 전략 경로(NaverSource)와 판정 입력 경로(NaverJudgeClient).

collector registry 의 기본 공급처 naver 가 이 모듈을 쓴다. 네이버 URL 조립과
HTTP 호출은 이 모듈 안에만 둔다. 운영 호출처는 core.collector 진입점으로
종류별 공급처를 받아 쓴다.

2026-09-10 구형 HTML 페이지 폐쇄로 종목 리스트 경로를 JSON API 로 교체했다.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

import pandas as pd
import requests

from core.decision.product_type import is_swing_ineligible_product_name

from .types import RAW_ITEM_KINDS, DailyDataSource, EtfListUnavailable

logger = logging.getLogger(__name__)


def _etf_trading_value(item: dict) -> float:
    """ETF 거래대금 정렬 키 (백만원). 응답 필드명은 네이버 표기 그대로 'amonut' 이다.

    필드가 없으면 현재가 × 거래량으로 추정한다. 둘 다 없으면 0.
    """
    for key in ("amonut", "amount"):
        value = _to_optional_float(item.get(key))
        if value is not None:
            return value
    price = _to_optional_float(item.get("nowVal")) or 0.0
    return price * (_to_optional_float(item.get("quant")) or 0.0) / 1_000_000


def naver_detail_url(ticker: str) -> str:
    """ticker → 네이버 종목 상세 페이지 URL (UI 클릭 이동용)."""
    return f"https://finance.naver.com/item/main.naver?code={ticker}"


def _to_optional_float(value) -> float | None:
    """네이버 응답의 결측(None/NaN/빈 문자열)을 JSON 호환 None 또는 float로 정규화."""
    if value is None or pd.isna(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _classify_per_raw(raw) -> tuple[float | None, bool]:
    """네이버 PER raw 값 → (value, negative_flag).

    분기 규칙:
      - raw 가 '—' / '-' / 음수 string → (None, True)  적자
      - NaN / 빈 문자열 → (None, False)               단순 누락
      - 정상 양수 string/float → (float, False)        값 있음
    """
    if raw is None or pd.isna(raw):
        return (None, False)
    if isinstance(raw, str):
        s = raw.strip()
        if s == "":
            return (None, False)
        if s in ("—", "-"):
            return (None, True)
        try:
            v = float(s)
            return (None, True) if v < 0 else (v, False)
        except ValueError:
            return (None, False)
    try:
        v = float(raw)
        return (None, True) if v < 0 else (v, False)
    except (TypeError, ValueError):
        return (None, False)


def _classify_per(per_raw, eps_raw) -> tuple[float | None, bool]:
    """주식 목록 JSON API 의 PER/EPS → (value, negative_flag).

    API 는 적자 종목의 per 를 null 로 주고 eps 만 음수로 준다. per 값이 있으면
    _classify_per_raw 규칙을 그대로 쓰고, per 가 없을 때만 eps 부호로 적자를 판정한다.
    """
    value, negative = _classify_per_raw(per_raw)
    if value is None and not negative:
        eps = _to_optional_float(eps_raw)
        if eps is not None and eps < 0:
            return (None, True)
    return (value, negative)


class NaverSource(DailyDataSource):
    """
    네이버 금융 전용 소스. 일봉 OHLCV + 전종목 리스트 모두 지원.

    데이터 경로:
      - 일봉: api.finance.naver.com/siseJson.naver (수정주가)
      - 종목리스트/시총/펀더멘털: stock.naver.com 주식 목록 JSON API
      - 시장 지수: finance.naver.com/sise/sise_index.naver (지수 크롤링)

    2026-09-10 네이버가 구형 HTML 페이지(sise_market_sum)를 폐쇄하고 stock.naver.com
    SPA 로 302 리다이렉트를 걸어, 표 파싱 경로를 JSON API 로 교체했다.
    """
    name = "naver"
    OHLCV_URL = "https://api.finance.naver.com/siseJson.naver"
    STOCK_LIST_URL = "https://stock.naver.com/api/domestic/market/stock/default"
    INDEX_URL = "https://m.stock.naver.com/api/index/{code}/basic"
    ETF_LIST_URL = "https://finance.naver.com/api/sise/etfItemList.nhn"
    MOBILE_BASIC_URL = "https://m.stock.naver.com/api/stock/{ticker}/basic"
    MARKET_INDEX_URL = "https://m.stock.naver.com/front-api/marketIndex/productDetail"
    HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    # 시장 코드: KOSPI=0, KOSDAQ=1
    MARKET_CODE = {"KOSPI": 0, "KOSDAQ": 1}

    # 시장 지수 코드
    _INDEX_CODE = {"KOSPI": "KOSPI", "KOSDAQ": "KOSDAQ"}

    # 매크로 상품 (key, category, reutersCode, 변화량 필드).
    # 국고채3Y 는 기존 의미를 유지해 절대 변화량(fluctuations)을 change_pct 자리에 담는다.
    _MACRO_PRODUCTS = (
        ("usd_krw", "exchange", "FX_USDKRW", "fluctuationsRatio"),
        ("wti", "energy", "CLcv1", "fluctuationsRatio"),
        ("kr_treasury_3y", "bond", "KR3YT=RR", "fluctuations"),
    )

    # 타임프레임 → siseJson API 의 timeframe 파라미터 값
    # probe 결과 (Task 2): "minute" 만 인트라데이 지원. "1m"/"1h" 토큰은 빈 응답.
    _TF_MAP = {"1D": "day", "1m": "minute"}

    def __init__(self):
        self._ticker_cache: dict[str, dict] = {}   # ticker → {name, market_cap}
        self._market_cached: dict[str, bool] = {}  # market → cached?
        self._etf_items: list[dict] | None = None  # ETF 목록 원본 (실행당 1회 조회)
        self._etf_error: EtfListUnavailable | None = None  # 실패도 기억해 경고를 1건만 남긴다

    def get_tickers(self, market: str, target_date: str) -> list[str]:
        """
        네이버 시가총액 페이지에서 전종목 크롤링.

        market="ETF"이면 ETF 목록 JSON API를 사용.
        그 외(KOSPI/KOSDAQ)는 주식 목록 JSON API 조회.
        결과는 _ticker_cache에 저장하여 시총/이름 조회에 재사용.
        """
        if market == "ETF":
            # 거래대금 내림차순 상위 200개. ETN·커버드콜을 먼저 빼야 순위 자리를 차지하지 않는다.
            items = sorted(self._get_etf_items(), key=_etf_trading_value, reverse=True)
            return [
                item["itemcode"] for item in items
                if not item["itemcode"].startswith("7")
                and "ETN" not in (item.get("itemname") or "")
                and not is_swing_ineligible_product_name(item.get("itemname") or "")
            ][:200]
        self._crawl_market_sum(market)
        return [t for t, info in self._ticker_cache.items() if info["market"] == market]

    def get_etf_list(self, target_date: str) -> set[str]:
        """네이버 etfItemList API → ETF/ETN itemcode 통합 set (PR-B 분류기용).

        target_date 는 시그니처 호환용 (네이버 API 는 현재 시점만 반환).
        실패 시 빈 set (경고는 _get_etf_items 가 남김) — 분류기는 이름 키워드/코드 prefix 만으로 동작 가능.
        """
        try:
            return {item["itemcode"] for item in self._get_etf_items()}
        except EtfListUnavailable:
            return set()

    def skip_etf_list(self, reason: str) -> None:
        self._etf_error = EtfListUnavailable(f"ETF 목록 조회 생략: {reason}")

    def _get_etf_items(self) -> list[dict]:
        """네이버 ETF 목록 API 원본 item 목록 (ETN 포함, 응답 순서).

        유니버스 구성·상품 분류·ETF 선정이 같은 목록을 쓰도록 인스턴스당 한 번만 조회한다.
        실패하면 경고 1건을 남기고, 이후 호출에는 조회 없이 같은 예외를 다시 던진다.
        """
        if self._etf_error is not None:
            raise self._etf_error
        if self._etf_items is None:
            try:
                r = requests.get(
                    self.ETF_LIST_URL,
                    params={"etfType": 0},
                    headers=self.HEADERS,
                    timeout=10,
                )
                r.raise_for_status()
                self._etf_items = [
                    item for item in r.json()["result"]["etfItemList"] if item.get("itemcode")
                ]
            except Exception as e:
                logger.warning(f"ETF 목록 조회 실패, 주식만 사용: {e}")
                self._etf_error = EtfListUnavailable(f"ETF 목록 조회 실패: {e}")
                raise self._etf_error from e
        return self._etf_items

    def get_ticker_name(self, ticker: str) -> str:
        info = self._ticker_cache.get(ticker)
        if info:
            return info["name"]
        # 유니버스 캐시 히트로 종목 목록을 조회하지 않은 실행에서도 ETF 이름은 찾아준다
        for item in self._etf_items or []:
            if item["itemcode"] == ticker:
                return (item.get("itemname") or "").strip() or ticker
        return ticker

    def get_market_index(self, market: str, target_date: str) -> dict | None:
        """m.stock index/basic JSON 에서 지수 종가 + 등락률 수집. 실패 시 None.

        fluctuationsRatio 는 부호를 포함하므로 (하락 시 음수) 별도 부호 계산을 하지 않는다.
        """
        code = self._INDEX_CODE.get(market)
        if not code:
            return None
        try:
            resp = requests.get(
                self.INDEX_URL.format(code=code), headers=self.HEADERS, timeout=5
            )
            resp.raise_for_status()
            data = resp.json()
            close = float(str(data["closePrice"]).replace(",", ""))
            change_pct = float(str(data.get("fluctuationsRatio") or 0).replace(",", ""))
            return {"value": close, "change_pct": round(change_pct, 2)}
        except Exception as e:
            logger.warning(f"시장 지수 조회 실패 ({market}): {e}")
            return None

    def get_market_cap(self, market: str, target_date: str) -> pd.DataFrame:
        """시가총액 DataFrame 반환 (컬럼: 시가총액, 종목명, 거래량, 거래대금). 거래대금은 ETF 만 채운다."""
        self._crawl_market_sum(market)
        rows = {}
        for ticker, info in self._ticker_cache.items():
            if info["market"] != market:
                continue
            rows[ticker] = {
                "시가총액": info["market_cap"],  # 원 단위
                "종목명": info["name"],
                "거래량": info["volume"],
                "거래대금": info.get("trading_value"),
            }
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows).T
        df.index.name = "티커"
        return df

    def get_fundamentals(self, market: str, target_date: str) -> pd.DataFrame:
        """
        펀더멘털 DataFrame 반환 (인덱스=ticker,
        컬럼=per/per_negative/roe/foreign_pct/market_cap_bil/naver_url).

        결측치는 None (JSON 호환). naver_url은 항상 채워짐 (단순 패턴).
        per_negative 는 PR-A 의 적자 sentinel 플래그 (default False).
        주식 목록 JSON API 1회 조회와 함께 추출되므로 추가 HTTP 비용 0.
        """
        self._crawl_market_sum(market)
        rows = {}
        for ticker, info in self._ticker_cache.items():
            if info["market"] != market:
                continue
            raw_cap = info.get("market_cap") or 0.0
            rows[ticker] = {
                "per": info.get("per"),
                "per_negative": info.get("per_negative", False),
                "roe": info.get("roe"),
                "foreign_pct": info.get("foreign_pct"),
                "market_cap_bil": raw_cap / 1e8 if raw_cap else None,
                "naver_url": naver_detail_url(ticker),
            }
        if not rows:
            return pd.DataFrame(
                columns=["per", "per_negative", "roe", "foreign_pct", "market_cap_bil", "naver_url"]
            )
        df = pd.DataFrame(rows).T
        df.index.name = "티커"
        return df

    def get_macro_indices(self) -> dict[str, dict]:
        """USD/KRW, WTI, 국고채3Y 를 m.stock productDetail JSON 에서 수집. 실패 항목은 skip.

        closePrice 와 변화량 모두 부호를 포함한 문자열이라 별도 부호 계산을 하지 않는다.
        """
        result: dict[str, dict] = {}
        for key, category, code, change_field in self._MACRO_PRODUCTS:
            try:
                resp = requests.get(
                    self.MARKET_INDEX_URL,
                    params={"category": category, "reutersCode": code},
                    headers=self.HEADERS,
                    timeout=5,
                )
                resp.raise_for_status()
                payload = resp.json()
                if not payload.get("isSuccess"):
                    raise ValueError(payload.get("message") or "isSuccess=false")
                detail = payload["result"]
                value = float(str(detail["closePrice"]).replace(",", ""))
                raw_change = str(detail.get(change_field) or 0)
                if raw_change == "-":
                    # 변화량이 "-" 로 비어 오면 전일 종가로 직접 계산한다 (WTI, 2026-12-17 부터).
                    infos = {i["code"]: i["value"] for i in detail.get("marketIndexTotalInfos") or []}
                    prev = float(infos["lastClosePrice"].replace(",", ""))
                    diff = value - prev
                    change = round(diff / prev * 100 if change_field == "fluctuationsRatio" else diff, 4)
                else:
                    change = float(raw_change.replace(",", ""))
                result[key] = {"value": value, "change_pct": change}
            except Exception as e:
                logger.warning(f"{key} 수집 실패: {e}")
        return result

    def get_current_quote(self, ticker: str) -> dict | None:
        """네이버 모바일 API로 실시간 현재가·등락률 조회 (delayTime=0).

        Returns:
            {"current_price": int, "change_pct": float} or None on failure
        """
        url = self.MOBILE_BASIC_URL.format(ticker=ticker)
        try:
            r = requests.get(url, headers=self.HEADERS, timeout=5)
            r.raise_for_status()
            d = r.json()
            close_str = d.get("closePrice", "")
            ratio = d.get("fluctuationsRatio")
            if not close_str or ratio is None:
                return None
            price = int(close_str.replace(",", ""))
            # fluctuationsRatio 는 부호 포함 (하락 시 음수). 별도 sign 곱셈 금지 —
            # compareToPreviousPrice.code 로 부호 재계산하면 하락 종목이 양수로 반전됨.
            return {
                "current_price": price,
                "change_pct": round(float(ratio), 2),
            }
        except Exception:
            return None

    def get_ohlcv(
        self, ticker: str, start: str, end: str, timeframe: str = "1D"
    ) -> pd.DataFrame:
        """
        네이버 siseJson API로 OHLCV 조회 (수정주가).

        timeframe:
          - "1D": 일봉 (날짜 포맷 YYYYMMDD)
          - "1m": 1분봉 (날짜 포맷 YYYYMMDDHHMM, 거래없는 분봉은 OHLC=None → dropna)
        """
        if timeframe not in self._TF_MAP:
            raise NotImplementedError(
                f"NaverSource: timeframe={timeframe!r} 미지원. "
                f"지원: {list(self._TF_MAP.keys())}"
            )
        tf_param = self._TF_MAP[timeframe]
        params = {
            "symbol": ticker,
            "requestType": 1,
            "startTime": start,
            "endTime": end,
            "timeframe": tf_param,
        }
        r = requests.get(self.OHLCV_URL, params=params,
                         headers=self.HEADERS, timeout=10)
        r.raise_for_status()
        text = r.text.strip().replace("'", '"')
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as e:
            logger.warning(f"  [네이버] OHLCV JSON 파싱 실패 ({e})")
            return pd.DataFrame()
        if len(raw) < 2:
            return pd.DataFrame()

        cols = raw[0]
        rows = raw[1:]
        df = pd.DataFrame(rows, columns=cols)
        df = df.rename(columns={
            "날짜": "date", "시가": "open", "고가": "high",
            "저가": "low", "종가": "close", "거래량": "volume",
            "외국인소진율": "foreign_rate",
        })
        date_format = "%Y%m%d%H%M" if timeframe == "1m" else "%Y%m%d"
        df["date"] = pd.to_datetime(df["date"], format=date_format)
        df = df.set_index("date")
        # foreign_rate는 응답에 있을 때만 보존 (1m 응답 보장, 1D는 변동 가능)
        cols = ["open", "high", "low", "close", "volume"]
        if "foreign_rate" in df.columns:
            cols.append("foreign_rate")
        df = df[cols]
        # minute 응답: close 만 있고 OHL 가 null 인 분봉 → 체결가만 채워진 분봉.
        # close 만 dropna 기준으로 두고, OHL null 은 close 로 채움 (네이버 응답 특성).
        df = df.dropna(subset=["close"])
        # fillna 전에 numeric cast — object dtype silent downcast 경고 회피
        for col in cols:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        for col in ("open", "high", "low"):
            df[col] = df[col].fillna(df["close"])
        # 네이버 분봉 응답은 최신 → 과거 역순. cache.loc[start:end] 슬라이스 안전 보장.
        return df.sort_index().astype(float)

    # ------------------------------------------------------------------
    # 전종목 리스트 크롤링 (내부 helper)
    # ------------------------------------------------------------------

    def _crawl_market_sum(self, market: str):
        """
        stock.naver.com 주식 목록 JSON API 로 시장 전종목을 _ticker_cache 에 채운다.

        응답은 배열이고 한 항목이 itemcode / itemname / marketSum(원) / tradeVolume /
        per(null 가능) / eps / roe / frgnHoldRate 를 담는다. KOSPI 945, KOSDAQ 1820 건이
        pageSize=3000 한 페이지에 들어온다 (startIdx 는 offset 이 아니라 0 기반 페이지 번호).

        KOSPI 는 구형 페이지처럼 ETF 가 섞여 있어야 runner 경로(ETF 이름·시총 조회)가 그대로
        동작하므로 etfItemList 항목을 함께 합친다 (per/roe 없음, 시총 억→원 변환).

        0건이면 RuntimeError 를 던진다. 2026-09-10 구형 페이지 폐쇄 당시 "0종목" 이
        INFO 로만 남아 닷새 동안 발견이 늦었던 일을 막기 위한 장치다.
        """
        if self._market_cached.get(market):
            return
        if market not in self.MARKET_CODE:
            raise ValueError(f"unsupported market: {market}. KOSPI/KOSDAQ만 지원")

        logger.info(f"  [네이버] {market} 종목 목록 조회...")
        # 응답 길이가 pageSize 와 같으면 다음 페이지가 있다고 보고 이어 받는다.
        # 서버가 나중에 pageSize 상한을 낮춰도 중형주가 조용히 잘리지 않게 하는 방어.
        items: list[dict] = []
        page_size = 3000
        for page in range(50):  # 안전장치
            r = requests.get(
                self.STOCK_LIST_URL,
                params={
                    "tradeType": "KRX",
                    "marketType": market,
                    "orderType": "marketSum",
                    "startIdx": page,
                    "pageSize": page_size,
                },
                headers=self.HEADERS,
                timeout=15,
            )
            r.raise_for_status()
            chunk = r.json()
            if not isinstance(chunk, list):
                raise RuntimeError(
                    f"네이버 종목 목록 응답 형식 오류: {type(chunk).__name__}"
                )
            items.extend(chunk)
            if len(chunk) < page_size:
                break

        # ETF 합치기 전에 검사한다. 뒤에서 세면 주식이 0건이어도 ETF 수백 건이 합쳐져
        # 예외 없이 지나가고, 유니버스가 ETF 만으로 조립된다.
        if not items:
            raise RuntimeError(
                f"네이버 종목 목록 0건 ({market}) — API 응답 형식 변경 가능성"
            )

        total = 0
        for item in items:
            code = item.get("itemcode")
            if not code:
                continue
            per_value, per_negative = _classify_per(item.get("per"), item.get("eps"))
            volume = _to_optional_float(item.get("tradeVolume"))
            self._ticker_cache[code] = {
                "name": (item.get("itemname") or "").strip(),
                "market": market,
                "market_cap": _to_optional_float(item.get("marketSum")) or 0.0,
                "volume": int(volume) if volume is not None else None,
                # 펀더멘털 (UI 표시 + 의사결정용). 결측은 None
                "per": per_value,
                "per_negative": per_negative,  # 적자 종목 식별 플래그
                "roe": _to_optional_float(item.get("roe")),
                "foreign_pct": _to_optional_float(item.get("frgnHoldRate")),
            }
            total += 1

        if market == "KOSPI":
            try:
                for item in self._get_etf_items():
                    code = item.get("itemcode")
                    if not code or code in self._ticker_cache:
                        continue
                    quant = item.get("quant")
                    self._ticker_cache[code] = {
                        "name": (item.get("itemname") or "").strip(),
                        "market": market,
                        "market_cap": float(item.get("marketSum") or 0) * 100_000_000,
                        "volume": int(quant) if quant is not None else None,
                        "trading_value": _etf_trading_value(item),
                        "per": None,
                        "per_negative": False,
                        "roe": None,
                        "foreign_pct": None,
                    }
                    total += 1
            except EtfListUnavailable:
                pass  # 경고는 _get_etf_items 가 이미 남겼다. 주식만 사용한다.
            except Exception as e:
                logger.warning(f"  [네이버] ETF 목록 합치기 실패, 주식만 사용: {e}")

        self._market_cached[market] = True
        logger.info(f"  [네이버] {market} 종목 목록 완료: {total}종목")


# --- 판정 입력 수집 (구 core/judge_data/client.py) ---

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36",
    "Referer": "https://m.stock.naver.com/",
}
MAX_CONCURRENCY = 12  # 원본 acquireSlot 과 같은 동시 요청 상한
REQUEST_TIMEOUT_SEC = 8.0
RETRY_DELAY_SEC = 0.5

_RANKING_URL = "https://m.stock.naver.com/api/stocks/{ranking}/{market}?page={page}&pageSize=100"
_STOCK_URL = "https://m.stock.naver.com/api/stock/{code}"
_CHART_URL = (
    "https://api.stock.naver.com/chart/domestic/{kind}/{code}/day"
    "?startDateTime={start}0000&endDateTime={end}2359"
)
_ITEM_URLS = {
    "integration": _STOCK_URL + "/integration",
    "trend": _STOCK_URL + "/trend",
    "disclosure": _STOCK_URL + "/disclosure",
    "news": "https://m.stock.naver.com/api/news/stock/{code}?pageSize=5&page=1",
    "finance_annual": _STOCK_URL + "/finance/annual",
    "finance_quarter": _STOCK_URL + "/finance/quarter",
}
assert set(_ITEM_URLS) == set(RAW_ITEM_KINDS)


class NaverJudgeClient:
    """판정 입력용 네이버 JSON API 호출. 실패는 예외 대신 None 으로 돌려준다.

    max_seconds 가 지나면 더 요청하지 않는다. 네이버 장애가 cron lock 을
    오래 잡는 것을 막는다.
    """

    name = "naver"

    def __init__(self, max_seconds: float = 600.0) -> None:
        self._deadline = time.monotonic() + max_seconds

    def fetch_json(self, url: str) -> Any | None:
        """연결 오류·429·5xx 만 한 번 재시도한다."""
        for attempt in range(2):
            if attempt:
                time.sleep(RETRY_DELAY_SEC)
            if time.monotonic() >= self._deadline:
                logger.warning("전체 수집 제한 시간 초과로 요청 생략: %s", url)
                return None
            try:
                # Session 금지: 첫 응답의 쿠키와 연결을 다시 쓰면 종목별 API 가 응답 없이 멈춘다 (2026-12-29 실측)
                response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT_SEC)
                if response.status_code == 429 or response.status_code >= 500:
                    continue
                return response.json() if response.ok else None
            except ValueError:  # JSON 파싱 실패 (requests.JSONDecodeError 포함)
                return None
            except requests.RequestException as exc:
                logger.debug("요청 실패 (%s): %s", url, exc)
        return None

    def fetch_ranking(self, ranking: str, market: str, page: int) -> Any | None:
        return self.fetch_json(_RANKING_URL.format(ranking=ranking, market=market, page=page))

    def fetch_basic(self, code: str) -> Any | None:
        return self.fetch_json(_STOCK_URL.format(code=code) + "/basic")

    def fetch_chart(self, chart_kind: str, code: str, start: str, end: str) -> Any | None:
        return self.fetch_json(_CHART_URL.format(kind=chart_kind, code=code, start=start, end=end))

    def fetch_item(self, item: str, code: str) -> Any | None:
        return self.fetch_json(_ITEM_URLS[item].format(code=code))


class NaverCollector(NaverSource, NaverJudgeClient):
    """전략·판정 두 경로를 한 인스턴스로 묶은 기본 공급처.

    종류별로 공급처를 나눠도 같은 naver 로 해석되면 registry 가 이
    인스턴스를 공유하므로 크롤링 캐시와 수집 제한 시간이 하나로 유지된다.
    """

    def __init__(self, max_seconds: float = 600.0) -> None:
        NaverSource.__init__(self)
        NaverJudgeClient.__init__(self, max_seconds)

    # DailyDataSource의 미지원 기본 구현이 MRO에서 먼저 잡히므로 판정 경로를 명시 위임한다.
    def fetch_ranking(self, ranking: str, market: str, page: int) -> Any | None:
        return NaverJudgeClient.fetch_ranking(self, ranking, market, page)

    def fetch_basic(self, code: str) -> Any | None:
        return NaverJudgeClient.fetch_basic(self, code)

    def fetch_chart(self, chart_kind: str, code: str, start: str, end: str) -> Any | None:
        return NaverJudgeClient.fetch_chart(self, chart_kind, code, start, end)

    def fetch_item(self, item: str, code: str) -> Any | None:
        return NaverJudgeClient.fetch_item(self, item, code)
