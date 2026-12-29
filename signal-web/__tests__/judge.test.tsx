import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import JudgePage from '@/app/judge/page';
import JudgeList from '@/components/JudgeList';
import { formatChange, formatKST, formatPrice, isStale } from '@/lib/judge';
import type { MusePick, MuseResultsResponse } from '@/types/muse-results';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const generated_at = '2026-12-28T15:40:00+09:00';
const now = Date.parse(generated_at);
const pick: MusePick = {
  rank: 1, code: '005930', name: '삼성전자', price: 100000, pct_change: 1.2,
  score: 82.5, stage: '매수', core_matches: ['추세+수급'], filter_passed: true,
  win_prob: 57.1, expert1_votes: 5, expert2_votes: { short: 3, mid: 0, long: null },
  judges24: { buy: 15, neutral: 5, sell: 2, hold: 2 },
  entry: 99000, stop: 95000, target: 108000, reason: '거래량을 동반한 돌파', counter: '단기 과열',
};
const latest = {
  generated_at, received_at: generated_at, market_summary: '코스피 강보합',
  source: 'muse', schema_version: '1.0', picks: [pick],
};
const data: MuseResultsResponse = { status: 'ok', latest, history: [latest] };

describe('추천 표시 헬퍼', () => {
  it('장중에는 정확히 2시간까지 최신이다', () => {
    const intraday = '2026-12-28T10:45:00+09:00';
    const time = Date.parse(intraday);
    expect(isStale(intraday, time + 7200000)).toBe(false);
    expect(isStale(intraday, time + 7200001)).toBe(true);
  });

  it.each([
    ['당일 저녁', '2026-12-28T23:00:00+09:00', false],
    ['다음 날 첫 전송 전', '2026-12-29T09:59:00+09:00', false],
    ['다음 날 첫 전송 누락', '2026-12-29T10:00:00+09:00', true],
  ])('마감 후 확정본: %s', (_, at, expected) => {
    expect(isStale(generated_at, Date.parse(at))).toBe(expected);
  });

  it('금요일 확정본은 주말과 월요일 개장 전까지 최신이다', () => {
    const friday = '2026-12-18T15:40:00+09:00';
    expect(isStale(friday, Date.parse('2026-12-20T12:00:00+09:00'))).toBe(false);
    expect(isStale(friday, Date.parse('2026-12-21T08:00:00+09:00'))).toBe(false);
    expect(isStale(friday, Date.parse('2026-12-21T10:00:00+09:00'))).toBe(true);
  });

  it.each(['', 'invalid'])('해석할 수 없는 생성 시각 "%s"은 오래된 추천으로 처리한다', value => {
    expect(isStale(value, now)).toBe(true);
  });

  it('UTC 날짜 경계와 offset 없는 KST를 처리한다', () => {
    expect(formatKST('2026-12-27T15:00:00Z')).toBe('2026-12-28 00:00:00 KST');
    expect(formatKST('2026-12-28T15:40:00')).toBe(formatKST(generated_at));
    expect(formatKST('')).toBe('—');
  });

  it('가격과 등락률의 부호 및 결측값을 표시한다', () => {
    expect(formatPrice(99000)).toBe('99,000원');
    expect(formatPrice(null)).toBe('—');
    expect([1.2, -2, 0, null].map(formatChange)).toEqual(['+1.20%', '-2.00%', '0.00%', '—']);
  });
});

