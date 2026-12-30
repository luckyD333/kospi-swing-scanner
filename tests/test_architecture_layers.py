"""아키텍처 계층 테스트: collector registry, store, engine 진입점."""
import pytest

from core.collector import available_sources, create_source, register_source
from core.store import JsonFileStore


def test_기본_소스는_naver():
    src = create_source()
    assert src.name == "naver"
    assert "naver" in available_sources()


def test_toss는_미구현_명시_오류():
    with pytest.raises(NotImplementedError):
        create_source("toss")


def test_알_수_없는_소스_오류():
    with pytest.raises(ValueError):
        create_source("없는소스")


def test_새_소스_등록_확장(tmp_path):
    sentinel = object()
    register_source("test-source", lambda: sentinel)
    assert create_source("test-source") is sentinel


def test_json_store_원자_쓰기_읽기(tmp_path):
    store = JsonFileStore(tmp_path / "sub" / "data.json")
    assert store.read(default={"없음": True}) == {"없음": True}
    store.write({"종목": ["005930"]})
    assert store.exists()
    assert store.read() == {"종목": ["005930"]}
    store.write({"종목": []})
    assert store.read() == {"종목": []}


def test_engine_진입점():
    from core.engine import change_reasons, input_hash, judge_compute, validate_judgment

    assert callable(judge_compute)
    assert callable(validate_judgment)
    assert callable(change_reasons)
    assert callable(input_hash)
