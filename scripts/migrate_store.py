"""기존 파일 ↔ SQLite 이관·대조·복구 명령.

사용:
    python scripts/migrate_store.py import [--group snapshots|judgments|accounts|all]
    python scripts/migrate_store.py verify [--group ...]
    python scripts/migrate_store.py export [--group ...]   # DB → 호환 파일 (롤백 전 동기화)

옵션: --data-dir (기본 data), --db-path (기본 SIGBORA_DB_PATH 또는 <data-dir>/sigbora.sqlite3)
이관은 반복 실행해도 중복이 생기지 않고, 기존 파일·DB는 지우지 않는다.
verify 는 파일과 DB가 어긋나면 종료 코드 1 을 돌려준다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.store import Store
from core.store.migration import GROUPS, export_files, import_files, verify


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="파일 ↔ SQLite 저장 이관·대조·복구")
    parser.add_argument("command", choices=["import", "verify", "export"])
    parser.add_argument("--group", choices=sorted(GROUPS), default="all")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--db-path", type=Path, default=None)
    args = parser.parse_args(argv)

    store = Store(args.data_dir, db_path=args.db_path)
    if args.command == "import":
        result = import_files(store, args.group)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["errors"] else 0
    if args.command == "export":
        print(json.dumps(export_files(store, args.group), ensure_ascii=False, indent=2))
        return 0
    result = verify(store, args.group)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["mismatches"] else 0


if __name__ == "__main__":
    sys.exit(main())
