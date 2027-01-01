"""collector 종류별 공급처 선택: 설정 우선순위, 등록, 명시 오류."""
import pytest

from core.collector import (
    registry,
    DATA_KINDS,
    JudgeCollector,
    available_sources,
    create_judge_collector,
    create_source,
    create_sources_for_kinds,
    env_var_for,
    register_source,
    resolve_source_name,
)

EXPECTED_KINDS = (
    "universe", "ranking", "etf", "quote", "daily", "minute", "index_quote",
    "index_daily", "macro", "flow", "financials", "news", "disclosure",
)
# DATA_SOURCE 하나로 바뀌는 종류. 나머지는 계속 naver 다.
GLOBAL_KINDS = {"daily", "minute", "quote"}


@pytest.fixture(autouse=True)
def _격리된_공급처_설정(monkeypatch):
    """등록한 공급처와 환경변수를 다른 테스트에 남기지 않는다."""
    monkeypatch.setattr("core.collector.registry._FACTORIES", dict(registry._FACTORIES))
    for name in ("DATA_SOURCE", *map(env_var_for, DATA_KINDS)):
        monkeypatch.delenv(name, raising=False)


def test_데이터_종류_13종():
    assert DATA_KINDS == EXPECTED_KINDS
    for kind in DATA_KINDS:
        assert env_var_for(kind) == f"DATA_SOURCE_{kind.upper()}"


@pytest.mark.parametrize("kind", EXPECTED_KINDS)
def test_config_우선순위(kind):
    env = {"DATA_SOURCE": "global-src", env_var_for(kind): "kind-src"}
    assert resolve_source_name(kind, explicit="explicit-src", environ=env) == "explicit-src"
    assert resolve_source_name(kind, environ=env) == "kind-src"
    expected = "global-src" if kind in GLOBAL_KINDS else "naver"
    assert resolve_source_name(kind, environ={"DATA_SOURCE": "global-src"}) == expected
    assert resolve_source_name(kind, environ={}) == "naver"


def test_config_종류별_설정은_다른_종류에_새지_않는다():
    env = {"DATA_SOURCE_NEWS": "news-src"}
    assert resolve_source_name("news", environ=env) == "news-src"
    assert resolve_source_name("disclosure", environ=env) == "naver"


def test_모르는_종류는_명시_오류():
    with pytest.raises(ValueError, match="데이터 종류"):
        resolve_source_name("없는종류", environ={})
    with pytest.raises(ValueError, match="데이터 종류"):
        register_source("x-src", object, kinds=["없는종류"])