describe('AI 추천', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('순위대로 근거, 필터, 투표, 가격을 표시한다', () => {
    const second = { ...pick, name: '두번째', code: '000660', rank: 2, pct_change: -1, filter_passed: false };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [second, pick] },
    }} />);
    expect(html).toContain('AI 추천 2종목');
    expect(html.indexOf('삼성전자')).toBeLessThan(html.indexOf('두번째'));
    for (const text of [
      '삼성전자', '코스피 강보합', '거래량을 동반한 돌파', '단기 과열', '추세+수급',
      '50% 필터 통과', '50% 필터 미통과', '57.1%', '전문가 판정1　5/6',
      '단기 3/4 · 중기 0/4 · 장기 —/4', '매수 15 · 중립 5 · 매도 2 · 유보 2',
      '99,000원', '95,000원', '108,000원', 'var(--gain)', 'var(--loss)',
    ]) expect(html).toContain(text);
    expect(html).not.toContain('오래된 추천');
    expect(html).not.toContain('지난 추천');
  });

  it('nullable 필드가 모두 null이어도 종목과 결측값을 표시한다', () => {
    const sparse: MusePick = {
      rank: 1, code: pick.code, name: pick.name, reason: '', counter: '', core_matches: [],
      price: null, pct_change: null, score: null, stage: null, filter_passed: null,
      win_prob: null, expert1_votes: null, expert2_votes: null, judges24: null,
      entry: null, stop: null, target: null,
    };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [sparse] },
    }} />);
    for (const text of ['삼성전자', '점수 — · 단계 —', '추정 승률 —', '진입 —', '손절 —', '목표 —']) {
      expect(html).toContain(text);
    }
    expect(html).not.toMatch(/null|undefined|NaN|50% 필터|판정단|거장/);
  });

  it('점수와 승률을 소수 첫째 자리로 반올림한다', () => {
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [{ ...pick, score: 82.567, win_prob: 57.123 }] },
    }} />);
    expect(html).toContain('점수 82.6 ·');
    expect(html).toContain('추정 승률 57.1%');
  });

  it('부가 정보가 없으면 생략하고 오래된 추천을 경고한다', () => {
    const sparse = { ...pick, expert2_votes: null, judges24: null, filter_passed: null, price: null };
    const html = renderToStaticMarkup(<JudgeList now={Date.parse('2026-12-29T11:00:00+09:00')} data={{
      ...data, latest: { ...latest, picks: [sparse] },
    }} />);
    expect(html).toContain('오래된 추천');
    expect(html).not.toMatch(/null|undefined|50% 필터|판정단/);
  });

  it('빈 응답과 빈 종목 목록을 안내한다', () => {
    expect(renderToStaticMarkup(<JudgeList now={now} data={{
      status: 'empty', latest: null, history: [],
    }} />)).toContain('아직 추천이 없습니다');
    expect(renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [] },
    }} />)).toContain('아직 추천이 없습니다');
  });

  it('이력에서 최신본 및 같은 생성 시각을 제외한다', () => {
    const past = { ...latest, generated_at: '2026-12-27T10:00:00+09:00',
      picks: [{ rank: 1, name: '이전종목', code: '111111', price: null }] };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, history: [latest, past, past],
    }} />);
    expect(html.match(/<details/g)).toHaveLength(1);
    expect(html).toContain('2026-12-27 10:00:00 KST');
    expect(html).toContain('이전종목');
  });

  it('KST와 UTC로 표기한 같은 시각은 최신본과 이력 모두에서 중복 제거한다', () => {
    const past = { ...latest, generated_at: '2026-12-27T15:40:00+09:00' };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, history: [
        { ...latest, generated_at: '2026-12-28T06:40:00Z' },
        past, { ...past, generated_at: '2026-12-27T06:40:00Z' },
      ],
    }} />);
    expect(html.match(/<details/g)).toHaveLength(1);
    expect(html).toContain('2026-12-27 15:40:00 KST');
  });

  it.each(['503', '연결 실패'])('%s에도 내비게이션과 오류 안내를 제공한다', async (error) => {
    const fetchMock = vi.fn();
    if (error === '503') fetchMock.mockResolvedValue(new Response(null, { status: 503 }));
    else fetchMock.mockRejectedValue(new Error(error));
    vi.stubGlobal('fetch', fetchMock);
    const html = renderToStaticMarkup(await JudgePage());
    expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/api\/muse-results$/), { cache: 'no-store' });
    expect(html).toContain('불러오지 못했습니다');
    expect(html).toContain('href="/"');
    expect(html).toMatch(/<\/nav><nav [^>]*><a href="\/judge"[^>]*>AI 추천<\/a>/);
  });
});
