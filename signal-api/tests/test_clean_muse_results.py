import json

import pytest
from clean_muse_results import clean, run


def test_clean_history(tmp_path, capsys):
    path = tmp_path / "muse_results.json"
    timestamp = "2026-12-28T15:40:00+09:00"
    pick = {
        "rank": 1, "code": "005930", "name": "삼성전자",
        "reason": "거래량 1.5배. 보유 종목입니다. 수급 개선.",
        "counter": "보유 유지 권고! 과열.",
        "expert1_votes": 1, "expert2_votes": {"short": 0},
        "judges24": {"buy": 1, "neutral": 0, "sell": 0, "hold": 1},
        "votes_detail": {
            "expert1": [{"name": "가", "stance": "for", "reason": "평단 500원"}],
            "masters": [{"name": "나", "style": "short", "stance": "hold", "reason": "보유 유지"}],
            "judges24": [{"name": "다", "stance": "hold", "reason": "이미 보유 중"},
                         {"name": "라", "stance": "buy", "reason": "추세 양호"}],
        },
    }
    past = {"rank": 1, "code": "000660", "name": "이전", "reason": "보유종목", "counter": "평단 이하"}
    data = {"history": [{"generated_at": timestamp, "received_at": timestamp, "picks": [p]}
                        for p in [pick, past]]}
    original = json.dumps(data, ensure_ascii=False).encode()
    path.write_bytes(original)
    run(path)
    assert "합계 7" in capsys.readouterr().out
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
    run(path, apply=True)
    backup, = tmp_path.glob("*.bak")
    assert backup.read_bytes() == original
    assert backup.stat().st_mode & 0o077 == 0
    result = path.read_text()
    assert "평단" not in result and "보유" not in result
    # 변경을 허용한 텍스트 외에는 투표 종류와 집계를 포함해 파일 전체가 동일해야 한다.
    for group in pick["votes_detail"].values():
        group[0]["reason"] = None
    pick.update(reason="선정 이유 삭제됨", counter="반대 근거 삭제됨")
    past.update(reason="선정 이유 삭제됨", counter="반대 근거 삭제됨")
    assert json.loads(result) == data
    run(path, apply=True)
    assert list(tmp_path.glob("*.bak")) == [backup]


@pytest.mark.parametrize("phrase", [
    "평균단가", "평균 단가", "평균매입단가", "매입단가", "매수단가", "매입가",
    "들고 있는 종목", "이미 매수한 종목", "계좌 수익률", "홀딩 유지", "평균 매수가",
])
def test_replace_entire_field(phrase):
    value = f"기준. {phrase}. 12345원."
    pick = {"code": "005930", "reason": value, "counter": value}
    entry = {"generated_at": "시각", "market_summary": value, "picks": [pick]}
    counts = clean({"history": [entry]})
    for key in ("market_summary", "reason", "counter"):
        assert counts[key] == 1
        assert (entry if key == "market_summary" else pick)[key].endswith("삭제됨")


def test_review_locations(tmp_path, capsys):
    path = tmp_path / "muse_results.json"
    timestamp = "2026-12-28T15:40:00+09:00"
    pick = {
        "rank": 1, "code": "005930", "name": "삼성전자", "reason": "추세 양호",
        "stage": "보유 중", "core_matches": ["추세", "평단 이상"],
        "votes_detail": {"expert1": [{"name": "내 계좌", "stance": "for"}]},
    }
    entry = {"generated_at": timestamp, "received_at": timestamp, "picks": [pick],
             "market_summary": "보유 종목. 12345원."}
    path.write_text(json.dumps({"history": [entry]}))
    run(path)
    output = capsys.readouterr().out
    assert "합계 4" in output
    assert f"{timestamp} - history[0].market_summary" in output
    for field in ("stage", "core_matches[1]", "votes_detail.expert1[0].name"):
        assert f"{timestamp} 005930 history[0].picks[0].{field}" in output
    run(path, show_text=True)
    visible = capsys.readouterr().out
    for text in ("보유 중", "평단 이상", "내 계좌", "12345원"):
        assert text not in output and text in visible
    run(path, apply=True)
    entry["market_summary"] = "시장 요약 삭제됨"
    assert json.loads(path.read_text()) == {"history": [entry]}
    run(path, apply=True)
    assert len(list(tmp_path.glob("*.bak"))) == 1


@pytest.mark.parametrize("optional_code", [{}, {"code": None}])
def test_discussion_fields(optional_code, capsys):
    turns = [
        {"speaker": "내 계좌", "code": "000660", "text": "평단 12345원. 추세 양호."},
        {"speaker": "의장", "text": "보유 중", **optional_code},
        {"speaker": "전문가", "text": "거래량 증가"},
    ]
    data = {"history": [{"generated_at": "시각", "picks": [], "discussion": turns}]}
    counts = clean(data)
    output = capsys.readouterr().out
    assert counts["discussion.text"] == 2 and counts["검토"] == 1
    assert "discussion.text 시각 000660 history[0].discussion[0].text" in output
    assert "검토 시각 000660 history[0].discussion[0].speaker" in output
    assert "discussion.text 시각 - history[0].discussion[1].text" in output
    assert "내 계좌" not in output and "12345원" not in output
    assert turns[0]["speaker"] == "내 계좌"
    assert [turn["text"] for turn in turns] == ["발언 삭제됨", "발언 삭제됨", "거래량 증가"]
    assert clean(data)["discussion.text"] == 0


def test_market_ratio():
    pick = {"code": "005930", "reason": "외국인 보유율 상승"}
    clean({"history": [{"generated_at": "시각", "picks": [pick]}]})
    assert pick["reason"] == "외국인 보유율 상승"
