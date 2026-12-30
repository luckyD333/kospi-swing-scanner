import StockReport from '@/app/screen/StockReport';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { useSearchParams } from 'next/navigation';
import JudgeScreen from '@/app/screen/JudgeScreen';
import { StockRow } from '@/app/screen/Results';
import { compareStocks, conditionName, isBatchStale, matches, parseSelection, serializeSelection, readableText } from '@/lib/judge-screen';
import { judgmentFor } from '@/lib/plan-judgments';
import type { Algorithm, ScreenData } from '@/types/judge-screen';
import type { PlanJudgment, PlanJudgmentsResponse } from '@/types/plan-judgments';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({ useSearchParams: vi.fn(() => new URLSearchParams()) }));

const data = example as ScreenData;
const stock = data.stocks[0];
const algorithms: Algorithm[] = [
  ...data.algorithms,
  { ...data.algorithms[0], id: 'K17', kind: 'condition' },
];
const initial = { ids: [], mode: 'and' as const };

describe('스크리너 선택', () => {
  it('확인 불가는 AND와 OR 모두에서 충족으로 세지 않는다', () => {
    const ids = ['K17', 'K25'];
    expect(matches(stock, { ids, mode: 'and' })).toBe(false);
    expect(matches(stock, { ids, mode: 'or' })).toBe(true);
    expect(matches(stock, { ids: ['K25'], mode: 'or' })).toBe(false);
    expect(matches(stock, { ids: stock.matched, mode: 'and' })).toBe(true);
    expect(matches(stock, { ids: [], mode: 'or' })).toBe(true);
  });

  it('타점 경곗값과 점수 누락을 구분한다', () => {
    for (const score of [null, 59, 60]) {
      expect(matches({ ...stock, score }, { ...initial, preset: 'score' })).toBe(score === 60);
    }
  });

  it.each(['masters', 'votes24'] as const)('%s 매수 우세는 유보를 제외하고 동률을 거른다', preset => {
    const votes = { ...stock[preset], buy: 3, neutral: 2, sell: 3, hold: 4 };
    expect(matches({ ...stock, [preset]: votes }, { ...initial, preset })).toBe(false);
    expect(matches({ ...stock, [preset]: { ...votes, buy: 4 } }, { ...initial, preset })).toBe(true);
  });

  it.each([
    ['votes24', 11, 3, 9, 1, true],
    ['votes24', 7, 9, 7, 1, false],
    ['masters', 5, 1, 6, 0, false],
  ] as const)('%s 매수 %i 중립 %i 매도 %i 유보 %i', (preset, buy, neutral, sell, hold, expected) => {
    const votes = { ...stock[preset], buy, neutral, sell, hold };
    expect(matches({ ...stock, [preset]: votes }, { ...initial, preset })).toBe(expected);
  });

  it('공유 URL에서 유효한 선택을 중복 없이 복원한다', () => {
    const value = parseSelection('?a=R1,K17,K17,X&mode=or&preset=masters', algorithms);
    expect(serializeSelection(value)).toBe('a=R1,K17&mode=or&preset=masters');
    expect(parseSelection(serializeSelection(value), algorithms)).toEqual(value);
    expect(serializeSelection(parseSelection('?mode=x&preset=bad', algorithms))).toBe('');
  });

  it('양방향 정렬에서 null은 마지막이다', () => {
    const missing = { ...stock, score: null };
    const rows = [missing, { ...stock, score: 30 }, { ...stock, score: 90 }];
    expect([...rows].sort(compareStocks('score', true)).map(s => s.score)).toEqual([90, 30, null]);
    expect([...rows].sort(compareStocks('score', false)).map(s => s.score)).toEqual([30, 90, null]);
  });
});

describe('스크리너 화면', () => {
  it('배치 미실행과 API 오류를 구분한다', () => {
    expect(renderToStaticMarkup(<JudgeScreen now={0} data={{
      status: 'empty', universe: null, generated_at: null, stocks: [], algorithms: [], failed: [],
    }} />)).toContain('아직 배치');
    expect(renderToStaticMarkup(<JudgeScreen now={0} data={null} />)).toContain('불러오지 못했습니다');
  });

  it('칩 배지와 신선도, 부분 수집 경고를 표시한다', () => {
    const html = renderToStaticMarkup(<JudgeScreen now={Date.parse('2026-12-29T17:10:00+09:00')}
      data={{ ...data, universe: { ...data.universe, partial: true },
        algorithms: [{ ...data.algorithms[0], matched_count: 3, unknown_count: 2 }] }} />);
    expect(html).toContain('<b>3</b>');
    expect(html).toContain('확인 불가 2');
    expect(html).toContain('오래된 데이터');
    expect(html).toContain('순위 일부');
    expect(html).not.toContain('시장 분석가');
  });

  it('펼친 행에는 개별 근거, 확인 불가와 누락 입력이 나온다', () => {
    const html = renderToStaticMarkup(<table><tbody><StockRow ids={[]} labels={new Map()}
      expanded toggle={() => {}} stock={{ ...stock, missing_inputs: ['news'],
        checklist: [{ label: '수급', ok: null }], judges: [{ ...stock.judges[0], reason: '근거 문장' }] }}
    /></tbody></table>);
    for (const value of ['시장 분석가', '근거 문장', '확인 불가</span> · 수급', '확인 불가 조건 5개', '뉴스', '조건 충족도 75', '손익비 2']) {
      expect(html).toContain(value);
    }
  });
});

