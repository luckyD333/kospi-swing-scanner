"""저장(store) 계층.

모듈 간 계약이 파일(JSON/parquet)이므로, 파일 접근을 이 계층으로 모아
원자 쓰기와 경로 규약을 한곳에서 관리한다. 기존 파일 형식은 바꾸지 않는다.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("SIGBORA_DATA_DIR", REPO_ROOT / "data"))
CACHE_DIR = Path(os.getenv("SIGBORA_CACHE_DIR", REPO_ROOT / ".cache"))


class JsonFileStore:
    """JSON 파일 1개를 원자적으로 읽고 쓰는 저장소."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def read(self, default: Any = None) -> Any:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return default

    def write(self, payload: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def exists(self) -> bool:
        return self.path.exists()


__all__ = ["CACHE_DIR", "DATA_DIR", "REPO_ROOT", "JsonFileStore"]
