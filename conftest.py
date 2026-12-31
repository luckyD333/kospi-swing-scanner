"""conftest.py — 테스트가 실제 data/ 와 .cache/ 를 바꾸면 실패로 알린다.

루트 테스트와 signal-api 테스트(signal-api/pytest.ini 의 --confcutdir)에 함께 적용된다.
"""
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
# signal-api 는 기본 데이터 경로가 상대 경로 data/ 라서 signal-api/data 도 확인한다.
WATCHED = (ROOT / "data", ROOT / ".cache", ROOT / "signal-api" / "data")


def _snapshot() -> dict[str, tuple[int, int, int]]:
    """폴더와 파일마다 (수정 시각, 크기, inode). 없는 폴더는 결과에 없다."""
    paths = [
        path
        for root in WATCHED
        for folder, _, files in os.walk(root)
        for path in (folder, *(os.path.join(folder, name) for name in files))
    ]
    stats = {os.path.relpath(path, ROOT): os.lstat(path) for path in paths}
    return {path: (s.st_mtime_ns, s.st_size, s.st_ino) for path, s in stats.items()}


# 테스트 수집(import) 중에 쓴 것도 찾도록 수집 전에 첫 기록을 남긴다.
_last = _snapshot()


@pytest.fixture(scope="module", autouse=True)
def _data_folders_unchanged(request):
    """테스트 파일 하나가 끝날 때마다 비교한다. 하위 프로세스가 쓴 것도 찾는다."""
    global _last
    yield
    before, _last = _last, _snapshot()
    changed = sorted(path for path in before.keys() | _last.keys() if before.get(path) != _last.get(path))
    if changed:
        pytest.fail(
            f"{request.node.nodeid} 실행 중에 실제 데이터 폴더가 바뀌었습니다: {', '.join(changed[:10])}"
            f" (모두 {len(changed)}개). 테스트는 tmp_path 에 써야 합니다."
            " 테스트를 실행하는 동안 수집 배치가 돌았다면 배치가 끝난 뒤 다시 실행하세요.",
            pytrace=False,
        )
