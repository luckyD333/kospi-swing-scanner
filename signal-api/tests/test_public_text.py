import json
import re
import unicodedata
from contextlib import closing
from datetime import datetime
from time import perf_counter

import pytest
from app.main import app
from app.public_text import forbidden
from httpx import ASGITransport, AsyncClient

from core.store import connect
from core.store.ticker_values import patch_values, read_values

from .conftest import store_write
from .llm_helpers import CODE, NOW, TOKEN, get, judgment, set_now


@pytest.mark.parametrize("text", [
    "수주 잔고 증가", "신용잔고 감소", "공매도 잔고 감소",
    "자사주 매입 가능성", "자사주 매입 가속",
    "원천기술을 보유한 기업", "특허 보유", "현금 보유 증가", "외국인 보유율 상승",
    "외국인 순매수 12/28부터 지속", "12/28 매수세 유입", "기관 매도 12/24 이후 둔화",
    "저평가. 호평 단기 과열", "이표채 금리 상승", "성장한 표적항암제",
    "외국인 매수 5일 연속", "매수 3/4분기 실적", "외국인 순매수 12/24",
    "원천 기술을 갖고 있는 기업", "RSI 30인 매수 구간", "52주 신고가 돌파", "기관이 100만주 매수했다",
])
def test_market_text_is_allowed(text):
    assert not forbidden(text)


@pytest.mark.parametrize("text", [
    "내 계좌", "계좌 잔고", "내 잔고", "잔고 종목", "보유 중", "보유 종목", "보유 여부", "10주 보유",
    "현금 보유, 내 보유 종목", "기술 보유 종목", "평단 10,000", "매입가 5만원", "매입가는 5만원", "매입 단가",
    "찬성 4명", "찬성이 4명", "매수 의견이 9명", "5명 찬성", "매수 15명", "2/4 찬성", "찬성 2/4",
    "매수 9/24", "18/24 매수", "다섯 표", "5표",
    "현재 100주 갖고 있어", "1,000주를 가지고 있다", "백 주 정도 들고 간다", "10주 샀다", "갖고 있는 종목",
    "24인 중 15인이 매수 의견", "24명 가운데 15명", "15인이 찬성", "매수 15인", "15/24인 매수",
    "평단 기준", "찬성 의견 4명", "신용 잔고 종목", "수주 잔고 증가, 내 계좌", "28/30 찬성", "매수 15/24",
])
def test_private_or_vote_text_is_blocked(text):
    assert forbidden(text)


