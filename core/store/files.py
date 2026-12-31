"""파일로 유지하는 저장 대상(parquet·캐시·설정·호환 JSON)의 접근 계층.

기존 파일 형식과 원자 쓰기 방식(임시 파일 + os.replace), mtime 기반 신선도 판단을
그대로 보존한다. 호출부는 직접 read_text/write_text/to_parquet 를 쓰지 않고
여기를 거친다.
"""
from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4


def read_text_file(path: str | Path, *, encoding: str = "utf-8") -> str:
    return Path(path).read_text(encoding=encoding)


def read_bytes_file(path: str | Path) -> bytes:
    return Path(path).read_bytes()


def read_json_file(path: str | Path) -> Any:
    """JSON 파일을 읽는다. 없음은 FileNotFoundError, 손상은 ValueError 그대로 전파한다."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def file_version(path: str | Path) -> tuple[int, int, int, int] | None:
    """파일이 바뀌면 달라지는 (ino, size, mtime_ns, ctime_ns). 없으면 None."""
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def file_mtime(path: str | Path) -> float:
    return Path(path).stat().st_mtime


def write_text_atomic(
    path: str | Path,
    text: str,
    *,
    encoding: str = "utf-8",
    fsync: bool = False,
    tmp_style: str = "pid",
) -> Path:
    """임시 파일에 쓴 뒤 교체한다. 실패하면 기존 파일을 그대로 둔다.

    tmp_style="pid" 는 ``.<이름>.tmp.<pid>`` (mkstemp 의 0600 권한을 피한다),
    "mkstemp" 는 ``.<stem>.<무작위>.tmp`` 다. 기존 두 원자 쓰기 구현의 차이를 보존한다.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if tmp_style == "mkstemp":
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.stem}.", suffix=".tmp")
        temporary = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding=encoding) as tmp:
                tmp.write(text)
                tmp.flush()
                if fsync:
                    os.fsync(tmp.fileno())
            os.replace(temporary, target)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        return target
    temporary = target.with_name(f".{target.name}.tmp.{os.getpid()}.{uuid4().hex[:8]}")
    try:
        temporary.write_text(text, encoding=encoding)
        if fsync:
            with open(temporary, "rb+") as tmp:
                os.fsync(tmp.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def write_bytes_atomic(
    path: str | Path, body: bytes, *, fsync: bool = False, mode: int | None = None,
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp.{os.getpid()}.{uuid4().hex[:8]}")
    try:
        temporary.write_bytes(body)
        if mode is not None:
            temporary.chmod(mode)
        if fsync:
            with open(temporary, "rb+") as tmp:
                os.fsync(tmp.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def dumps_json(
    payload: Any,
    *,
    indent: int | None = 2,
    allow_nan: bool = True,
    default: Callable[[Any], Any] | None = None,
) -> str:
    """기존 파일 표기 유지: indent=None 이면 구분자 없는 compact 표기다."""
    if indent is None:
        return json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), allow_nan=allow_nan, default=default,
        )
    return json.dumps(payload, ensure_ascii=False, indent=indent, allow_nan=allow_nan, default=default)


def write_json_atomic(
    path: str | Path,
    payload: Any,
    *,
    indent: int | None = 2,
    fsync: bool = False,
    allow_nan: bool = True,
    default: Callable[[Any], Any] | None = None,
    tmp_style: str = "pid",
) -> Path:
    text = dumps_json(payload, indent=indent, allow_nan=allow_nan, default=default)
    return write_text_atomic(path, text, fsync=fsync, tmp_style=tmp_style)


class JsonFileStore:
    """JSON 파일 1개를 원자적으로 읽고 쓰는 저장소 (기존 계약 유지)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def read(self, default: Any = None) -> Any:
        try:
            return read_json_file(self.path)
        except (FileNotFoundError, json.JSONDecodeError):
            return default

    def write(self, payload: Any) -> None:
        # 기존 표기(json.dump 기본 구분자)를 유지한다.
        text = json.dumps(payload, ensure_ascii=False)
        write_text_atomic(self.path, text, tmp_style="mkstemp")

    def exists(self) -> bool:
        return self.path.exists()


def read_parquet_file(path: str | Path, **kwargs: Any):
    """parquet 캐시 읽기. pandas 는 호출 시점에만 import 한다."""
    import pandas as pd

    return pd.read_parquet(Path(path), **kwargs)


def write_parquet_file(frame: Any, path: str | Path) -> Path:
    """parquet 캐시를 원자적으로 교체한다. mtime 은 저장 시각으로 갱신된다."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp.{os.getpid()}.{uuid4().hex[:8]}.parquet")
    try:
        frame.to_parquet(temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
