// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import JudgePage from '@/app/judge/page';
import JudgeList, { PickReason, TechnicalLine } from '@/components/JudgeList';
import { MeetingSection } from '@/components/JudgeVotes';
import { formatChange, formatKST, formatPrice, isStale } from '@/lib/judge';
import type { DiscussionTurn, MusePick, MuseResultsResponse } from '@/types/muse-results';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const generated_at = '2026-12-28T15:40:00+09:00';
const now = Date.parse(generated_at);
const pick: MusePick = {
  rank: 1, code: '005930', name: '삼성전자', price: 100000, pct_change: 1.2,
  score: 82.5, stage: '매수', core_matches: ['추세+수급'], filter_passed: true,
  expert1_votes: 5, expert2_votes: { short: 3, mid: 0, long: null },
  judges24: { buy: 15, neutral: 5, sell: 2, hold: 2 },
  reason: '거래량을 동반한 돌파', counter: '단기 과열',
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
    expect(formatKST('2026-12-27T15:00:00Z')).toBe('2026-12-28 00:00 KST');
    expect(formatKST('2026-12-28T15:40:00')).toBe(formatKST(generated_at));
    expect(formatKST('')).toBe('—');
  });

  it('가격과 등락률의 부호 및 결측값을 표시한다', () => {
    expect(formatPrice(99000)).toBe('99,000원');
    expect(formatPrice(null)).toBe('—');
    expect([1.2, -2, 0, null].map(formatChange)).toEqual(['+1.20%', '-2.00%', '0.00%', '—']);
  });
});

