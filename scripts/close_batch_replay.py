"""마감 배치의 시계를 고정하고 외부 응답을 녹화하거나 재생한다. compare_close_batch.py 가 쓴다.

실행 폴더에 sitecustomize.py 라는 이름으로 복사돼 PYTHONPATH 로 전달된다. 배치가 띄우는 모든 Python
프로세스가 시작할 때 저절로 읽으므로 제품 코드의 모듈 구조와 무관하게 동작한다.

고정하는 시각: datetime.now·today·utcnow, date.today, pandas Timestamp.now·today·utcnow, time.time·time_ns·monotonic.
고정하지 않는 시각: 파일 수정 시각, SQLite 의 CURRENT_TIMESTAMP, 인자 없는 time.localtime·strftime, pd.Timestamp("now").

재생 중에는 requests 와 yfinance 의 요청을 녹화 파일로만 답한다. 녹화에 없는 요청과 Python socket
접속은 예외를 던지고 주소를 COMPARE_UNRECORDED 파일에 남긴다. 제품 코드가 예외를 삼켜도 비교 명령이 이 파일을 보고
실패한다. curl 같은 Python 이 아닌 하위 프로세스와 python -I 의 요청은 막지 못하고 알아내지도 못한다.
"""
from __future__ import annotations

import base64
import datetime as datetime_module
import hashlib
import json
import os
import socket
import sys
import time
import types
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter

RECORDING = os.environ.get("COMPARE_RESPONSES", "")
RECORDING_MODE = os.environ.get("COMPARE_MODE") == "record"


class UnrecordedRequest(requests.ConnectionError):
    """녹화에 없는 요청."""


def _reject(address: str) -> UnrecordedRequest:
    with open(os.environ["COMPARE_UNRECORDED"], "a", encoding="utf-8") as log:
        log.write(address + "\n")
    return UnrecordedRequest(f"녹화에 없는 요청: {address}")


def _path(key: str) -> Path:
    return Path(RECORDING) / f"{hashlib.sha256(key.encode()).hexdigest()}.json"


