import sqlite3
import sys
from pathlib import Path
from typing import Any
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.store import Store


def store_write(data_dir: Path, kind: str, payload: Any, key: str = "current") -> Path:
    """배치와 같은 저장 함수로 DB와 호환 파일에 함께 쓴다. API 는 DB 에서 읽는다."""
    return Store(data_dir).write(kind, payload, key, indent=None)


def store_damage(data_dir: Path, kind: str, payload_json: bytes | str, key: str = "current") -> None:
    """저장된 문서의 본문만 손상시킨다. 호환 파일이 손상됐을 때와 같은 응답인지 확인한다."""
    with sqlite3.connect(Store(data_dir).db_path) as conn:
        conn.execute(
            "UPDATE documents SET payload_json = ? WHERE kind = ? AND doc_key = ?",
            (payload_json, kind, key),
        )


def store_delete(data_dir: Path, kind: str, key: str = "current") -> None:
    """저장된 문서를 지운다. 배치가 아직 돌지 않은 상태와 같다."""
    Store(data_dir).compat_path(kind, key).unlink(missing_ok=True)
    with sqlite3.connect(Store(data_dir).db_path) as conn:
        conn.execute("DELETE FROM documents WHERE kind = ? AND doc_key = ?", (kind, key))


def store_payload(data_dir: Path, kind: str, key: str = "current") -> Any:
    """손상시킨 본문을 그대로 돌려준다(읽기가 저장된 값을 바꾸지 않는지 확인용)."""
    with sqlite3.connect(Store(data_dir).db_path) as conn:
        row = conn.execute(
            "SELECT payload_json FROM documents WHERE kind = ? AND doc_key = ?", (kind, key),
        ).fetchone()
    return None if row is None else row[0]


SAMPLE_SIGNALS = {
    "schema_version": "1.0",
    "generated_at": "2026-05-03T18:16:11.375020+09:00",
    "generated_at_display": "2026-05-03 18:16 KST",
    "market_indices": {
        "kospi": {
            "label": "코스피",
            "value_display": "6,598.87",
            "change_display": "-1.38%",
            "direction": "down",
        }
    },
    "filters": {
        "strategies": ["ALL", "STRATEGY SIX"],
        "timeframes": ["ALL", "1D"],
        "sort_options": ["score"],
    },
    "signals": [
        {
            "ticker": "006340",
            "name": "대원전선",
            "name_en": None,
            "strategy": {
                "id": "strategy_six_channel_grid",
                "label": "STRATEGY SIX",
                "category": "MOMENTUM",
                "timeframe": "1D",
                "description": None,
            },
            "trade_plan": {
                "entry": 15050,
                "stop": 14673,
                "target_1": 15501,
                "target_2": 15802,
                "rr_ratio": 2.0,
                "rr_band": "SWEET",
                "atr_14": 1173,
                "derived": {
                    "risk_per_share": 377,
                    "risk_pct": 2.5,
                    "reward_1_pct": 3.0,
                    "reward_2_pct": 5.0,
                },
            },
            "ranking": {"score": 1000.0, "rank": 1, "percentile": 97.5},
            "live_quote": {
                "current_price": 15050,
                "change_pct": 0.0,
                "volume": 0,
                "market_cap_krw": None,
            },
            "fundamentals": {
                "per": None,
                "pbr": None,
                "eps": None,
                "dividend_yield_pct": None,
                "high_52w": None,
                "low_52w": None,
            },
            "flow": {"foreign_ratio_pct": None, "institutional_net_krw": None},
            "external_links": {
                "naver_finance": "https://finance.naver.com/item/main.naver?code=006340"
            },
        }
    ],
    "stats": {"total_signals": 1, "by_strategy": {"STRATEGY SIX": 1}, "by_rr_band": {"SWEET": 1}},
}

SAMPLE_MARKET = {
    "schema_version": "1.0",
    "generated_at": "2026-05-03T18:29:41.187459+09:00",
    "source": {"collected_at": "2026-05-03T18:29:41.187459+09:00"},
    "market_indices": {
        "kospi": {"value": 6598.87, "change_pct": -1.38},
        "kosdaq": {"value": 1192.35, "change_pct": -2.29},
    },
    "tickers": {
        "006340": {
            "ticker": "006340",
            "name": "대원전선",
            "current_price": 17160,
            "change_pct": 15.42,
            "volume": 36582243,
            "market_cap_krw": 1344800000000,
            "fundamentals": {
                "per": 151.77,
                "high_52w": 18560,
                "low_52w": 3435,
            },
            "flow": {"foreign_ratio_pct": 5.51},
            "external_links": {
                "naver_finance": "https://finance.naver.com/item/main.naver?code=006340"
            },
            "rsi_by_tf": {"1D": 60.0, "1W": 55.0, "1h": 50.0},
        }
    },
}


@pytest.fixture
def signals_file(tmp_path: Path) -> Path:
    return store_write(tmp_path, "signals", SAMPLE_SIGNALS)


def _make_entry(strategy_id: str, label: str, timeframe: str, score: float, rsi_14: float) -> dict:
    return {
        "ticker": "006340",
        "name": "대원전선",
        "name_en": None,
        "strategy": {
            "id": strategy_id, "label": label, "category": "MOMENTUM",
            "timeframe": timeframe, "description": None,
        },
        "trade_plan": {
            "entry": 17160, "stop": 16700, "target_1": 17500, "target_2": 17800,
            "rr_ratio": 2.0, "rr_band": "SWEET", "atr_14": 200, "rsi_14": rsi_14,
            "derived": None,
        },
        "ranking": {"score": score, "rank": 1, "percentile": 95.0},
        "live_quote": {
            "current_price": 17160, "change_pct": 0.0, "volume": 0,
            "market_cap_krw": None,
        },
        "fundamentals": {"per": None, "pbr": None, "eps": None,
                         "dividend_yield_pct": None, "high_52w": None, "low_52w": None},
        "flow": {"foreign_ratio_pct": None, "institutional_net_krw": None},
        "external_links": {"naver_finance": None},
    }


SAMPLE_SIGNALS_MULTI_TF = {
    **SAMPLE_SIGNALS,
    "signals": [
        _make_entry("strategy_one_d_v2",   "STRATEGY ONE", "1D", 80.0, 65.5),
        _make_entry("strategy_one_1h_v2",  "STRATEGY ONE", "1h", 90.0, 72.3),
    ],
}


@pytest.fixture
def signals_multi_tf_file(tmp_path: Path) -> Path:
    return store_write(tmp_path, "signals", SAMPLE_SIGNALS_MULTI_TF)


SAMPLE_SIGNALS_WITH_ALL = {
    **SAMPLE_SIGNALS,
    "signals": [
        _make_entry("strategy_one_d_v2", "STRATEGY ONE", "1D", 80.0, 65.5),
        _make_entry("strategy_six_channel_grid",
                    "STRATEGY SIX", "1D", 70.0, 55.0),
        # 'all' 통합 entry (서버 dedup 결과)
        _make_entry("all", "ALL", "MULTI", 95.0, 60.0),
    ],
}


@pytest.fixture
def signals_with_all_file(tmp_path: Path) -> Path:
    return store_write(tmp_path, "signals", SAMPLE_SIGNALS_WITH_ALL)


@pytest.fixture
def market_file(tmp_path: Path) -> Path:
    return store_write(tmp_path, "market_snapshot", SAMPLE_MARKET)