def test_미등록_공급처는_명시_오류(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE_QUOTE", "없는공급처")
    with pytest.raises(ValueError, match="없는공급처"):
        create_source(kind="quote")
    # 다른 종류는 기본 naver 로 계속 만들 수 있다
    assert create_source(kind="daily").name == "naver"


@pytest.mark.parametrize("kind", EXPECTED_KINDS)
def test_등록하지_않은_toss는_종류마다_알_수_없는_공급처_오류(kind, monkeypatch):
    monkeypatch.setenv(env_var_for(kind), "toss")
    with pytest.raises(ValueError, match="알 수 없는 수집 공급처: 'toss'"):
        create_source(kind=kind)


def test_등록하지_않은_toss는_전역_설정과_명시_지정도_오류(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE", "toss")
    with pytest.raises(ValueError, match="toss"):
        create_source()
    for kind in GLOBAL_KINDS:
        with pytest.raises(ValueError, match="toss"):
            create_source(kind=kind)
    with pytest.raises(ValueError, match="toss"):
        create_source("toss", kind="daily")


def test_toss도_등록하면_쓸_수_있다(monkeypatch):
    sentinel = object()
    register_source("toss", lambda: sentinel)
    monkeypatch.setenv("DATA_SOURCE", "toss")
    assert create_source() is sentinel
    sources = create_sources_for_kinds(DATA_KINDS)
    assert {kind for kind, source in sources.items() if source is sentinel} == GLOBAL_KINDS


def test_종류_한정_등록():
    sentinel = object()
    register_source("quote-only-src", lambda: sentinel, kinds=["quote"])
    assert create_source(kind="quote", name="quote-only-src") is sentinel
    assert "quote-only-src" in available_sources("quote")
    assert "quote-only-src" not in available_sources("daily")
    with pytest.raises(ValueError):
        create_source(kind="daily", name="quote-only-src")


def test_같은_공급처는_인스턴스_공유():
    sources = create_sources_for_kinds(["universe", "daily", "quote", "news"])
    assert len({id(s) for s in sources.values()}) == 1
    assert sources["universe"].name == "naver"


def test_종류마다_다른_공급처면_인스턴스_분리(monkeypatch):
    a, b = object(), object()
    register_source("share-a-src", lambda: a)
    register_source("share-b-src", lambda: b)
    monkeypatch.setenv("DATA_SOURCE_DAILY", "share-a-src")
    monkeypatch.setenv("DATA_SOURCE_MINUTE", "share-b-src")
    sources = create_sources_for_kinds(["daily", "minute", "quote"])
    assert sources["daily"] is a
    assert sources["minute"] is b
    assert sources["quote"].name == "naver"


class _RecordingProvider:
    name = "recording"

    def __init__(self, tag):
        self.tag = tag
        self.calls = []

    def fetch_ranking(self, ranking, market, page):
        self.calls.append(("ranking", ranking, market, page))
        return self.tag

    def fetch_basic(self, code):
        self.calls.append(("basic", code))
        return self.tag

    def fetch_chart(self, chart_kind, code, start, end):
        self.calls.append(("chart", chart_kind, code, start, end))
        return self.tag

    def fetch_item(self, item, code):
        self.calls.append(("item", item, code))
        return self.tag


def test_judge_collector_종류별_위임():
    providers = {
        kind: _RecordingProvider(kind)
        for kind in ("ranking", "quote", "daily", "index_daily",
                     "flow", "financials", "news", "disclosure")
    }
    client = JudgeCollector(providers)
    assert client.fetch_ranking("quantTop", "KOSPI", 1) == "ranking"
    assert client.fetch_basic("005930") == "quote"
    assert client.fetch_chart("item", "005930", "20260101", "20261228") == "daily"
    assert client.fetch_chart("index", "KOSPI", "20260101", "20261228") == "index_daily"
    assert client.fetch_item("trend", "005930") == "flow"
    assert client.fetch_item("integration", "005930") == "financials"
    assert client.fetch_item("finance_annual", "005930") == "financials"
    assert client.fetch_item("finance_quarter", "005930") == "financials"
    assert client.fetch_item("news", "005930") == "news"
    assert client.fetch_item("disclosure", "005930") == "disclosure"
    with pytest.raises(ValueError, match="판정 입력 항목"):
        client.fetch_item("없는항목", "005930")


def test_create_judge_collector_설정_오류는_생성_시점(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE_NEWS", "toss")
    with pytest.raises(ValueError, match="toss"):
        create_judge_collector(10)
    monkeypatch.setenv("DATA_SOURCE_NEWS", "없는공급처")
    with pytest.raises(ValueError, match="없는공급처"):
        create_judge_collector(10)


def test_create_judge_collector_기본은_인스턴스_공유():
    client = create_judge_collector(10)
    assert len({id(s) for s in client.sources.values()}) == 1


def test_create_judge_collector는_DATA_SOURCE를_보지_않는다(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE", "없는공급처")
    client = create_judge_collector(10)
    assert {kind: source.name for kind, source in client.sources.items()} == dict.fromkeys(
        ("ranking", "quote", "daily", "index_daily",
         "flow", "financials", "news", "disclosure"), "naver",
    )


def test_create_judge_collector는_종류별_설정과_명시적_이름을_따른다(monkeypatch):
    by_env, by_name = _RecordingProvider("env"), _RecordingProvider("name")
    register_source("env-src", lambda: by_env)
    register_source("name-src", lambda: by_name)
    monkeypatch.setenv("DATA_SOURCE_DAILY", "env-src")
    monkeypatch.setenv("DATA_SOURCE_QUOTE", "env-src")
    client = create_judge_collector(10, names={"quote": "name-src"})
    assert client.fetch_chart("item", "005930", "20260101", "20261228") == "env"
    assert client.fetch_basic("005930") == "name"
    assert client.sources["index_daily"].name == "naver"