describe('AI 분석', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('순위대로 근거, 필터, 투표, 매매 가격을 표시한다', () => {
    const second = { ...pick, name: '두번째', code: '000660', rank: 2, pct_change: -1, filter_passed: false };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [second, pick] },
    }} />);
    expect(html).toContain('AI 분석 2종목');
    expect(html.indexOf('삼성전자')).toBeLessThan(html.indexOf('두번째'));
    for (const text of [
      '삼성전자', '코스피 강보합', '거래량을 동반한 돌파', '단기 과열', '추세+수급',
      '필터 통과', '필터 미통과',
      '100,000원', 'var(--gain)', 'var(--loss)',
    ]) expect(html).toContain(text);
    expect(html).not.toContain('오래된 추천');
    expect(html).not.toContain('지난 추천');
  });

  function renderVotes(fields: Partial<MusePick>) {
    return renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [{ ...pick, ...fields }] },
    }} />);
  }

  it('상세가 없는 과거 집계에서 0표와 안건 아님을 구분한다', () => {
    const html = renderVotes({ expert1_votes: 0, expert2_votes: null, judges24: { buy: 0, neutral: 0, sell: 0, hold: 0 } });
    expect(html).not.toContain('전문가 판정1');
    expect(html).not.toContain('매수 의견 없음');
    expect(html).not.toContain('매수 0 · 중립 0');
    expect(html).toContain('전문가 회의');
    expect(html).not.toContain('찬성 0표');
    expect(html).toContain('회의 내용');
    const absent = renderVotes({ expert1_votes: null, expert2_votes: null, judges24: null });
    expect(absent).not.toContain('회의 내용');
    expect(absent).not.toContain('—/6');
  });

  it('찬성과 매수 칩만 먼저 보이고 상세에는 전원과 그룹별 분포를 담는다', () => {
    const styles = ['short', 'mid', 'long'] as const;
    const stances = ['buy', 'sell', 'neutral', 'hold'] as const;
    const reason = '긴근거'.repeat(160);
    const votes_detail: NonNullable<MusePick['votes_detail']> = {
      expert1: Array.from({ length: 6 }, (_, i) => ({
        name: '전문가' + i, stance: i ? 'against' : 'for', reason: i ? reason : '수급 개선',
      })),
      masters: Array.from({ length: 12 }, (_, i) => ({
        name: '거장' + i, style: styles[i % 3], stance: i < 3 ? 'for' : 'hold',
      })),
      judges24: Array.from({ length: 24 }, (_, i) => ({ name: '위원' + i, stance: stances[i % 4] })),
    };
    const [summary, details] = splitMeetings(renderVotes({ votes_detail, expert2_votes: { short: 3, mid: 1, long: 1 } }));
    expect(summary.match(/aria-label=/g)).toHaveLength(10);
    for (const label of ['전문가0 · 매수', '거장0', '거장1', '거장2', '위원0 · 매수']) {
      expect(summary).toContain('aria-label="' + label);
    }
    expect(summary).not.toMatch(/전문가1|거장3|위원1 ·/);
    expect(details).toContain('회의 내용');
    for (const group of [votes_detail.expert1, votes_detail.masters]) {
      for (const member of group ?? []) expect(details).toContain(member.name + '</strong>');
    }
    expect(details).toContain(reason);
    expect(details.match(/<ul/g)).toHaveLength(2);
    expect(details.match(/<li /g)).toHaveLength(18);
    expect(details.match(/ · 보유/g)).toHaveLength(9);
    expect(details).not.toMatch(/위원|유보/);
  });

  it('칩을 탭하거나 키보드로 포커스하면 근거를 보여주고 Escape로 닫는다', () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
    const container = document.body.appendChild(document.createElement('div'));
    const root = createRoot(container);
    const votes_detail: MusePick['votes_detail'] = { expert1: [
      { name: '김민준', stance: 'for', reason: '수급 개선'.repeat(100) },
      { name: '이서연', stance: 'for' },
    ] };
    try {
      act(() => root.render(<JudgeList now={now} data={{
        ...data, latest: { ...latest, picks: [{ ...pick, expert2_votes: null, votes_detail }] },
      }} />));
      const buttons = container.querySelectorAll('button');
      const tooltip = () => container.querySelector('[role="tooltip"]');
      const hover = Object.assign(new MouseEvent('pointerover', { bubbles: true }), { pointerType: 'mouse' });
      act(() => { buttons[0].dispatchEvent(hover); });
      expect(document.activeElement).toBe(document.body);
      const style = (tooltip() as HTMLElement).style;
      expect(style.maxHeight).toBeTruthy();
      expect(style.overflowY).toBe('auto');
      act(() => { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); });
      expect(tooltip()).toBeNull();
      act(() => buttons[0].click());
      expect(tooltip()?.textContent).toBe('김민준 · 매수 — ' + '수급 개선'.repeat(100));
      act(() => buttons[1].focus());
      expect(tooltip()?.textContent).toBe('이서연 · 매수');
      act(() => { buttons[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); });
      expect(tooltip()).toBeNull();
      // jsdom에는 native dialog의 열기·닫기와 Esc 기본 동작이 없다.
      const modal = container.querySelector('dialog')!;
      modal.showModal = () => { modal.open = true; modal.querySelector('button')!.focus(); };
      modal.close = () => { modal.open = false; modal.dispatchEvent(new Event('close')); };
      const trigger = buttons[2];
      for (const cancel of [true, false]) {
        act(() => trigger.click());
        expect(modal.open).toBe(true);
        act(() => {
          if (cancel) modal.dispatchEvent(new Event('cancel', { cancelable: true }));
          else modal.querySelector('button')!.click();
        });
        expect(modal.open).toBe(false);
        expect(document.activeElement).toBe(trigger);
      }
    } finally {
      act(() => root.unmount());
      container.remove();
    }
  });

  it('추천 종목 이름은 종목 상세로 연결한다', () => {
    expect(renderVotes({})).toMatch(/<a [^>]*href="\/signals\/005930"[^>]*>삼성전자<\/a>/);
  });

  function splitMeetings(html: string) {
    const dialogs = html.match(/<dialog[\s\S]*?<\/dialog>/g) ?? [];
    return [html.replace(/<dialog[\s\S]*?<\/dialog>/g, ''), dialogs.join('')];
  }

  function meeting(fields: Partial<MusePick>, discussion?: DiscussionTurn[]) {
    const container = document.createElement('div');
    container.innerHTML = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, discussion, picks: [{ ...pick, ...fields }] },
    }} />);
    return [...container.querySelectorAll('dialog[aria-label$="회의 내용"] section')].map(s => s.textContent!);
  }
  const votes_detail: MusePick['votes_detail'] = {
    masters: [{ name: '박거장', stance: 'for', style: 'short' }], judges24: [{ name: '최위원', stance: 'buy' }],
  };

  it('결론을 기본 노출하고 과거 관점을 전문가로 한 번만 옮긴다', () => {
    const names = ['시장 분석가', '뉴스 분석가', '여론 분석가', '리서치 매니저', '중립형', '트레이더'];
    const fields: Partial<MusePick> = {
      group_conclusions: { masters: '거장 의견', expert: '전문가 의견', judges: '과거 결론' },
      expert1_votes: 7,
      votes_detail: {
        expert1: [...Array.from({ length: 6 }, (_, i) => '분야' + i), '시장분석가', '신규 분야']
          .map(name => ({ name, stance: 'for' })),
        judges24: names.map(name => ({ name, stance: 'buy' })),
      },
    };
    const [summary, dialogs] = splitMeetings(renderVotes(fields));
    expect(summary).toMatch(/선정 이유[\s\S]*점수[\s\S]*거장 의견[\s\S]*전문가 의견/);
    expect(summary).not.toContain('찬성 7표');
    expect(renderVotes({ expert1_votes: 8 })).not.toContain('찬성 8표');
    expect(summary).not.toMatch(/과거 결론/);
    expect(dialogs).not.toMatch(/시장 분석가|판정단/);
    for (const name of ['시장분석가', '신규 분야', ...names.slice(1)]) {
      expect(meeting(fields)[1].split(name)).toHaveLength(2);
    }
    expect(meeting({ expert1_votes: null, votes_detail: { judges24: [{ name: '트레이더', stance: 'sell' }] } })).toHaveLength(1);
  });

  it('이동한 관점은 전문가 찬성 칩과 일부 명단 인원에서 제외하고 유보를 유지한다', () => {
    const fields: Partial<MusePick> = { expert1_votes: 0, votes_detail: {
      expert1: [{ name: '기존', stance: 'hold' }],
      judges24: ['트레이더', '시장 분석가', '뉴스 분석가', '여론 분석가', '중립형']
        .map((name, i) => ({ name, stance: i ? 'buy' : 'hold' })),
    } };
    const [summary] = splitMeetings(renderVotes(fields));
    expect(summary).not.toContain('찬성 0표');
    expect(summary).not.toContain('뉴스 분석가');
    expect(meeting(fields)[1]).toMatch(/일부 명단 기준.*기존 · 보유.*트레이더 · 유보 · 전문가 집계 제외.*뉴스 분석가 · 매수 · 전문가 집계 제외/);
    expect(meeting(fields)[1]).not.toMatch(/명단 \d/);
  });

  it('과거 확장 발언은 양쪽 대화에 전문가로 표시하고 안건이 없으면 회의를 숨긴다', () => {
    const discussion: DiscussionTurn[] = [
      { speaker: '시장분석가', role: '판정단', code: pick.code, stance: 'hold', text: '과거 의견' },
      { speaker: '의장', role: '의장', code: pick.code, stance: 'final', text: '마지막 판단' },
    ];
    expect(meeting({}, discussion)[1]).toContain('시장분석가 · 전문가 · 유보과거 의견');
    expect(meeting({ expert1_votes: null, group_conclusions: { expert: '잔여 결론' } }, discussion)).toHaveLength(1);
    const html = renderToStaticMarkup(<JudgeList now={now} data={{ ...data, latest: { ...latest, discussion } }} />);
    expect(html.match(/시장분석가 · 전문가/g)).toHaveLength(2);
    expect(splitMeetings(html)[0]).toMatch(/선정 이유[\s\S]*점수[\s\S]*거장 판정[\s\S]*전문가 회의[\s\S]*판정단 · 규칙 판정[\s\S]*마지막 판단/);
  });

  it("그룹별 결론과 과거 집계를 표시한다", () => {
    const groups = meeting({ group_conclusions: { expert: "추세 확인", masters: "관망", judges: "돌파 확인" } });
    ["관망", "추세 확인"].forEach((text, i) => expect(groups[i]).toContain(text));
    expect(renderVotes({ expert1_votes: 4 })).not.toContain("찬성 4표");
  });

  it('그룹 결론은 최종이라고 부르지 않고 그룹 이름을 붙인다', () => {
    const html = renderVotes({ group_conclusions: { expert: '추세 확인', masters: '관망' } });
    expect(html).toContain('거장 결론');
    expect(html).toContain('전문가 결론');
    expect(html).not.toContain('최종 회의 결론');
  });

  it('AI 판정을 의견보다 먼저 보여 주고 의견은 펼친 채로 둔다', () => {
    const html = renderVotes({ group_conclusions: { expert: '추세 확인', masters: '관망' } });
    const article = html.match(/<article[\s\S]*?<\/article>/)![0];
    expect(article.indexOf('신뢰도')).toBeGreaterThan(-1);
    expect(article.indexOf('신뢰도')).toBeLessThan(article.indexOf('거장 결론'));
    expect(article).toContain('전문가 결론');
    expect(article).not.toContain('<details');
  });

  it('현재가 바로 다음에 진입가, 손절가, 목표가와 신뢰도를 표시하고 그 뒤에 선정 이유를 둔다', () => {
    const llm = { '005930': { code: '005930', status: 'valid' as const, confidence: 70, price_confidence: null, price_source: 'final' as const, entry: 99000, stop: 95000, target: 108000,
      judged_at: null, expires_at: null } };
    const text = renderToStaticMarkup(<JudgeList now={now} data={data} llm={llm} />).match(/<article[\s\S]*?<\/article>/)![0].replace(/<[^>]+>/g, ' ');
    expect(text).toMatch(/\+[\d.]+%\s+진입가\s+99,000원\s+손절가\s+95,000원\s+목표가\s+108,000원\s+신뢰도[\s\S]*선정 이유/);
  });

  it('선정 이유와 반대 근거를 같은 이름표와 글자 모양으로 표시한다', () => {
    const box = document.createElement('div');
    box.innerHTML = renderVotes({});
    const items = [...box.querySelectorAll('article [data-reason]')];
    expect(items.map(item => item.querySelector('dt')!.textContent)).toEqual(['선정 이유', '반대 근거']);
    for (const tag of ['dt', 'dd']) {
      const [reason, counter] = items.map(item => item.querySelector(tag)!);
      expect(counter.getAttribute('style')).toBe(reason.getAttribute('style'));
      expect(counter.className).toBe(reason.className);
    }
    for (const item of items) expect(item.querySelector('dd')!.getAttribute('style')).toContain('white-space:pre-line');
  });

  it('선정 이유와 의견의 두 열은 목록에만 쓰고 종목 상세는 세로 순서를 유지한다', () => {
    expect(renderVotes({})).toMatch(/<dl[^>]*columns/);
    // 상세는 선정 근거·기술 줄·회의를 세로로 쌓는다. 회의 전체를 중복 렌더링하지 않는다.
    const detail = renderToStaticMarkup(<>
      <PickReason pick={pick} /><TechnicalLine pick={pick} />
      <MeetingSection pick={pick} />
    </>);
    expect(detail).not.toMatch(/columns/);
    expect(detail).toMatch(/선정 이유[\s\S]*반대 근거[\s\S]*AI 선정 점수 82\.5[\s\S]*필터 통과[\s\S]*추세\+수급[\s\S]*거장 판정[\s\S]*전문가 회의[\s\S]*판정단 · 규칙 판정/);
  });

  it('거장 회의와 규칙 집계를 분리한다', () => {
    const sections = meeting({ votes_detail });
    expect(sections).toHaveLength(2);
    expect(sections[0]).toMatch(/^거장 판정.*박거장/);
    expect(sections[0]).not.toMatch(/찬성 3\/8/);
    const [summary] = splitMeetings(renderVotes({ votes_detail }));
    expect(summary).toMatch(/판정단 · 규칙 판정.*최위원/);
    expect(summary).not.toContain('매수 15');
    expect(sections.join()).not.toMatch(/최종 추천 논의|최종 결론/);
  });

  it('판정단 명단에서 거장 이름과 별칭을 제외한다', () => {
    const groups = renderVotes({ votes_detail: { ...votes_detail, judges24: [
      { name: '박 거장', stance: 'buy' }, { name: '워렌 버핏', stance: 'buy' }, { name: '최위원', stance: 'buy' },
    ] } });
    expect(groups.split('판정단 · 규칙 판정')[1]).toContain('최위원');
    expect(groups.split('판정단 · 규칙 판정')[1]).not.toMatch(/박 거장|버핏/);
  });

  it('종목과 그룹별로 발언을 나누고 공통 결론은 전체 논의에만 둔다', () => {
    const discussion: DiscussionTurn[] = [
      { speaker: '의장', role: '의장', text: '시황 점검' },
      { speaker: '나', role: '판정단', code: pick.code, stance: 'buy', text: '첫 발언' },
      { speaker: '다', role: '거장', code: '000660', text: '다른 종목' },
      { speaker: '라', role: '거장', code: pick.code, stance: 'against', text: '둘째 발언' },
      { speaker: '의장', role: '의장', code: pick.code, stance: 'final', text: '종목 결론' },
      { speaker: '의장', role: '의장', stance: 'final', text: '전체 결론' },
    ];
    const [masters, expert] = meeting({ votes_detail }, discussion);
    expect(masters).toMatch(/라 · 거장 판정.*둘째 발언/);
    expect(masters).not.toContain('첫 발언');
    expect(meeting({ votes_detail }, discussion)).toHaveLength(2);
    expect(expert).not.toMatch(/첫 발언|둘째 발언/);
    expect([masters, expert].join()).not.toMatch(/시황 점검|다른 종목|종목 결론|전체 결론/);
    expect(meeting({}, discussion).join()).not.toContain('첫 발언');
    expect(meeting({}, discussion.slice(0, 4)).at(-1)).not.toContain('최종 결론');
    const fallback = meeting({ votes_detail }, [{ speaker: '박거장', role: '의장', code: pick.code, text: '추가 의견' }]);
    expect(fallback.map(t => t.includes('추가 의견'))).toEqual([true, false]);
  });

  it('일부 상세 명단으로 원본 집계를 덮어쓰지 않는다', () => {
    const votes_detail = { expert1: [{ name: '김민준', stance: 'for' as const }] };
    const html = renderVotes({ votes_detail });
    expect(html).not.toContain('매수 15');
    expect(html).toContain('>일부 명단 기준<');
    expect(html).toContain('전문가 회의');
  });

  it('안건이 아닌 그룹은 상세가 있어도 칩과 대화창에서 제외한다', () => {
    const votes_detail: MusePick['votes_detail'] = {
      expert1: [{ name: '김민준', stance: 'for' }],
      masters: [{ name: '박거장', stance: 'for', style: 'short' }],
      judges24: [{ name: '최위원', stance: 'buy' }],
    };
    for (const detail of [votes_detail, { expert1: [] }]) {
      const html = renderVotes({ expert1_votes: null, expert2_votes: null, judges24: null, votes_detail: detail });
      expect(html).not.toContain('회의 내용');
      expect(html).not.toMatch(/집계 없음|김민준|박거장|최위원|<dialog/);
    }
  });

  it('거장 분포는 0표 스타일을 포함하고 안건이 아닌 스타일은 제외한다', () => {
    const html = renderVotes({ votes_detail: { masters: [
      { name: '중기거장', style: 'mid', stance: 'against' },
      { name: '장기거장', style: 'long', stance: 'for' },
    ] } });
    expect(html).not.toContain('장기거장');
    expect(html).toContain('중기거장');
    expect(html).toContain('일부 명단 기준');
    expect(html).not.toContain('1/8명');
  });

  it('SFA반도체 카드와 상세에서 거장 중복을 제거하고 원본 집계는 유지한다', () => {
    const votes_detail: NonNullable<MusePick['votes_detail']> = {
      masters: Array.from({ length: 12 }, (_, i) => ({
        name: '위원' + i, style: (['short', 'mid', 'long'] as const)[i % 3], stance: i < 2 ? 'for' : 'hold',
      })),
      judges24: Array.from({ length: 24 }, (_, i) => ({
        name: '위원' + i, stance: i < 9 ? 'buy' : i < 17 ? 'neutral' : 'hold', reason: null,
      })),
    };
    const fields = { name: 'SFA반도체', judges24: { buy: 9, neutral: 8, sell: 0, hold: 7 },
      expert2_votes: { short: 1, mid: 1, long: 0 }, votes_detail };
    const [card, modal] = splitMeetings(renderVotes(fields));
    expect(card.match(/aria-label="위원/g)).toHaveLength(2);
    expect(card).not.toMatch(/전문가 판정1|거장 단기 1\/4/);
    for (const part of [card, modal]) {
      expect(part).toContain('AI가 각 투자자의 관점을 가정해 작성한 의견이며 실제 발언이 아닙니다');
    }
    expect(card).not.toContain('매수 9');
    expect(modal).not.toContain('판정단');
    expect(modal.match(/<li /g)).toHaveLength(12);
    expect(modal.split('</header>')[1].split('</dialog>')[0]).not.toMatch(/<p|평단/);
    const alone = renderVotes({ ...fields, expert2_votes: null });
    expect(alone).not.toContain('<li ');
    expect(alone).not.toContain('거장 판정');
    const zero = { buy: 0, neutral: 24, sell: 0, hold: 0 };
    const hmm = renderVotes({ ...fields, expert1_votes: null, judges24: zero,
      votes_detail: { masters: votes_detail.masters } }).split('<dialog')[0];
    expect(hmm).not.toContain('매수 의견 없음');
    expect(hmm).toContain('aria-label="위원0');
    const expert = renderVotes({ judges24: zero, expert1_votes: 1, expert2_votes: null,
      votes_detail: { expert1: [{ name: '전문가A', stance: 'for' }] } }).split('<dialog')[0];
    expect(expert).toContain('aria-label="전문가A');
    expect(expert).not.toContain('매수 의견 없음');
    expect(renderVotes({ judges24: zero })).not.toContain('매수 의견 없음');
    const wire = renderVotes({ ...fields, name: '대원전선', expert2_votes: { short: 0, mid: 0, long: 0 },
      votes_detail: { masters: votes_detail.masters!.map(m => ({ ...m, stance: 'hold' })),
        expert1: [{ name: '전문가', stance: 'hold' }] } });
    expect(wire.match(/ · 보유</g)).toHaveLength(13);
  });

  it('nullable 필드가 모두 null이어도 종목과 결측값을 표시한다', () => {
    const sparse: MusePick = {
      rank: 1, code: pick.code, name: pick.name, reason: '', counter: '', core_matches: [],
      price: null, pct_change: null, score: null, stage: null, filter_passed: null,
      expert1_votes: null, expert2_votes: null, judges24: null,
    };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [sparse] },
    }} />);
    for (const text of ['삼성전자', '점수 — · 단계 —', '판정 확인 불가']) {
      expect(html).toContain(text);
    }
    expect(html).not.toMatch(/null|undefined|NaN|필터 (통과|미통과)/);
  });

  it('점수를 소수 첫째 자리로 반올림하고 추천 원본의 승률은 표시하지 않는다', () => {
    const received = { ...pick, score: 82.567, win_prob: 57.123 };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [received] },
    }} />);
    expect(html).toContain('점수 82.6 ·');
    expect(html).not.toMatch(/추정 승률|57\.1/);
  });

  it('부가 정보가 없으면 생략하고 오래된 추천을 경고한다', () => {
    const sparse = { ...pick, expert2_votes: null, judges24: null, filter_passed: null, price: null };
    const html = renderToStaticMarkup(<JudgeList now={Date.parse('2026-12-29T11:00:00+09:00')} data={{
      ...data, latest: { ...latest, picks: [sparse] },
    }} />);
    expect(html).toContain('오래된 추천');
    expect(html).not.toMatch(/null|undefined|필터 (통과|미통과)/);
  });

  it('빈 응답과 빈 종목 목록을 안내한다', () => {
    expect(renderToStaticMarkup(<JudgeList now={now} data={{
      status: 'empty', latest: null, history: [],
    }} />)).toContain('아직 추천이 없습니다');
    expect(renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, latest: { ...latest, picks: [] },
    }} />)).toContain('아직 추천이 없습니다');
  });

  it('중복된 과거 이력도 표시하지 않는다', () => {
    const past = { ...latest, generated_at: '2026-12-27T10:00:00+09:00',
      picks: [{ rank: 1, name: '이전종목', code: '111111', price: null }] };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, history: [latest, past, past],
    }} />);
    expect(html).not.toContain('지난 추천');
    expect(html).not.toContain('2026-12-27 10:00 KST');
    expect(html).not.toContain('이전종목');
  });

  it('KST와 UTC가 섞인 과거 이력도 숨긴다', () => {
    const past = { ...latest, generated_at: '2026-12-27T15:40:00+09:00' };
    const html = renderToStaticMarkup(<JudgeList now={now} data={{
      ...data, history: [
        { ...latest, generated_at: '2026-12-28T06:40:00Z' },
        past, { ...past, generated_at: '2026-12-27T06:40:00Z' },
      ],
    }} />);
    expect(html).not.toContain('지난 추천');
    expect(html).not.toContain('2026-12-27 15:40 KST');
  });

  it.each(['503', '연결 실패'])('%s에도 내비게이션과 오류 안내를 제공한다', async (error) => {
    const fetchMock = vi.fn();
    if (error === '503') fetchMock.mockResolvedValue(new Response(null, { status: 503 }));
    else fetchMock.mockRejectedValue(new Error(error));
    vi.stubGlobal('fetch', fetchMock);
    const html = renderToStaticMarkup(await JudgePage());
    expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/api\/muse-results$/), { cache: 'no-store', signal: expect.any(AbortSignal) });
    expect(html).toContain('불러오지 못했습니다');
    expect(html).toContain('href="/"');
    expect(html).toMatch(/<a href="\/judge" aria-current="page"[^>]*>AI 분석<\/a>/);
  });
});

