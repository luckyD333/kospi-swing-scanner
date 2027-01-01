"""저장(store) 계층.

판정·신호·시장 snapshot·외부 수신·가상 계좌·계획 원장·보조 상태는 SQLite
(기본 ``data/sigbora.sqlite3``, ``SIGBORA_DB_PATH`` 로 지정)에 저장하고, 기존
JSON 호환 파일도 함께 생성한다. parquet·캐시·설정은 파일로 유지하되
``core.store.files`` 를 거친다. 저장 모드는 ``SIGBORA_STORE_MODE``
(file|dual|sqlite, 기본 sqlite)다. 이관·대조·복구는 ``scripts/migrate_store.py``.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import external, files, migration, paths, ticker_info, ticker_values
from .database import StoreError, connect, transaction
from .documents import (
    KINDS,
    Store,
    StoreMalformedError,
    StoreNotFoundError,
    compat_relpath,
    get_store,
)
from .files import (
    JsonFileStore,
    dumps_json,
    file_mtime,
    file_version,
    read_bytes_file,
    read_json_file,
    read_parquet_file,
    read_text_file,
    write_bytes_atomic,
    write_json_atomic,
    write_parquet_file,
    write_text_atomic,
)
from .paths import REPO_ROOT, cache_dir, data_dir, db_path, store_mode

# 기존 상수 계약(import 시점 환경변수). 새 코드는 data_dir()/cache_dir() 를 쓴다.
DATA_DIR = Path(os.getenv("SIGBORA_DATA_DIR", REPO_ROOT / "data"))
CACHE_DIR = Path(os.getenv("SIGBORA_CACHE_DIR", REPO_ROOT / ".cache"))

__all__ = [
    "CACHE_DIR",
    "DATA_DIR",
    "KINDS",
    "REPO_ROOT",
    "JsonFileStore",
    "Store",
    "StoreError",
    "StoreMalformedError",
    "StoreNotFoundError",
    "cache_dir",
    "external",
    "compat_relpath",
    "connect",
    "data_dir",
    "db_path",
    "dumps_json",
    "file_mtime",
    "file_version",
    "files",
    "get_store",
    "migration",
    "paths",
    "read_bytes_file",
    "read_json_file",
    "read_parquet_file",
    "read_text_file",
    "store_mode",
    "ticker_info",
    "ticker_values",
    "transaction",
    "write_bytes_atomic",
    "write_json_atomic",
    "write_parquet_file",
    "write_text_atomic",
]
