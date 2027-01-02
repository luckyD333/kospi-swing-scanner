#!/usr/bin/env python3
"""send.py 종목별 분석 검증·전송 단위 테스트. 네트워크를 쓰지 않는다."""
import copy
import unittest
from datetime import datetime, timezone
from unittest import mock

import send

NOW = datetime(2027, 1, 1, 7, 0, tzinfo=timezone.utc)


def valid_payload():
    return {
        "generated_at": "2027-01-01T15:40:00+09:00",
        "summary": "종합 판단",
        "risks": "위험요인",
        "agreement": "공통 의견",
        "disagreement": "이견",
        "masters": [{"name": f"거장{i}", "verdict": "관망", "reason": "근거"}
                    for i in range(12)],
        "experts": [{"name": f"전문가{i}", "verdict": "확인 불가", "reason": "자료 부족"}
                    for i in range(12)],
        "evidence": [{
            "kind": "news",
            "title": "기사 제목",
            "url": "https://example.org/news/123",
            "published_at": "2027-01-01T14:00:00+09:00",
            "source": "언론사",
            "section": "첫 문단",
            "clause": "짧은 발췌",
            "impact": "별도 해석",
        }],
    }


class ValidateAnalysisTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(send.validate_analysis("005930", valid_payload(), now=NOW), [])

    def test_rejects_bad_code_count_duplicate_and_future(self):
        payload = valid_payload()
        payload["generated_at"] = "2027-01-02T15:40:00+09:00"
        payload["masters"] = payload["masters"][:11]
        payload["experts"][0]["name"] = payload["experts"][1]["name"]
        problems = send.validate_analysis("5930", payload, now=NOW)
        self.assertTrue(any("6자리" in p for p in problems))
        self.assertTrue(any("미래" in p for p in problems))
        self.assertTrue(any("정확히 12개" in p for p in problems))
        self.assertTrue(any("중복" in p for p in problems))

    def test_rejects_raw_data_field_and_bad_evidence(self):
        payload = valid_payload()
        payload["quote"] = {"price": 1}
        payload["evidence"][0]["url"] = "http://example.org/news/123"
        problems = send.validate_analysis("005930", payload, now=NOW)
        self.assertTrue(any("추가 필드" in p for p in problems))
        self.assertTrue(any("HTTPS" in p for p in problems))


class SendAnalysisTest(unittest.TestCase):
    def test_201_success(self):
        with mock.patch.object(send.client, "request", return_value=(201, {"ok": True})) as req:
            self.assertEqual(send.send_analysis("005930", valid_payload()), 0)
        req.assert_called_once_with("POST", "/api/stocks/005930/analysis", valid_payload())

    def test_409_does_not_retry(self):
        with mock.patch.object(send.client, "request", return_value=(409, {"error": "stale"})) as req:
            self.assertEqual(send.send_analysis("005930", valid_payload()), 5)
        self.assertEqual(req.call_count, 1)

    def test_5xx_checks_stored_before_retry(self):
        payload = valid_payload()
        responses = [(500, "err"), (200, {"generated_at": payload["generated_at"]})]
        with mock.patch.object(send.client, "request", side_effect=responses) as req:
            self.assertEqual(send.send_analysis("005930", payload), 0)
        self.assertEqual(req.call_count, 2)
        self.assertEqual(req.call_args_list[1].args[0], "GET")

    def test_5xx_unstored_retries_same_body_with_evidence(self):
        payload = valid_payload()
        responses = [(0, "no_response"), (200, None), (201, {"ok": True})]
        with mock.patch.object(send.client, "request", side_effect=responses) as req:
            self.assertEqual(send.send_analysis("005930", copy.deepcopy(payload)), 0)
        self.assertEqual(req.call_count, 3)
        self.assertEqual(req.call_args_list[2].args[2]["evidence"], payload["evidence"])


if __name__ == "__main__":
    unittest.main()