describe('추천 논의', () => {
  it('투표 명단 없이도 저장 순서와 종목 전환, 의장의 명시적 최종 결론을 표시한다', () => {
    const discussion: NonNullable<MuseResultsResponse['latest']>['discussion'] = [
      { speaker: '사회자', role: '의장', text: '시황 점검' },
      { speaker: '가', role: '전문가', code: pick.code, text: '수급 개선' },
      { speaker: '나', role: '거장', code: pick.code, stance: 'hold', text: '추가 확인' },
      { speaker: '다', role: '판정단', code: '000660', stance: 'hold', text: '과열 우려' },
      { speaker: '사회자', role: '의장', stance: 'final', text: '선정 이유\n' + '가'.repeat(1900) },
    ];
    const container = document.createElement('div');
    container.innerHTML = renderToStaticMarkup(
      <JudgeList data={{ ...data, latest: { ...latest, discussion } }} now={now} />
    );
    const dialog = container.querySelector('dialog')!;
    expect(dialog.querySelector('header')?.textContent).toContain('실제 발언이 아닙니다');
    expect(Array.from(dialog.querySelectorAll('h3'), h => h.textContent))
      .toEqual(['삼성전자 · 005930', '전체 논의']);
    expect(dialog.textContent).toMatch(/진행.*시황 점검.*수급 개선.*보유.*추가 확인.*최종 결론/);
    expect(dialog.textContent?.match(/최종 결론/g)).toHaveLength(1);
    expect(dialog.textContent).not.toMatch(/판정단|과열 우려/);
    expect(dialog.textContent).toContain(discussion[4].text);
  });

  it('빈 대화는 기존 투표 말풍선으로 표시한다', () => {
    const votes = { ...pick, votes_detail: { expert1: [{ name: '가', stance: 'for' as const, reason: '원문' }] } };
    const html = renderToStaticMarkup(
      <JudgeList data={{ ...data, latest: { ...latest, discussion: [], picks: [votes] } }} now={now} />
    );
    expect(html).not.toContain('추천 논의');
    expect(html).toContain('회의 내용');
    expect(html).toContain('원문');
  });
});
