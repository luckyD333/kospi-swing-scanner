from pathlib import Path

from app.services.signal_loader import SignalLoader

from tests.conftest import store_write


SAMPLE = {
    "schema_version": "1.0",
    "generated_at": "2026-05-03T18:16:11+09:00",
    "signals": [
        {
            "ticker": "000020",
            "name": None,
            "name_en": None,
            "strategy": {"id": "s", "label": "S"},
            "trade_plan": {"entry": 1, "stop": 1},
        }
    ],
}


def _loader(tmp_path: Path, payload: dict) -> SignalLoader:
    """API 와 같은 경로로 DB 에서 읽는다."""
    return SignalLoader(store_write(tmp_path, "signals", payload))


def test_loader_caches_by_ticker(tmp_path):
    loader = _loader(tmp_path, SAMPLE)
    loaded = loader.load()
    assert loaded.by_ticker["000020"]["ticker"] == "000020"


def test_loader_returns_cached_within_ttl(tmp_path):
    """TTL 내에는 동일 instance 반환 (저장 내용 변경 무시)."""
    loader = _loader(tmp_path, SAMPLE)
    first = loader.load()
    # 저장 내용을 바꿔도, TTL 내라 같은 캐시 반환
    store_write(tmp_path, "signals", {**SAMPLE, "extra": "x" * 1000})
    second = loader.load()
    assert second is first


def test_loader_reloads_after_ttl_expires(tmp_path, monkeypatch):
    """TTL 경과 시 저장소 재로드 → 새 instance."""
    import app.services.signal_loader as sl
    loader = _loader(tmp_path, SAMPLE)
    first = loader.load()
    # TTL 짧게 강제
    monkeypatch.setattr(sl, "_TTL_SECONDS", 0.0)
    store_write(tmp_path, "signals", {**SAMPLE, "extra": "x" * 1000})
    second = loader.load()
    assert second is not first
    assert "extra" in second.raw
