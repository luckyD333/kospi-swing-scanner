"""외부 서비스를 등록하고 토큰을 발급한다. 같은 이름이면 토큰을 새 것으로 바꾼다.

사용:
    python scripts/register_external_service.py <이름>

토큰 원문은 표준 출력에 한 번만 나오고 DB 에는 해시만 남는다. signal-api 재시작은 필요 없다.
DB 는 signal-api 와 같이 SIGBORA_DB_PATH, 없으면 SIGNAL_API_DATA_DIR(기본 data)에서 찾는다.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.store import REPO_ROOT, StoreError
from core.store.external import ExternalStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="외부 서비스 등록과 토큰 교체")
    parser.add_argument("name", help="서비스 이름")
    name = parser.parse_args(argv).name.strip()
    if not name:
        parser.error("서비스 이름이 비어 있습니다")

    store = ExternalStore(os.getenv("SIGNAL_API_DATA_DIR", REPO_ROOT / "data"))
    print(f"DB: {store.db_path.resolve()}", file=sys.stderr)
    try:
        token = store.register_service(name)
    except StoreError as exc:
        print(f"등록하지 못했습니다: {exc}", file=sys.stderr)
        return 1
    print(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