# 2차 목표 문장을 시작 커밋(cbe6577)의 판정과 지금 판정에 따라 나눈다.
# 시작 커밋은 막고 지금은 받는다: '2차 목표가' 바로 뒤에 같다·동일하다·없다가 이어지고 숫자와 가격 단위가 없다.
NEWLY_ALLOWED = [
    "1차·2차 목표가 같아 부분 익절 구간이 없다", "1·2차 목표가 같아 부분 익절 구간이 없다", "1, 2차 목표가 같다", "1차, 2차 목표가 같으면 한 번에 매도",
    "2차 목표가 없다", "2차 목표가가 없다", "2차 목표가는 없음", "2차 목표가는 없고 추세만 본다", "1차와 2차 목표가 동일하다", "1차와 2차 목표가 동일해 한 번에 매도",
    "두 번째 목표가 없어 전량 매도", "２차\u200b목표가 없다", "2차 목표가 없다. 그래서 2차 목표가 같은 값이라는 말도 없다",
    "2차 목표가 없어 1차에서 전량 매도",
]
# 시작 커밋도 지금도 받는다.
STILL_ALLOWED = [
    "2차 목표는 없다", "1차 목표 12,000원, 2차 목표는 두지 않는다", "2차 목표까지 10거래일", "target20", "2차전지 목표가 12,500원",
    "1차 목표 12,000원(2차 목표 없음)", "2차 목표 도달 시 손절가를 12,000원으로 올린다", "2차 목표 유효, 현재가 10,000원",
    "2차 목표 120 거래일", "2차 목표 100주 매도", "2차 목표 1,000 주 매도", "2차 목표는 2,600선 돌파 뒤 제시",
    "1차 목표 12,000원에서 절반, 2차 50%", "2차 목표에서 50% 매도", "2차 목표 +10%", "2차 목표 50%",
    "12,000원에서 2차 목표 도달", "2차 5,000원 배당", "현재가 $85, 2차 목표", "2차 목표는 전고점인 12,500원", "T2 12,500원",
    "2차 목표 2026-12-31 도달", "2차 목표 100~120일선", "2차 목표 100 ~ 120일선", "2차 목표 2026/12/31", "2차 목표 2026.12.31",
    "12번째 목표 12,500원", "2차 목표 이유로 보류", "2차 목표는 이 원칙대로 정한다", "2차 목표는 이 엔진 수주에 달렸다",
    # 첫 검증에서 잘못 막았던 문장
    "2차 목표는 120일선 회복 뒤 정한다", "2차 목표는 120일선 돌파 후 정한다", "2차 목표는 200일선 저항 확인 뒤 정한다", "2차 목표 200일선 돌파 시 검토",
    "2차 목표는 지지선 10,000원 위에서 유효", "2차 목표는 손절가 9,500원 위에서 유지", "2차 목표는 현재가 10,000원 위에서 다시 정한다",
    "2차 목표는 1차 목표 12,000원으로 충분해 두지 않는다", "1차 목표에서 절반, 2차 50%", "1차 목표에서 50%, 2차 50%",
    "2차 목표는 유가 80달러 위에서는 보류", "2차 목표는 환율 1,400원 위에서는 보류", "2차 목표는 +5% 상승 뒤 다시 정한다",
    "감산 목표 1차 10%, 2차 20%", "목표가 상향, 2차 5% 상승", "2차 목표 5,000가구 공급",
]
# 시작 커밋도 지금도 막는다.
STILL_BLOCKED = [
    "2차 목표가 12,500원", "target2 12500", "TARGET_2 12000", "target2 없음", "Target 2 없음", "두 번째 목표가는 1만2천원", "２ 차 목표가 120원", "target 2,500원",
    "1차·2차 목표가 12,500원", "2차 목표가격은 약 12,500원", "2차 목표가 +10%", "2차 목표가. 12,500원", "2차 목표가\n- 12,500원", "2차 목표가 85달러",
    "2차 목표가 변함없이 유지", "2차 목표가 변함없이 12,500원", "2차 목표가 없지 않다", "2차 목표가 같지 않다",
    "2차 목표가까지 10거래일", "2차 목표가 도달 시 매도", "target2까지 10거래일", "2차 목표가는 보류",
    "2차 목표가 없다. 10거래일 안에 정리", "3차 목표가 있고 2차 목표가 없다", "2차 목표가 같아 두 배", "2차 목표가 없는 원인", "하지만 원래 2차 목표가는 없다",
    "2차 목표가 없다. 상승 여력은 10％", "2차 목표가 없다. 상승 여력은 십％", "2차 목표가 없다. 팔십 달러", "2차 목표가 없다. 십 퍼센트 위", "2차 목표가 없다. 열 프로 위",
    "2차 목표가 없어 1차 목표 12,000원에서 전량 매도", "2차 목표가 없어 만 원으로 정했다", "2차 목표가 없다. 2차 목표 12,500원",
    "2차 목표가 없다. 2차 목표가 만이천", "2차 목표가 없다. 2차 목표가 12,500원", "2차 목표가 없다. target2",
    "2차 목표가 없어 2차례 나눠 매도", "2차 목표가 없어 1차례 매도", "2차 목표가 없다. 팔십 불", "2차 목표가 없다. 팔십 유로", "2차 목표가 없다. 천 엔",
    # 첫 검증에서 잘못 받았던 문장
    "2차 목표가 및 1차 목표가 12,000원", "1차 목표가 12,000원, 2차 목표가 상동", "1차 목표가 12,000원이고 2차 목표가도 마찬가지",
    "2차 목표가와 1차 목표가는 12,000원", "2차 목표가와 1차 목표가 12,000원", "2차 목표가, 1차 목표가 12,000원", "2차 목표가 역시 1차 목표가 12,000원",
    "2차 목표가 겸 1차 목표가 12,000원", "1차 목표가(12,000원)=2차 목표가", "1차 목표가 12,000원에 2차 목표가를 맞춘다", "1차 목표가 12,000원, 2차 목표가 일치",
    "1차 목표가 12,000원, 2차 목표가는 1차 목표가 그대로", "1차 목표가 12,000원이고 2차 목표가도 그 가격이다", "1차 목표가 12,000원, 2차 목표가도 이 값",
    "2차 목표가는 1차 목표가에서 변동 없음, 1차 목표가 12,000원", "현재가 12,500원에서 2차 목표가 도달", "현재가 12,500원으로 2차 목표가에 도달했다",
    "현재가가 2차 목표가다. 현재가 12,500원", "2차 목표가 도달. 현재가 12,500원",
    # 두 번째 검증에서 잘못 받았던 문장
    "2차 목표가 없음에서 12,500원으로 상향", "2차 목표가 없어 12,500원으로 새로 정했다", "2차 목표가 없다. 대신 2차는 12,500원", "2차 목표가 없음 → 12,500원",
    "2차 목표가 없음, 신규 12,500원", "2차 목표가 없음을 12,500원으로 수정", "2차 목표가 없음(기존 12,500원)", "2차 목표가 없다. 2차: 12,500원",
    "2차 목표가 없다. 2차 목표는 전고점인 12,500원", "2차 목표가 없지만 두 번째 목표는 대략 12,500원", "2차 목표가는 진입가보다 스무 프로 위", "2차 목표가 열 프로 위",
    "2차 목표가는 진입가의 여섯 배", "2차 목표가는 진입가의 한 배 반", "2차 목표가는 진입가의 갑절", "2차 목표가 만 이 천", "2차 목표가 일이오공공",
    # 세 번째 검증에서 잘못 받았던 문장
    "2차 목표가는 진입가보다 오% 위", "2차 목표가는 진입가보다 스무% 위", "2차 목표가는 진입가보다 십% 위", "2차 목표가는 진입가보다 두세 프로 위",
    "2차 목표가는 진입가보다 서너 프로 위", "2차 목표가는 진입가의 한두 배", "2차 목표가는 진입가보다 이삼 퍼센트 위", "2차 목표가는 진입가보다 칠팔 퍼센트 위",
    "2차 목표가는 진입가보다 열두세 프로 위", "2차 목표가는 진입가의 두어 배", "2차 목표가는 진입가보다 삼점오 퍼센트 위", "2차 목표가는 진입가의 일점오 배",
    "2차 목표가는 진입가보다 영점오 프로 위", "2차 목표가는 만 원인데 저항이 있다", "만 원인 2차 목표가", "2차 목표가는 진입가보다 두 틱 위",
    "2차 목표가는 진입가보다 세 호가 위", "2차 목표가는 진입가보다 두 자릿수 위", "2차 목표가는 진입가보다 오 퍼 위", "2차 목표가는 진입가의 더블",
    "2차 목표가는 진입가의 반 배", "2차 목표가는 진입가보다 몇 프로 위", "2차 목표가는 수만 원",
    # PR #9 리뷰에서 잘못 받았던 문장
    "2차 목표가 없고 두 후보의 점수는 1 차이", "2차 목표가 없어 1 차익실현", "2차 목표가 없는 2차전지", "2차 목표가 없고 점수는 1.2 차이", "target2 12",
]
# 시작 커밋은 받고 지금은 막는다: 다른 표기의 2차 목표에 금액이 바로 이어진다.
NEWLY_BLOCKED = [
    "2차 목표 12,500원", "Target 2 12,500원", "2차 목표는 12,500입니다", "2차 목표: 12500", "2차 목표 - 12500", "2차 목표(12,500원)", "2차 목표는 약 12,500",
    "2차\u200b목표\n12,500원", "두 번째 목표는 1만 2천 5백원", "2차 목표는 1.25만원", "2차 목표 12,500원인 종목", "2차 목표 85달러", "2차 목표 $85",
    "2차 목표 만이천원", "2차 목표를 12,500으로 올린다", "2차 목표 12,000~12,500원", "2차 목표 1만~1만2천원", "2번째 목표 12,500원", "2번째 목표가 12,500원",
    "12,500원이 2번째 목표", "1차 목표 12,000원, 2차 목표 12,500원", "1차 목표 12,000원, 2차 12,500원", "12,500원이 2차 목표", "12,500원을 2차 목표로 본다",
    "12,500원이 2차 목표이다", "2차 목표 2026. 12. 31", "2차 목표 100 점",
]