describe('평일 배치 기준 (KST)', () => {
  const friday = Date.parse('2026-12-25T16:10:00+09:00');
  it.each(['26T12:00', '27T23:50', '28T09:00', '28T17:09'])('금요일 배치는 %s에도 정상이다', time => {
    expect(isBatchStale(friday, Date.parse('2026-12-' + time + '+09:00'))).toBe(false);
  });

  it('월요일 17:10부터 당일 16:10 이후 생성분을 요구한다', () => {
    const deadline = Date.parse('2026-12-28T08:10:00Z');
    expect(isBatchStale(friday, deadline)).toBe(true);
    expect(isBatchStale(deadline - 3600001, deadline)).toBe(true);
    expect(isBatchStale(deadline - 3600000, deadline)).toBe(false);
    expect(isBatchStale(NaN, deadline)).toBe(true);
  });
});

describe('공유 쿼리 화면', () => {
  const rows = [
    { ...stock, name: '가종목', matched: ['K17'], score: 70 },
    { ...stock, name: '나종목', code: '000002', matched: ['R1'], score: 50 },
    { ...stock, name: '다종목', code: '000003', matched: [], score: 90, unknown: [] },
  ];
  function screen(query: string) {
    vi.mocked(useSearchParams).mockReturnValueOnce(new URLSearchParams(query) as ReturnType<typeof useSearchParams>);
    return renderToStaticMarkup(<JudgeScreen now={Date.parse(data.generated_at)} data={{
      ...data, stocks: rows, algorithms: [...algorithms, { ...algorithms[1], id: 'K25' }],
      failed: [{ code: '000004', name: '라종목', reason: '일봉 없음' }],
    }} />);
  }

  it('선택이 없으면 조건 목록을 접고 결합 방식과 초기화를 숨긴다', () => {
    const html = screen('');
    expect(html).toMatch(/<details(?![^>]* open)[^>]*><summary>조건 고르기 \d+개/);
    expect(html).not.toMatch(/모두 충족|하나 이상 충족|초기화/);
  });

  it('조건을 고르면 목록을 펼치고 두 개부터 결합 방식을 고를 수 있다', () => {
    const one = screen('a=R1');
    expect(one).toMatch(/<details[^>]* open/);
    expect(one).toContain('초기화');
    expect(one).not.toContain('모두 충족');
    expect(screen('a=K17,R1')).toContain('모두 충족');
  });

  it('첫 ID 탭과 OR, 점수 프리셋을 함께 복원한다', () => {
    const html = screen('a=K17,R1&mode=or&preset=score');
    expect(html).toMatch(/aria-pressed="true"[^>]*>개별 조건/);
    const table = html.split('<tbody>')[1];
    expect(table).toContain('가종목');
    expect(table).not.toMatch(/나종목|다종목/);
    expect(html).toContain('라종목 (000004) · 일봉 없음');
  });

  it('핵심 조합만 선택하면 충족 종목과 근거, 청산 기준을 표시한다', () => {
    const html = screen('a=R1');
    expect(html).toMatch(/aria-pressed="true"[^>]*>저점 급락 반전 <b>/);
    expect(html).toContain(data.algorithms[0].evidence!);
    expect(html).toContain(data.algorithms[0].exit!);
    expect(html.split('<tbody>')[1]).toContain('나종목');
    expect(html).toContain('결과 1종목');
  });

  it('0건일 때 다른 AND 조건을 통과한 확인 불가 종목만 센다', () => {
    const html = screen('a=K17,K25');
    expect(html).toContain('결과 0종목');
    expect(html).toContain('확인 불가로 제외된 종목은 1개');
    expect(html).not.toContain('<table');
  });

  it.each(['masters', 'votes24'])('%s 버튼과 설명에 매수 우세 기준을 표시한다', preset => {
    const html = screen('preset=' + preset);
    expect(html.match(/title="매수 &gt; 매도/g)).toHaveLength(2);
    expect(html).toContain('매수 우세 · 매수 &gt; 매도');
  });
});

it.each([[], ['거래 정지']].map(exclusions => ({ exclusions })))('공시 누락과 제외 사유를 함께 표시한다 $exclusions', ({ exclusions }) => {
  const html = renderToStaticMarkup(<table><tbody><StockRow ids={[]} expanded toggle={() => {}}
    labels={new Map([['K17', '수급 조건']])}
    stock={{ ...stock, exclusions, missing_inputs: ['disclosure'], stage_sub: '1-A 하락' }}
  /></tbody></table>);
  expect(html).toContain((exclusions[0] ?? '확인된 사유 없음') + ' · 악재 공시 확인 불가');
  expect(html).toContain('1-A 하락');
  expect(html).toContain('충족 조건 2개</h3>');
});

it('접힌 행은 매수 표 수와 허용 여부, 손익비만 보이고 가격과 전체 투표는 펼친 상세에 둔다', () => {
  const row = (expanded: boolean) => renderToStaticMarkup(<table><tbody><StockRow ids={[]} labels={new Map()}
    stock={{ ...stock, votes24: { buy: 6, neutral: 10, sell: 7, hold: 1 },
      plan: { ...stock.plan!, entry: 9620, stop: 9130, target: 11650, rr: 4.14, target_estimated: false, trade_allowed: true } }}
    expanded={expanded} toggle={() => {}} /></tbody></table>);
  const closed = row(false);
  expect(closed).toContain('6/24');
  expect(closed).toContain('매매 허용 · 손익비 4.14');
  expect(closed).not.toMatch(/중립 10|9,130원/);
  expect(closed.match(/<td/g)).toHaveLength(8);
  const open = row(true);
  expect(open).toContain('매수 6 · 중립 10 · 매도 7 · 유보 1');
  expect(open).toMatch(/손절 <\/span><span[^>]*>9,130원/);
  expect(open).toContain('colSpan="9"');
});

it('첫 조건 하나와 나머지 개수만 보여 준다', () => {
  const labels = new Map(['K01', 'K02', 'K03', 'K04', 'K05'].map(id => [id, '이름' + id.slice(2)]));
  const html = renderToStaticMarkup(<table><tbody><StockRow ids={['K05']} expanded={false} toggle={() => {}}
    labels={labels} stock={{ ...stock, matched: [...labels.keys()] }} /></tbody></table>);
  expect(html.match(/이름\d/g)).toEqual(['이름5']);
  expect(html).toContain('외 4개');
  expect(html).not.toMatch(/K0\d/);
});

it('조건 이름에서 코드를 빼고 모르는 조건은 API 이름을 쓴다', () => {
  expect(conditionName({ id: 'K02', name: '5·20일선 수렴' })).toBe('5일선과 20일선 수렴');
  expect(conditionName({ id: 'R9', name: 'R9 새 조합' })).toBe('새 조합');
});

describe('판정 문장 다듬기', () => {
  it.each([
    ['충족이 근거다.다만 20일 고가 돌파은(는) 미충족이다.', '충족이 근거다. 다만 20일 고가 돌파는 미충족이다.'],
    ['장기 정배열은(는) 미충족', '장기 정배열은 미충족'],
    ['ROE 10% 이상(9.3%)은(는) 미충족', '자기자본이익률(ROE) 10% 이상(9.3%)은 미충족'],
    ['기준 장대양봉 — 20261223 12.9%', '기준 장대양봉 — 2026-12-23 12.9%'],
    ['C: 분기 EPS 전년\u6BD4 25%↑', 'C: 분기 EPS 전년 대비 25%↑'],
  ])('%s', (raw, expected) => expect(readableText(raw)).toBe(expected));
});

it('조건식과 거장·판정단의 갱신 시각을 각각 표시한다', () => {
  const now = Date.parse(data.generated_at);
  const html = renderToStaticMarkup(<JudgeScreen data={data} now={now} museAt="2026-12-28T08:15:00Z" />);
  expect(html).toMatch(/조건식 .*16:45.*갱신 · 거장·판정단 .*17:15.*갱신/);
  expect(renderToStaticMarkup(<JudgeScreen data={data} now={now} />)).toContain('거장·판정단 아직 없음');
});

it('매매 허용 여부와 차단 사유를 표시하고 필드가 없는 이전 배치에는 아무 표시도 하지 않는다', () => {
  const row = (plan: Partial<NonNullable<typeof stock.plan>>) => renderToStaticMarkup(<table><tbody>
    <StockRow ids={[]} labels={new Map()} stock={{ ...stock, plan: { ...stock.plan!, ...plan } }} expanded toggle={() => {}} />
  </tbody></table>);
  const blocked = row({ trade_allowed: false, block_reasons: ['제외 조건: 우선주', '손익비 1 미만'] });
  expect(blocked).toContain('매매 차단');
  expect(blocked).toContain('제외 조건: 우선주 · 손익비 1 미만');
  expect(blocked).not.toContain('매매 허용');
  const allowed = row({ trade_allowed: true, block_reasons: [], rr_label: '추정 목표(저항 없음, 2R 가정)' });
  expect(allowed).toContain('매매 허용 · 손익비 평가 추정 목표');
  expect(allowed).toContain('손익비 2 (추정)');
  expect(allowed).not.toContain('매매 차단');
  expect(row({})).not.toMatch(/매매 (허용|차단)/);
});

describe('LLM shadow 판정', () => {
  const judgment: PlanJudgment = {
    code: stock.code, decision: 'reduce', reason: '저항이 가까워 비중 축소', judged_at: '2026-12-28T16:50:00+09:00',
    model: 'test-model', prompt_version: 'plan-v1', input_hash: '0'.repeat(64), received_at: '2026-12-28T16:51:00+09:00',
  };
  const response: PlanJudgmentsResponse = {
    status: 'ok', shadow: true, date: stock.base_date, dates: [stock.base_date], judgments: [judgment],
  };

  it('판정과 근거를 주문 미반영 문구와 함께 표시하고 판정이 없으면 표시하지 않는다', () => {
    const row = (value?: PlanJudgment) => renderToStaticMarkup(<table><tbody><StockRow ids={[]} labels={new Map()}
      stock={stock} judgment={value} expanded toggle={() => {}} /></tbody></table>);
    const html = row(judgment);
    expect(html).toContain('LLM 축소 · 주문 미반영');
    expect(html).toContain('LLM 판정 · 축소</strong> — 저항이 가까워 비중 축소');
    expect(html).toMatch(/shadow 기록으로 주문과 매매 허용 여부에 반영하지 않습니다.*16:50 KST.*test-model.*plan-v1/);
    expect(row()).not.toContain('LLM');
  });

  it('기준일이 같고 계획이 있는 종목에만 붙인다', () => {
    expect(judgmentFor(response, stock)).toBe(judgment);
    expect(judgmentFor(response, { ...stock, base_date: '2026-12-29' })).toBeUndefined();
    expect(judgmentFor(response, { ...stock, plan: null })).toBeUndefined();
    expect(judgmentFor(response, { ...stock, code: '000002' })).toBeUndefined();
    expect(judgmentFor(null, stock)).toBeUndefined();
  });

  it('날짜와 종목이 같아도 input_hash 가 다르거나 없으면 붙이지 않는다', () => {
    expect(judgmentFor(response, { ...stock, input_hash: '1'.repeat(64) })).toBeUndefined();
    expect(judgmentFor(response, { ...stock, input_hash: null })).toBeUndefined();
    expect(judgmentFor(response, { ...stock, input_hash: undefined })).toBeUndefined();
    const changed = { ...data, stocks: [{ ...stock, input_hash: '1'.repeat(64) }] };
    expect(renderToStaticMarkup(<JudgeScreen data={changed} now={0} judgments={response} />)).not.toContain('LLM 축소');
  });

  it('스크리너 목록까지 전달한다', () => {
    const html = renderToStaticMarkup(<JudgeScreen data={data} now={0} judgments={response} />);
    expect(html).toContain('LLM 축소 · 주문 미반영');
  });
});

it('펼친 행에 계획 미생성 사유를 표시하고 이전 배치도 지원한다', () => {
  for (const plan_reason of ['종가가 진입 하단 미만', undefined]) {
    const html = renderToStaticMarkup(<table><tbody><StockRow ids={[]} labels={new Map()}
      stock={{ ...stock, plan: null, plan_reason, stage: 5 }} expanded toggle={() => {}} /></tbody></table>);
    expect(html).toContain('매매 계획 없음 — ' + (plan_reason ?? '과열 단계로 신규 진입 금지'));
  }
});

it('규칙 판정 안내를 유지하며 확장 관점은 전문가에만 표시한다', () => {
  const judges = ['시장분석가', '뉴스 분석가', '여론 분석가', '리서치 매니저', '중립형', '트레이더', '기타']
    .map((name, i) => ({ ...stock.judges[0], no: i + 1, name }));
  const html = renderToStaticMarkup(<StockReport stock={{ ...stock, judges }} labels={new Map()} />);
  expect(html).toMatch(/규칙 판정 24명[\s\S]*전문가 6명[\s\S]*시장분석가[\s\S]*트레이더[\s\S]*판정단 1명[\s\S]*기타/);
});
