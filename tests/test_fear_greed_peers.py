"""core/fear_greed_peers.py — 다른 사이트 공포탐욕지수 수집 테스트 (네트워크 미사용)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from core import fear_greed_peers as peers

NOW = datetime(2026, 12, 29, 14, 0, tzinfo=timezone(timedelta(hours=9)))
FGSCORE = (
    "<h3>코스피</h3><span>자체 산출</span><p>기준 2026. 12. 29. · KST</p><p>최근 30일</p>"
    "<b>최저 26</b><b>최고 36</b><p>과거 관측값과 현재 점수 비교</p>"
    "<table><tr><th>현재</th><td>36</td><td>—</td><td>공포</td></tr></table>"
    "<h3>코스닥</h3><span>자체 산출</span><p>기준 2026. 12. 29. · KST</p>"
    "<table><tr><th>현재</th><td>49</td><td>—</td><td>중립</td></tr></table>"
    "<h3>미국 증시 · CNN</h3><span>제공사 지수</span><p>기준 2026. 12. 29. · KST</p>"
    "<table><tr><th>현재</th><td>52</td><td>—</td><td>중립</td></tr></table>"
)
PAGES = {
    "radar": (
        "<th>코스피 공포탐욕지수 (사이트 자체 산출)</th>"
        "<td>62점 · 탐욕 (2026.12.29 기준, 0=극단적 공포 · 100=극단적 탐욕)</td>"
    ),
    "fgscore": FGSCORE,
    "kospulse": (
        "<p>데이터 기준일 2026년 12월 28일 · 거래일마다 업데이트 · 최종 업데이트 <time>12월 29일 11:59</time></p>"
        "<h1>코스피 공포 탐욕 지수 59 · 탐욕… 12월 28일 4거래일째 탐욕</h1>"
    ),
    "10bagger": "<p>코스피 공포탐욕지수는 2026.12.28 장마감 기준 50.6점으로 &#39;중립&#39; 구간이에요.</p>",
    "fincheck": (
        "<p>2026-12-28 종가 기준 · 0 공포 ~ 100 탐욕</p><h2>국내 통합</h2>"
        "<svg><text>99</text></svg><b>46.6</b><span>중립</span><h2>코스피</h2><b>45.4</b>"
    ),
    "cnn": FGSCORE,
}
EXPECTED = {
    "radar": (62.0, "탐욕", "2026-12-29"),
    "fgscore": (36.0, "공포", "2026-12-29"),
    "kospulse": (59.0, "탐욕", "2026-12-28"),
    "10bagger": (50.6, "중립", "2026-12-28"),
    "fincheck": (46.6, "중립", "2026-12-28"),
    "cnn": (52.0, "중립", "2026-12-29"),
}


@pytest.mark.parametrize("source", peers.SOURCES, ids=lambda s: s.key)
def test_parse_peer_reads_score_label_and_date(source):
    item = peers.parse_peer(source, peers.page_text(PAGES[source.key]))

    assert item is not None
    assert (item["score"], item["label"], item["asof"]) == EXPECTED[source.key]


def test_parse_peer_rejects_changed_page_and_out_of_range_score():
    source = next(s for s in peers.SOURCES if s.key == "10bagger")

    assert peers.parse_peer(source, "점검 중입니다") is None
    assert peers.parse_peer(source, peers.page_text(PAGES["10bagger"].replace("50.6", "506"))) is None


def test_refresh_keeps_previous_value_on_failure_and_waits_an_hour(tmp_path, monkeypatch):
    by_url = {s.url: peers.page_text(PAGES[s.key]) for s in peers.SOURCES}
    calls: list[str] = []

    def fetch(url):
        calls.append(url)
        return by_url[url]

    monkeypatch.setattr(peers, "_fetch_text", fetch)
    assert peers.refresh_peers(tmp_path, NOW) is True
    assert len(calls) == 5  # fgscore 와 CNN 은 같은 페이지를 한 번만 받는다
    assert peers.refresh_peers(tmp_path, NOW + timedelta(minutes=30)) is False
    assert len(calls) == 5

    monkeypatch.setattr(peers, "_fetch_text", lambda _url: None)
    later = NOW + timedelta(hours=1)
    assert peers.refresh_peers(tmp_path, later) is True

    saved = json.loads((tmp_path / peers.PEERS_FILENAME).read_text(encoding="utf-8"))
    assert saved["checked_at"] == later.isoformat()
    assert {i["key"]: (i["score"], i["label"], i["asof"]) for i in saved["items"]} == EXPECTED
