"""Muse 추천 이력의 보유 정보 정리. 기본 동작은 대상 위치와 건수 확인만 한다."""

import argparse
import sys
from contextlib import nullcontext
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.api.muse_results import _exclusive_write, _results_path  # noqa: E402
from core.store import Store  # noqa: E402
from core.store.files import dumps_json, read_bytes_file, write_bytes_atomic  # noqa: E402
from app.models.muse import MuseResultsFile
from app.public_text import forbidden

REPLACEMENTS = {
    "의견": None,
    "discussion.text": "발언 삭제됨",
    "reason": "선정 이유 삭제됨",
    "counter": "반대 근거 삭제됨",
    "market_summary": "시장 요약 삭제됨",
}


def clean(data: dict, show_text: bool = False) -> dict[str, int]:
    counts = dict.fromkeys([*REPLACEMENTS, "검토"], 0)

    def inspect_field(obj, key, path, code="-", category="검토"):
        value = obj[key] if isinstance(obj, list) else obj.get(key)
        if not value or not forbidden(value):
            return
        counts[category] += 1
        print(category, entry["generated_at"], code, f"history[{i}].{path}",
              repr(value) if show_text else "")
        if category in REPLACEMENTS:
            obj[key] = REPLACEMENTS[category]

    for i, entry in enumerate(data["history"]):
        inspect_field(entry, "market_summary", "market_summary", category="market_summary")
        for key in ("source", "schema_version"):
            inspect_field(entry, key, key)
        for j, turn in enumerate(entry.get("discussion", [])):
            prefix = f"discussion[{j}]"
            code = turn.get("code") or "-"
            inspect_field(turn, "text", f"{prefix}.text", code, "discussion.text")
            inspect_field(turn, "speaker", f"{prefix}.speaker", code)
        for j, pick in enumerate(entry["picks"]):
            prefix = f"picks[{j}]"
            code = pick["code"]
            for key in ("name", "stage"):
                inspect_field(pick, key, f"{prefix}.{key}", code)
            for k, _ in enumerate(pick.get("core_matches", [])):
                inspect_field(pick["core_matches"], k, f"{prefix}.core_matches[{k}]", code)
            for key in ("reason", "counter"):
                inspect_field(pick, key, f"{prefix}.{key}", code, key)
            for key in pick.get("group_conclusions") or {}:
                inspect_field(pick["group_conclusions"], key, f"{prefix}.group_conclusions.{key}", code, "의견")
            for group, members in (pick.get("votes_detail") or {}).items():
                for k, member in enumerate(members or []):
                    base = f"{prefix}.votes_detail.{group}[{k}]"
                    inspect_field(member, "name", f"{base}.name", code)
                    inspect_field(member, "reason", f"{base}.reason", code, "의견")
    return counts


def run(path: Path, apply: bool = False, show_text: bool = False) -> None:
    store = Store(path.parent)
    with _exclusive_write(path.parent) if apply else nullcontext():
        # 백업은 호환 파일 원본, 없으면 DB 문서의 직렬화본이다.
        original = read_bytes_file(path) if path.exists() else None
        data = store.read("muse_results", compat_path=path)
        if original is None:
            original = dumps_json(data, indent=2).encode("utf-8")
        # 기본값이나 시각 표기를 바꾸지 않도록 검증한 원본 dict를 사용한다.
        MuseResultsFile.model_validate(data)
        counts = clean(data, show_text)
        MuseResultsFile.model_validate(data)
        print("적용 대상" if apply else "dry-run", counts, "합계", sum(counts.values()))
        if not apply or not any(counts[key] for key in REPLACEMENTS):
            return
        backup_path = path.with_name(path.name + ".bak")
        write_bytes_atomic(backup_path, original, fsync=True, mode=0o600)
        print("백업", backup_path.name)
        store.write(
            "muse_results", data, compat_path=path, indent=2, fsync=True, tmp_style="mkstemp",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    parser.add_argument("--apply", action="store_true", help="백업 후 변경 사항 저장")
    parser.add_argument("--show-text", action="store_true", help="검출한 필드 원문도 출력")
    args = parser.parse_args()
    run(_results_path(), args.apply, args.show_text)
