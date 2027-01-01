"""핵심 조합 R1·R5·R3·R4: 등록 지점 동기 검사, 신호 변환, 판정 유니버스 제한.

등록이 빠져도 예외 없이 조용히 실패하는 지점들을 하나씩 고정한다.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

from core.data_fetch import DataClient
from core.data_sources.base import DailyDataSource
from core.judge.definitions import CORE_COMBOS
from core.judge_screen_file import load_judge_universe
from core.runner import RunnerConfig, ScanRunner
from core.strategy_base import ScanContext
from strategies import REGISTRY

ROOT = Path(__file__).parent.parent
FAMILY = "strategy_core"
NAMES = {f"strategy_core_{d.id.lower()}": d.name for d in CORE_COMBOS}
WEB_NAMES = {
    "strategy_core_r1": "저점 급락 반전",
    "strategy_core_r5": "신저가 반등",
    "strategy_core_r3": "수렴 돌파+수급 확인",
    "strategy_core_r4": "3일 하락 후 첫 상승+수급 확인",
}
REGIMES_7 = ("UPTREND_STRONG", "UPTREND_WEAK", "RANGE_TIGHT", "RANGE", "DOWNTREND_WEAK", "DOWNTREND_STRONG", "MIXED")

each_sid = pytest.mark.parametrize("sid", list(NAMES))


# ── 등록 동기 ────────────────────────────────────────────────────────────────


def test_대상은_네_조합이다():
    assert set(NAMES) == {"strategy_core_r1", "strategy_core_r5", "strategy_core_r3", "strategy_core_r4"}
    assert {sid for sid in REGISTRY if sid.startswith(FAMILY)} == set(NAMES)


@each_sid
def test_registry_무인자_생성(sid):
    strategy = REGISTRY[sid]()
    assert (strategy.name, strategy.timeframe, strategy.core_id) == (sid, "1D", sid[-2:].upper())


@each_sid
def test_entry_gate_등록(sid, caplog):
    from core.decision.entry_gate import (
        ENTRY_GATE_POLICY,
        _normalize_family,
        is_strategy_allowed,
    )

    assert _normalize_family(sid) == FAMILY
    assert set(ENTRY_GATE_POLICY[FAMILY]) == set(REGIMES_7)
    assert is_strategy_allowed(sid, "RANGE") and is_strategy_allowed(sid, "DOWNTREND_WEAK")
    assert "미등록" not in caplog.text


def test_entry_gate는_국면마다_기존_전략_중_가장_관대하다():
    from core.decision.entry_gate import ENTRY_GATE_POLICY

    rank = {"block": 0, "allow_strong_only": 1, "allow": 2}
    others = [policy for family, policy in ENTRY_GATE_POLICY.items() if family != FAMILY]
    for regime in REGIMES_7:
        assert rank[ENTRY_GATE_POLICY[FAMILY][regime]] == max(rank[p[regime]] for p in others), regime


@each_sid
def test_trade_plan_등록과_고정_청산(sid):
    from core.trade_plan_calc import STRATEGY_PARAMS, resolve_base_strategy_id
    from strategies._trade_plan_apply import apply_dynamic_trade_plan

    assert resolve_base_strategy_id(sid) == FAMILY
    assert FAMILY in STRATEGY_PARAMS
    cand = SimpleNamespace(score=1.0, entry_price=100.0, stop_loss=96.0, target_1=108.0, target_2=108.0,
                           metadata={"atr_14": 3.0})
    apply_dynamic_trade_plan([cand], sid)
    assert (cand.stop_loss, cand.target_1, cand.target_2) == (96.0, 108.0, 108.0)
    assert cand.metadata["trade_plan_method"] == "fixed_pct"


@each_sid
def test_인버스_제외_패밀리(sid):
    from core.runner import _INVERSE_EXCLUDED_FAMILIES

    assert sid.startswith(_INVERSE_EXCLUDED_FAMILIES)


@each_sid
def test_weights_모든_표에_1(sid):
    weights = yaml.safe_load((ROOT / "weights.yml").read_text(encoding="utf-8"))
    assert weights["strategy_weights"][sid] == 1.0
    assert {"BULL", "NEUTRAL", "BEAR", *REGIMES_7} <= set(weights["strategy_weights_by_regime"])
    for regime, row in weights["strategy_weights_by_regime"].items():
        assert row[sid] == 1.0, regime


@each_sid
def test_signals_builder_등록(sid):
    from output.signals_builder import (
        _STRATEGY_LABELS,
        _base_strategy,
        _build_market_configs,
    )

    assert _base_strategy(sid) == FAMILY
    assert _STRATEGY_LABELS[sid] == (NAMES[sid], "CORE COMBO")
    for market, cfg in _build_market_configs().items():
        assert cfg.strategy_score_weights[FAMILY] == 1.0, market


@each_sid
def test_holding_등록(sid):
    from output.holding_recommender import (
        _BACKTEST_STRATEGY_KEYS,
        canonical_holding_strategy,
    )

    assert canonical_holding_strategy(sid, "1D") == f"Core_{sid[-2:].upper()}"
    assert canonical_holding_strategy(sid, "1D") in _BACKTEST_STRATEGY_KEYS


@each_sid
def test_근거_칩(sid):
    from output.signal_components import build_signal_components

    chips = build_signal_components(
        {"core_id": sid[-2:].upper(), "verdict": "관망", "judge_score": 55, "stage": 4, "stage_name": "돌파",
         "breakout_line": 9850.0}, sid)
    assert [(c["key"], c["status"], c["value"]) for c in chips] == [
        ("core_combo", "ok", NAMES[sid]),
        ("judge_verdict", "warn", "관망 · 55점"),
        ("judge_stage", "ok", "4단계 돌파"),
        ("breakout_line", "ok", "9,850원"),
    ]


@each_sid
def test_웹_라벨_등록(sid):
    """웹은 labels.ts 의 CORE_NAMES 에 있는 화면용 이름을 쓴다. 서버 이름과 다른 것이 정상이다."""
    lib = ROOT / "signal-web/src/lib"
    block = re.search(r"CORE_NAMES[^{]*\{(.*?)\n\};", (lib / "labels.ts").read_text(encoding="utf-8"), re.DOTALL)
    assert dict(re.findall(r"^  (\w+): '([^']+)',$", block[1], re.MULTILINE))[sid[-2:].upper()] == WEB_NAMES[sid]
    assert "return CORE_NAMES[core]" in (lib / "strategy.ts").read_text(encoding="utf-8")


# ── 신호 변환 ────────────────────────────────────────────────────────────────


def _stock(code: str, matched: list[str], **overrides) -> dict:
    return {
        "code": code, "name": f"종목{code}", "market": "KOSPI", "price": 10_500, "score": 62, "verdict": "분할매수",
        "stage": 2, "stage_name": "매집", "matched": matched, "exclusions": [], "breakout_line": None,
        "base_date": "2026-12-28", **overrides,
    }


def _write(path: Path, stocks: list[dict], failed: list[dict] | None = None,
           generated_at="2026-12-28T16:40:00+09:00") -> Path:
    path.write_text(json.dumps({"generated_at": generated_at, "stocks": stocks, "failed": failed or []}, ensure_ascii=False), encoding="utf-8")
    return path


def _ctx(ohlcv: dict[str, pd.DataFrame] | None = None, target_date: str = "20261228") -> ScanContext:
    return ScanContext(target_date=target_date, universe=(), ohlcv=ohlcv or {}, names={}, market_caps={},
                       market="KOSPI")


def _scan(sid: str, path: Path, ctx: ScanContext | None = None, top_n: int = 20):
    return type(REGISTRY[sid]())(judge_screen_path=path).scan(ctx or _ctx(), top_n)


@each_sid
def test_matched_종목만_신호가_된다(sid, tmp_path):
    path = _write(tmp_path / "j.json", [
        _stock("000010", [sid[-2:].upper(), "K17"]), _stock("000020", ["K17"]), _stock("000030", []),
    ])
    [cand] = _scan(sid, path)
    assert (cand.ticker, cand.name, cand.strategy) == ("000010", "종목000010", sid)
    assert cand.signal_date == pd.Timestamp("2026-12-28")
    assert cand.score == 620
    assert cand.entry_price == 10_500
    assert cand.stop_loss == pytest.approx(10_080)
    assert cand.target_1 == cand.target_2 == pytest.approx(11_340)
    meta = cand.metadata
    assert (meta["core_id"], meta["judge_score"], meta["verdict"], meta["stage"], meta["breakout_line"]) == (
        sid[-2:].upper(), 62, "분할매수", 2, None)
    assert meta["trade_plan_method"] == "fixed_pct"


def test_exclusions가_있으면_제외한다(tmp_path):
    path = _write(tmp_path / "j.json", [
        _stock("000010", ["R1"], exclusions=["당일 급등"]), _stock("000020", ["R1"]),
    ])
    assert [c.ticker for c in _scan("strategy_core_r1", path)] == ["000020"]


def test_점수_null은_500이고_0점은_0이다(tmp_path):
    path = _write(tmp_path / "j.json", [
        _stock("000010", ["R1"], score=0), _stock("000020", ["R1"], score=None), _stock("000030", ["R1"], score=90),
    ])
    assert [(c.ticker, c.score) for c in _scan("strategy_core_r1", path)] == [
        ("000030", 900), ("000020", 500), ("000010", 0)]
    assert [c.ticker for c in _scan("strategy_core_r1", path, top_n=1)] == ["000030"]


def test_돌파선은_R3에만_담긴다(tmp_path):
    path = _write(tmp_path / "j.json", [_stock("000010", ["R3", "R4"], breakout_line=9_850.0)])
    assert _scan("strategy_core_r3", path)[0].metadata["breakout_line"] == 9_850.0
    assert _scan("strategy_core_r4", path)[0].metadata["breakout_line"] is None


def test_돌파선_필드가_없던_파일도_읽는다(tmp_path):
    stock = _stock("000010", ["R3"])
    del stock["breakout_line"]
    [cand] = _scan("strategy_core_r3", _write(tmp_path / "j.json", [stock]))
    assert cand.metadata["breakout_line"] is None


def test_진입가는_판정일_종가를_우선한다(tmp_path):
    path = _write(tmp_path / "j.json", [_stock("000010", ["R1"]), _stock("000020", ["R1"])],
                  generated_at="2026-12-29T16:40:00+09:00")
    index = pd.to_datetime(["2026-12-24", "2026-12-28", "2026-12-29"])
    bars = pd.DataFrame({"close": [9_000.0, 10_000.0, 12_000.0], "volume": [100, 300, 900]}, index=index)
    cands = {c.ticker: c for c in _scan(
        "strategy_core_r1", path, _ctx({"000010": bars, "000020": bars.iloc[:1]}, target_date="20261229"))}
    assert cands["000010"].entry_price == 10_000
    assert cands["000010"].volume_20d_avg == 200, "판정일 뒤의 봉은 쓰지 않는다"
    assert cands["000020"].entry_price == 10_500, "판정일 봉이 없으면 price"


def test_스캔_기준일보다_뒤의_판정은_쓰지_않는다(tmp_path):
    path = _write(tmp_path / "j.json", [_stock("000010", ["R1"])])
    assert _scan("strategy_core_r1", path, _ctx(target_date="20261224")) == []


def test_이상한_종목_하나가_나머지를_막지_않는다(tmp_path, caplog):
    path = _write(tmp_path / "j.json", [_stock("000010", ["R1"], price=None), _stock("000020", ["R1"])])
    assert [c.ticker for c in _scan("strategy_core_r1", path)] == ["000020"]
    assert "000010" in caplog.text


@each_sid
def test_파일이_없으면_빈_리스트와_경고(sid, tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        assert _scan(sid, tmp_path / "missing.json") == []
    assert "파일 없음" in caplog.text


@pytest.mark.parametrize("body", [
    b"{", b"\xff\xfe", b"[]", b'{"stocks": []}', b'{"stocks": {}, "failed": []}', b'{"stocks": [1], "failed": []}',
], ids=["잘림", "UTF-8 아님", "객체 아님", "failed 없음", "stocks 형식", "종목 형식"])
def test_손상이면_빈_리스트와_경고(body, tmp_path, caplog):
    path = tmp_path / "j.json"
    path.write_bytes(body)
    with caplog.at_level(logging.WARNING):
        assert _scan("strategy_core_r1", path) == []
        assert load_judge_universe(path) is None
    assert "손상" in caplog.text


def test_무인자_전략은_환경변수_경로를_읽는다(tmp_path, monkeypatch):
    path = _write(tmp_path / "j.json", [_stock("000010", ["R5"])])
    monkeypatch.setenv("JUDGE_SCREEN_PATH", str(path))
    assert [c.ticker for c in REGISTRY["strategy_core_r5"]().scan(_ctx(), 20)] == ["000010"]


# ── runner: 판정 유니버스 제한 ───────────────────────────────────────────────


class _Source(DailyDataSource):
    """KOSPI 5종목, 거래량은 앞 종목일수록 많다."""

    name = "fake"
    tickers = ("000010", "000020", "000030", "000040", "000050")

    def get_tickers(self, market, target_date):
        return list(self.tickers)

    def get_ticker_name(self, ticker):
        return ticker

    def get_ohlcv(self, ticker, start, end):
        return pd.DataFrame(
            {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1_000_000},
            index=pd.date_range("2026-11-19", periods=40, freq="D"),
        )

    def get_market_cap(self, market, target_date):
        return pd.DataFrame({
            t: {"시가총액": 6_000 * 1e8, "종목명": f"종목{t}", "거래량": 1_000_000 - i}
            for i, t in enumerate(self.tickers)
        }).T


class _SeenUniverse:
    name = "seen"

    def scan(self, ctx, top_n):
        self.universe = ctx.universe
        return []


def _run(path: Path, *strategies, **config):
    client = DataClient(ticker_list_sources=[_Source()], ohlcv_sources=[_Source()])
    runner = ScanRunner(client, RunnerConfig(judge_screen_path=path, **config))
    return runner.run(list(strategies), target_date="20261228")


def test_유니버스는_stocks와_failed_전체다(tmp_path):
    path = _write(
        tmp_path / "j.json", [_stock("000030", []), _stock("999990", [])], [{"code": "000050", "name": "", "reason": ""}],
    )
    seen = _SeenUniverse()
    _run(path, seen)
    assert set(seen.universe) == {"000030", "000050", "999990"}


def test_교집합에는_거래량_상위_N_컷을_다시_적용하지_않는다(tmp_path):
    seen = _SeenUniverse()
    _run(_write(tmp_path / "j.json", [_stock("000040", []), _stock("000050", [])]), seen, max_universe_size=1)
    assert set(seen.universe) == {"000040", "000050"}


@pytest.mark.parametrize("body", [None, "{", '{"stocks": [], "failed": []}'], ids=["없음", "손상", "0종목"])
def test_판정_파일을_못_쓰면_기존_유니버스로_폴백한다(body, tmp_path, caplog):
    path = tmp_path / "j.json"
    if body is not None:
        path.write_text(body, encoding="utf-8")
    seen = _SeenUniverse()
    with caplog.at_level(logging.WARNING):
        _run(path, seen)
    assert set(seen.universe) == set(_Source.tickers)
    assert "폴백" in caplog.text


def test_runner를_거친_신호가_signals_json까지_도달한다(tmp_path, monkeypatch):
    """스캔 시장 밖(KOSDAQ) 종목도 상품 유형을 유지해 통합 랭킹에 들어간다."""
    from datetime import datetime

    from core.decision.config import WeightConfig
    from output.models import MarketSnapshot
    from output.signals_builder import build_signals_payload

    class FixedTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 28, 17, tzinfo=tz)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("core.decision.signal_status.datetime", FixedTime)
    path = _write(tmp_path / "j.json", [
        _stock("000010", ["R3"], price=103, breakout_line=99.0),
        _stock("000020", ["R3"], price=108), _stock("000030", ["R3"], price=96),
        _stock("900010", ["R3"], market="KOSDAQ", price=103),
    ])
    result = _run(path, REGISTRY["strategy_core_r3"]())
    assert result.errors == {}
    [(_, cands)] = result.candidates_by_strategy_tf.items()
    assert {c.ticker: (c.entry_price, c.metadata["product_type"]) for c in cands} == {
        "000010": (100.0, "STOCK"), "000020": (100.0, "STOCK"),
        "000030": (100.0, "STOCK"), "900010": (100.0, "STOCK")}

    payload = build_signals_payload(
        MarketSnapshot(generated_at="2026-12-28T16:45:00+09:00", source={}, market_indices={}, tickers={}),
        {"strategy_core_r3": cands}, weight_config=WeightConfig.load(ROOT / "weights.yml"), target_date="20261228",
    )
    raw = {s.ticker: s for s in payload.signals if s.strategy.id == "strategy_core_r3"}
    assert set(raw) == {"000010", "900010"}
    signal = raw["000010"]
    assert signal.live_quote.current_price == 103
    assert signal.strategy.label == "R3 삼각수렴 돌파+수급"
    plan = signal.trade_plan
    assert (plan.entry, plan.stop, plan.target_1, plan.rr_ratio, plan.rr_band) == (100, 96, 108, 2.0, "SWEET")
    assert {s.ticker for s in payload.signals if s.strategy.id == "all"} == {"000010", "900010"}


@pytest.mark.parametrize("bad", [
    {"matched": "R30"}, {"exclusions": None}, {"base_date": None}, {"price": 0}, {"breakout_line": "오류"},
])
def test_손상된_필드로_신호를_만들지_않는다(tmp_path, caplog, bad):
    stock = _stock("000010", ["R3"])
    stock.update(bad)
    assert _scan("strategy_core_r3", _write(tmp_path / "j.json", [stock])) == []
    assert "신호 변환 실패" in caplog.text


def test_종가만_있는_역순_일봉과_결측_종가(tmp_path):
    path = _write(tmp_path / "j.json", [_stock("000010", ["R1"]), _stock("000020", ["R1"])])
    bars = pd.DataFrame({"close": [10000, 9000]}, index=pd.to_datetime(["20261228", "20261224"]))
    ctx = _ctx({"000010": bars, "000020": bars.assign(close=float("nan"))})
    assert [c.entry_price for c in _scan("strategy_core_r1", path, ctx)] == [10000, 10500]


@pytest.mark.parametrize("runner_ok", [True, False])
def test_runner_경로가_환경변수보다_우선한다(tmp_path, monkeypatch, runner_ok):
    good = _write(tmp_path / "good", [_stock("000010", ["R3"])])
    missing = tmp_path / "missing"
    monkeypatch.setenv("JUDGE_SCREEN_PATH", str(missing if runner_ok else good))
    result = _run(good if runner_ok else missing, REGISTRY["strategy_core_r3"]())
    assert not result.errors
    assert result.universe_size == (1 if runner_ok else 5)
    assert len(result.candidates_by_strategy["strategy_core_r3"]) == int(runner_ok)


@pytest.mark.parametrize("code", ["", "12345", "1234567", "12345!", "가12345", "１２３４５６"])
@pytest.mark.parametrize("section", ["stocks", "failed"])
def test_잘못된_코드가_있으면_전체_폴백(tmp_path, caplog, code, section):
    stocks = [_stock("000010", ["R3"])]
    failed = []
    (stocks if section == "stocks" else failed).append(_stock(code, ["R3"]))
    path = _write(tmp_path / "j", stocks, failed)
    assert load_judge_universe(path) is None
    result = _run(path, REGISTRY["strategy_core_r3"]())
    assert result.universe_size == 5
    assert result.candidates_by_strategy["strategy_core_r3"] == []
    assert "손상" in caplog.text and "폴백" in caplog.text


@pytest.mark.parametrize("stamp", ["2026-12-27T16:40:00+09:00", "오류", None])
def test_생성일_불일치_폴백(tmp_path, caplog, stamp):
    path = _write(tmp_path / "j", [_stock("000010", ["R3"])], generated_at=stamp)
    result = _run(path, REGISTRY["strategy_core_r3"]())
    assert result.universe_size == 5
    assert result.candidates_by_strategy["strategy_core_r3"] == []
    assert "폴백" in caplog.text


def test_KST_생성일과_영숫자_코드(tmp_path):
    path = _write(tmp_path / "j", [_stock("00A01b", ["R3"])], generated_at="2026-12-27T16:00:00Z")
    assert [c.ticker for c in _scan("strategy_core_r3", path)] == ["00A01b"]


def test_통합_스캔은_직전_거래일_목록만_재사용한다(tmp_path):
    path = _write(tmp_path / "j", [_stock("000030", ["R3"])], generated_at="2026-12-24T16:10:00+09:00")
    result = _run(path, REGISTRY["strategy_core_r3"](), market="ALL")
    assert result.universe_size == 1
    assert not result.candidates_by_strategy["strategy_core_r3"]
    with pytest.raises(RuntimeError, match="500∩500"):
        _run(tmp_path / "missing", market="ALL")
