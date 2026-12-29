"""수신과 과거 이력 정리에 공통 적용하는 공개 문장 검사."""
import re
import unicodedata

# 공개 시장 지표와 기업 재무를 먼저 구분한다. 같은 문장의 나머지 부분도 계속 검사한다.
_MARKET = re.compile(
    r"(?:외국인|외인|기관|연기금)(?:투자자)?(?:주식)?보유(?:율|비율|비중|수량|주식수)"
    r"|(?:공매도|신용거래융자|신용융자|신용|대차거래|대차|수주)잔고(?!종목)"
    r"|(?:현금|기술|특허|자사주)(?:을|를)?보유(?!종목|주식)"
)
_PRIVATE = re.compile(
    r"평단(?!기(?!준))|평균단가|매입(?:단)?가(?!능|속|세|치)|매수단가|평균매수가|계좌|잔고|홀딩(?:유지|중)"
    r"|보유(?!율|비율)|들고있|이미매수|(?:내|매수|매입|주문)수량|수량(?:은|이)?[:=]?\d"
    r"|(?:내|제|나의)(?:주식|종목|포트폴리오)\d+주"
)
# 분모가 25~31이거나 기간 표현이 붙으면 득표가 아니라 날짜·분기다.
_TOTAL = r"(?!(?:2[5-9]|3[01])(?!\d))\d+(?!\d|부터|이후|이전|까지|분기)"
_VOTES = re.compile(
    r"\d{1,3}표(?!준|시|현|본)"
    r"|(?:한|두|세|네|다섯|여섯|일|이|삼|사|오|육|칠|팔|구|십)표(?!준|시|현|본|적|채|면|정)"
    r"|(?:(?:찬성|반대)(?:의견)?|매수의견|매도의견|득표|투표수)(?:는|가|은|이)?[:=]?\d"
    r"|\d{1,3}명(?:이|의|은)?(?:찬성|반대|매수|매도)|\d{1,3}명중\d+명"
    r"|(?<!순)(?:매수|매도|중립|유보)[:=]?\d+(?:명|/" + _TOTAL + r")"
    r"|\d{1,3}/\d+(?:명)?(?:찬성|반대)|\d{1,3}/" + _TOTAL + r"(?:명)?(?:매수|매도)(?!세)"
    r"|(?:전문가|거장|판정단|규칙판정)\d+/\d+"
)


def forbidden(value: object) -> bool:
    if isinstance(value, str):
        text = re.sub(r"[\s\u200b]+", "", unicodedata.normalize("NFKC", value))
        return bool(_PRIVATE.search(_MARKET.sub(" ", text)) or _VOTES.search(text))
    if isinstance(value, dict):
        return any(forbidden(v) for v in value.values())
    if isinstance(value, list):
        return any(forbidden(v) for v in value)
    return False