@pytest.mark.parametrize("text", NEWLY_ALLOWED + STILL_ALLOWED)
def test_second_target_text_without_price_is_allowed(text):
    assert not forbidden(text)


@pytest.mark.parametrize("text", STILL_BLOCKED + NEWLY_BLOCKED)
def test_second_target_price_is_blocked(text):
    assert forbidden(text)


def _blocked_at_base(text):
    """시작 커밋 cbe6577 의 2차 목표 검사."""
    text = unicodedata.normalize("NFKC", text)
    if re.search(r"(?i:target_?2)[\s\u200b]+\d", text):
        return True
    return bool(re.search(r"(?:2차|두번째)목표(?:가|가격)|(?i:target_?2)(?!\d)", re.sub(r"[\s\u200b]+", "", text)))


def test_only_expected_texts_differ_from_base():
    texts = NEWLY_ALLOWED + STILL_ALLOWED + STILL_BLOCKED + NEWLY_BLOCKED
    assert [text for text in texts if _blocked_at_base(text) and not forbidden(text)] == NEWLY_ALLOWED
    assert [text for text in texts if forbidden(text) and not _blocked_at_base(text)] == NEWLY_BLOCKED


@pytest.mark.parametrize("unit", [
    "1", "1,", "1만", "만 ", "1·", " ", "1차 ", "2차 목표 ", "target 2 ", "1차 목표 ", "2차 목표가 ", "2차 목표가 없다 ", "12,500원이 ", "1차 목표 1,000원 2차 ",
])
def test_long_text_is_checked_quickly(unit):
    started = perf_counter()
    forbidden("2차 목표 " + unit * (50_000 // len(unit)))
    assert perf_counter() - started < 2


# -- 주소별 확인 -------------------------------------------------------------
ALLOWED = "1차·2차 목표가 같아 부분 익절 구간이 없다"
BLOCKED = [
    "2차 목표 12,500원", "Target 2 12,500원", "target2 12500", "2차 목표가 12,500원", "두 번째 목표가는 1만2천원", "2차 목표는 12,500입니다",
    "2차 목표가 +10%", "2차 목표가\n- 12,500원", "2차 목표가는 진입가보다 두세 프로 위", "2차 목표가 없어 만 원으로 정했다",
    "2차 목표가 없다. 2차 목표가 12,500원", "1차 목표 12,000원, 2차 12,500원",
]


@pytest.fixture
def root(tmp_path, monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(NOW).astimezone(tz)

    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.delenv("SIGBORA_DB_PATH", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    set_now(monkeypatch, NOW)
    for module in ("app.api.muse_results", "app.api.stocks", "app.services.stocks", "app.services.web_data"):
        monkeypatch.setattr(f"{module}.datetime", FixedClock)
    store_write(tmp_path, "judge_screen", {
        "generated_at": "2026-12-28T16:10:00+09:00", "universe": {}, "algorithms": [], "failed": [],
        "stocks": [{"code": CODE, "name": "가나", "score": 90}],
    })
    return tmp_path


async def _send(method, path, body):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, f"/api/{path}", json=body, headers={"Authorization": f"Bearer {TOKEN}"})


def _recommendation(reason):
    return {"generated_at": "2026-12-28T16:40:00+09:00", "picks": [{
        "rank": 1, "code": CODE, "name": "가나", "score": 82.5, "filter_passed": True, "win_prob": 57.0,
        "reason": reason, "entry": 10050, "stop": 9500, "target": 11000,
    }]}


async def _store_judgments(**changes):
    """대표 판정(universe)과 판정 목록에 나오는 판정(final)을 함께 저장한다."""
    for source in ("universe", "final"):
        body = judgment(id=source, source=source, judged_at="2026-12-28T16:42:00+09:00", **changes)
        assert (await _send("POST", "llm-judgments", body)).status_code == 201


async def test_reason_without_second_target_price_is_stored_and_published(root):
    assert (await _send("POST", "muse-results", _recommendation(ALLOWED))).status_code == 201
    assert (await get("muse-results")).json()["latest"]["picks"][0]["reason"] == ALLOWED
    await _store_judgments(reason=ALLOWED)
    detail = (await get(f"llm-judgments/{CODE}")).json()
    assert detail["representative"]["reason"] == detail["judgments"][0]["reason"] == ALLOWED
    final = (await get(f"stocks/{CODE}")).json()["final"]
    assert final["reason"] == ALLOWED
    patched = await _send("PATCH", f"stocks/{CODE}", {"version": final["version"], "reason": "2차 목표는 없다"})
    assert (patched.status_code, patched.json()["final"]["reason"]) == (200, "2차 목표는 없다")


@pytest.mark.parametrize("text", BLOCKED)
async def test_second_target_price_is_rejected_by_each_address(root, text):
    error = {"error": "forbidden_public_text"}
    for method, path, body in (
        ("POST", "muse-results", _recommendation(text)),
        ("POST", "llm-judgments", judgment(reason=text)),
        ("PATCH", f"stocks/{CODE}", {"version": 0, "reason": text}),
    ):
        response = await _send(method, path, body)
        assert (response.status_code, response.json()) == (422, error), path
    batch = await _send("POST", "llm-judgments/batch", {"judgments": [judgment(reason=text)]})
    assert (batch.status_code, batch.json()["results"][0]["error"]) == (200, "forbidden_public_text")


@pytest.mark.parametrize("text", BLOCKED)
async def test_stored_second_target_price_is_not_published(root, text):
    assert (await _send("POST", "muse-results", _recommendation("저장문장"))).status_code == 201
    await _store_judgments(reason="저장문장", state_summary="저장문장")
    for path in (root / "muse_results.json", root / "llm_judgments" / f"{CODE}.json"):
        saved = path.read_text(encoding="utf-8")
        assert "저장문장" in saved
        path.write_text(saved.replace('"저장문장"', json.dumps(text, ensure_ascii=False)), encoding="utf-8")
    with closing(connect(root / "sigbora.sqlite3")) as conn:
        version = read_values(root / "sigbora.sqlite3", datetime.fromisoformat(NOW), [CODE])[CODE]["version"]
        patch_values(conn, CODE, version, {"reason": text}, datetime.fromisoformat(NOW))

    pick, = (await get("muse-results")).json()["latest"]["picks"]
    detail = (await get(f"llm-judgments/{CODE}")).json()
    row, = detail["judgments"]
    listed, = (await get("stocks")).json()["items"]
    # 가격 문장만 빠지고 숫자가 없는 문장은 남을 수 있다.
    assert pick["reason"] in ("", "2차 목표가 없다.")
    assert row["prices"] is not None and row["reason"] is row["state_summary"] is None
    assert detail["representative"]["reason"] is None
    assert listed["final"]["reason"] is None
    assert (await get(f"stocks/{CODE}")).json()["final"]["reason"] is None