def _load(key: str) -> dict | None:
    try:
        return json.loads(_path(key).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _save(key: str, entry: dict) -> None:
    path = _path(key)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{time.perf_counter_ns()}.tmp")
    temporary.write_text(json.dumps({"key": key, **entry}, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _is_final(entry: dict) -> bool:
    """제품이 다시 시도하지 않을 응답인지. 실패한 응답은 녹화 중에 다시 요청되면 새 응답으로 바꾼다."""
    return "error" not in entry and entry["status"] != 429 and entry["status"] < 500


def _install_http() -> None:
    original = HTTPAdapter.send

    def send(self, request, **kwargs):
        body = request.body or ""
        key = f"{request.method} {request.url} {body if isinstance(body, str) else body.decode('utf-8', 'replace')}".strip()
        entry = _load(key)
        if entry is None and not RECORDING_MODE:
            raise _reject(key)
        if RECORDING_MODE and (entry is None or not _is_final(entry)):
            try:
                live = original(self, request, **kwargs)
                # 요청 헤더와 쿠키는 저장하지 않는다
                entry = {
                    "status": live.status_code, "encoding": live.encoding,
                    "headers": {k: live.headers[k] for k in ("Content-Type", "Location") if k in live.headers},
                    "body": base64.b64encode(live.content).decode("ascii"),
                }
            except requests.RequestException as exc:
                entry = {"error": type(exc).__name__}
            _save(key, entry)
        if "error" in entry:
            raise getattr(requests.exceptions, entry["error"])(f"녹화된 실패: {key}", request=request)
        response = requests.Response()
        response.status_code, response.encoding = entry["status"], entry["encoding"]
        response.headers.update(entry["headers"])
        response._content = base64.b64decode(entry["body"])
        response.url, response.request = request.url, request
        return response

    HTTPAdapter.send = send


def _install_yfinance() -> None:
    def history_key(symbol: str, options: dict) -> str:
        return f"yfinance {symbol} history {json.dumps(options, sort_keys=True)}"

    if RECORDING_MODE:
        import yfinance

        original = yfinance.Ticker.history

        def record(self, **options):
            key = history_key(self.ticker, options)
            # 제품은 조회 실패를 넘기므로 여기서 녹화를 실패로 끝낸다
            try:
                frame = original(self, **options)
            except Exception as exc:
                raise _reject(key) from exc
            if frame.empty:
                raise _reject(key)
            _save(key, {
                "columns": {name: frame[name].tolist() for name in frame.columns},
                "index": [stamp.isoformat() for stamp in frame.index],
                "timezone": str(frame.index.tz),
            })
            return frame

        yfinance.Ticker.history = record
        return

    class Ticker:
        def __init__(self, symbol: str) -> None:
            self.ticker = symbol

        def history(self, **options) -> pd.DataFrame:
            key = history_key(self.ticker, options)
            entry = _load(key)
            if entry is None:
                raise _reject(key)
            index = pd.DatetimeIndex(pd.to_datetime(entry["index"], utc=True), name="Date")
            return pd.DataFrame(entry["columns"], index=index.tz_convert(entry["timezone"]))

        def __getattr__(self, name: str):
            raise _reject(f"yfinance {self.ticker} {name}")

    # curl_cffi 는 yfinance 가 쓰는 통신 라이브러리로, Python socket 을 거치지 않아 따로 막는다
    for name in ("yfinance", "curl_cffi", "curl_cffi.requests"):
        module = types.ModuleType(name)

        def missing(attribute: str, name: str = name):
            if attribute.startswith("__"):
                raise AttributeError(attribute)
            raise _reject(f"{name}.{attribute}")

        module.__getattr__ = missing
        sys.modules[name] = module
    sys.modules["yfinance"].Ticker = Ticker


def _block_sockets() -> None:
    original = socket.socket.connect

    def connect(self, address):
        if self.family == socket.AF_UNIX:
            return original(self, address)
        raise _reject(f"socket {address}")

    def connect_ex(self, address):
        raise _reject(f"socket {address}")

    def getaddrinfo(host, port, *args, **kwargs):
        raise _reject(f"{host}:{port}")

    socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = connect, connect_ex, getaddrinfo


def _install_clock(now: datetime_module.datetime) -> None:
    real_date, real_datetime = datetime_module.date, datetime_module.datetime
    stamp = now.timestamp()

    class SameAsReal(type):
        """고정한 클래스로 검사해도 원래 클래스의 객체를 같은 종류로 본다."""

        def __instancecheck__(cls, value):
            return isinstance(value, cls.real)

        def __subclasscheck__(cls, other):
            return issubclass(other, cls.real)

    # 만들어지는 객체는 모두 원래 클래스다. pandas, sqlite3, pydantic 이 다른 종류로 취급하지 않게 한다
    class date(real_date, metaclass=SameAsReal):
        real = real_date

        def __new__(cls, *args, **kwargs):
            return real_date.__new__(real_date if cls is date else cls, *args, **kwargs)

        @classmethod
        def today(cls):
            return real_datetime.fromtimestamp(stamp).date()

    class datetime(real_datetime, metaclass=SameAsReal):
        real = real_datetime

        def __new__(cls, *args, **kwargs):
            return real_datetime.__new__(real_datetime if cls is datetime else cls, *args, **kwargs)

        @classmethod
        def now(cls, tz=None):
            return real_datetime.fromtimestamp(stamp, tz)

        @classmethod
        def today(cls):
            return cls.now()

        @classmethod
        def utcnow(cls):
            return cls.now(datetime_module.timezone.utc).replace(tzinfo=None)

    datetime_module.date, datetime_module.datetime = date, datetime

    pd.Timestamp.now = classmethod(lambda cls, tz=None: cls(real_datetime.fromtimestamp(stamp, tz)))
    pd.Timestamp.today = classmethod(lambda cls, tz=None: cls.now(tz))
    pd.Timestamp.utcnow = classmethod(lambda cls: cls.now(datetime_module.timezone.utc))

    # 걸린 시간도 0 으로 고정한다. 표준 라이브러리의 제한 시간 계산은 이미 원래 함수를 가져간 뒤다
    time.time, time.time_ns, time.monotonic = lambda: stamp, lambda: int(stamp * 1e9), lambda: 0.0


def install() -> None:
    _install_yfinance()
    _install_http()
    if not RECORDING_MODE:
        _block_sockets()
    _install_clock(datetime_module.datetime.fromisoformat(os.environ["COMPARE_NOW"]))


if __name__ == "sitecustomize":
    try:
        install()
    except BaseException as exc:
        # Python 은 sitecustomize 의 예외를 무시하고 계속 실행한다. 그대로 두면 외부에 요청하게 되므로 끝낸다
        print(f"시계와 외부 응답을 고정하지 못했습니다: {exc!r}", file=sys.stderr, flush=True)
        os._exit(70)
