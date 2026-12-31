"""저장 경로 해석. 기존 CLI 옵션·전용 환경변수 우선순위는 호출부가 유지하고,
여기서는 데이터 디렉터리·캐시 디렉터리·SQLite DB 경로와 저장 모드만 정한다.

- 기본 DB: ``<data_dir>/sigbora.sqlite3`` (기본 data_dir 이면 ``data/sigbora.sqlite3``)
- ``SIGBORA_DB_PATH``: 배치와 API가 같은 DB를 쓰도록 고정하는 경로.
  데이터 디렉터리가 서로 다른 프로세스끼리는 이 값을 같은 절대 경로로 맞춰야 한다.
- ``SIGBORA_STORE_MODE``: ``file`` | ``dual`` | ``sqlite`` (기본 ``sqlite``)
  - file: 기존 파일만 읽고 쓴다 (롤백 상태).
  - dual: 파일 기준으로 읽고, 파일과 SQLite에 함께 쓴다 (전환 검증 상태).
  - sqlite: SQLite 기준으로 읽고, SQLite와 호환 파일에 함께 쓴다.
    호환 파일이 DB 기록 이후에 외부에서 바뀌었으면 그 파일을 읽어 DB에 다시 반영한다.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DB_FILENAME = "sigbora.sqlite3"
STORE_MODES = ("file", "dual", "sqlite")
DEFAULT_MODE = "sqlite"


def data_dir(explicit: str | Path | None = None) -> Path:
    """명시 인자 > SIGBORA_DATA_DIR > 저장소 data/."""
    if explicit is not None:
        return Path(explicit)
    return Path(os.getenv("SIGBORA_DATA_DIR") or REPO_ROOT / "data")


def cache_dir(explicit: str | Path | None = None) -> Path:
    """명시 인자 > SIGBORA_CACHE_DIR > 저장소 .cache/."""
    if explicit is not None:
        return Path(explicit)
    return Path(os.getenv("SIGBORA_CACHE_DIR") or REPO_ROOT / ".cache")


def db_path(explicit: str | Path | None = None, *, base_dir: str | Path | None = None) -> Path:
    """명시 인자 > SIGBORA_DB_PATH > <base_dir 또는 data_dir>/sigbora.sqlite3."""
    if explicit is not None:
        return Path(explicit)
    env = os.getenv("SIGBORA_DB_PATH")
    if env:
        return Path(env)
    return data_dir(base_dir) / DB_FILENAME


def store_mode(explicit: str | None = None) -> str:
    mode = (explicit or os.getenv("SIGBORA_STORE_MODE") or DEFAULT_MODE).strip().lower()
    if mode not in STORE_MODES:
        raise ValueError(f"알 수 없는 SIGBORA_STORE_MODE: {mode!r} (file|dual|sqlite 중 하나)")
    return mode
