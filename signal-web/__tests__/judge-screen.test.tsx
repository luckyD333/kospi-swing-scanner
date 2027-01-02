import StockReport from '@/app/screen/StockReport';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { useSearchParams } from 'next/navigation';
import JudgeScreen from '@/app/screen/JudgeScreen';
import { StockRow } from '@/app/screen/Results';
import { conditionName, isBatchStale, listQuery, parseSelection, serializeSelection, readableText } from '@/lib/judge-screen';
import { judgmentFor } from '@/lib/plan-judgments';
import type { Algorithm } from '@/types/judge-screen';
import type { PlanJudgment, PlanJudgmentsResponse } from '@/types/plan-judgments';
import { listStock, screenData as data, screenList } from './fixtures/screen-list';

vi.mock('next/navigation', () => ({ useSearchParams: vi.fn(() => new URLSearchParams()) }));

const stock = data.stocks[0];
const row = listStock(stock);
const shared = { labels: new Map<string, string>(), generatedAt: data.generated_at };
const algorithms: Algorithm[] = [
  ...data.algorithms,
  { ...data.algorithms[0], id: 'K17', kind: 'condition' },
];

describe('기술 분석 선택', () => {
  it('공유 URL에서 유효한 선택을 중복 없이 복원한다', () => {
    const value = parseSelection('?a=R1,K17,K17,X&mode=or&preset=masters', algorithms);
    expect(serializeSelection(value)).toBe('a=R1,K17&mode=or&preset=masters');
    expect(parseSelection(serializeSelection(value), algorithms)).toEqual(value);
    expect(serializeSelection(parseSelection('?mode=x&preset=bad', algorithms))).toBe('');
  });

  it('기본값을 뺀 조건과 정렬만 목록 조회에 붙인다', () => {
    const selection = parseSelection('?a=R1,,R1,X&mode=x&preset=bad');
    expect(selection).toEqual({ ids: ['R1', 'X'], mode: 'and', preset: undefined });
    // 기본 목록 제한은 서버가 유효 조건 유무로 판정하므로 항상 qualified=true 를 붙인다.
    expect(listQuery('')).toBe('view=list&qualified=true');
    expect(listQuery('a=INVALID')).toBe('view=list&qualified=true&a=INVALID');
    expect(listQuery('', { key: 'pct_change', desc: true })).toBe('view=list&qualified=true&sort=pct_change');
    const query = listQuery('a=R1,K17&mode=or&preset=score', { key: 'ai', desc: false }, true);
    expect(Object.fromEntries(new URLSearchParams(query))).toEqual({
      view: 'list', qualified: 'true',
      a: 'R1,K17', mode: 'or', preset: 'score', sort: 'ai', direction: 'asc', ai_pass: 'true',
    });
  });
});

describe('기술 분석 화면', () => {
  it('배치 미실행과 API 오류를 구분한다', () => {
    expect(renderToStaticMarkup(<JudgeScreen query="view=list&qualified=true" now={0} data={{
      status: 'empty', universe: null, generated_at: null, stocks: [], algorithms: [], failed: [],
    }} />)).toContain('아직 배치');
    expect(renderToStaticMarkup(<JudgeScreen query="view=list&qualified=true" now={0} data={null} />)).toContain('불러오지 못했습니다');
  });

  it('칩 배지와 신선도, 부분 수집 경고를 표시한다', () => {
    const html = renderToStaticMarkup(<JudgeScreen query="view=list&qualified=true" now={Date.parse('2026-12-29T17:10:00+09:00')}
      data={{ ...screenList(), universe: { ...data.universe, partial: true },
        algorithms: [{ ...data.algorithms[0], matched_count: 3, unknown_count: 2 }] }} />);
    expect(html).not.toContain('<b>3</b>');
    expect(html).not.toContain('확인 불가 2');
    expect(html).toContain('오래된 데이터');
    expect(html).toContain('순위 일부');
    expect(html).not.toContain('시장 분석가');
  });

  it('펼친 상세에는 개별 근거, 확인 불가와 누락 입력이 나온다', () => {
    const html = renderToStaticMarkup(<StockReport labels={new Map()} stock={{ ...stock, missing_inputs: ['news'],
      checklist: [{ label: '수급', ok: null }], judges: [{ ...stock.judges[0], reason: '근거 문장' }] }} />);
    for (const value of ['시장 분석가', '근거 문장', '확인 불가</span> · 수급', '확인 불가 조건', '뉴스', '조건 충족도 75']) {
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
  // 거르기와 정렬은 서버가 하므로 받은 행을 그대로 그린다.
  function screen(query: string, stocks = [{ ...row, name: '나종목' }], unknown_count = 0) {
    vi.mocked(useSearchParams).mockReturnValueOnce(new URLSearchParams(query) as ReturnType<typeof useSearchParams>);
    return renderToStaticMarkup(<JudgeScreen query={listQuery(query)} now={Date.parse(data.generated_at)} data={screenList(stocks, {
      algorithms: [...algorithms, { ...algorithms[1], id: 'K25' }], unknown_count,
      failed: [{ code: '000004', name: '라종목', reason: '일봉 없음' }],
    })} />);
  }

  it('선택이 없으면 조건 목록을 접고 결합 방식과 초기화를 숨긴다', () => {
    const html = screen('');
    expect(html).toMatch(/기술 점수 60점 이상.*거장 판정 매수 우세.*규칙 판정 매수 우세.*저점 급락 반전.*조건식 .*개별 조건/);
    expect(html).not.toMatch(/12명|24명/);
    expect(html).not.toContain('aria-expanded="true"');
    expect(html).not.toMatch(/모두 충족|하나 이상 충족|초기화/);
    expect(html).toContain('기본 목록은');
    expect(html).toContain('기술 점수 60 이상');
    expect(html).toContain('AI 최종 10 선정 여부는 기준에 포함하지 않습니다');
    expect(html).toContain('조건을 선택하면 전체');
  });

  it('기존 전략을 핵심 조합으로 표시하고 선택한 전략의 종목만 남긴다', () => {
    const cores = ['R1', 'R5', 'R3', 'R4', 'S1', 'S6', 'S7'].map(id => ({ ...algorithms[0], id }));
    vi.mocked(useSearchParams).mockReturnValueOnce(new URLSearchParams('a=S6') as ReturnType<typeof useSearchParams>);
    const html = renderToStaticMarkup(<JudgeScreen now={0} query="view=list&qualified=true&a=S6"
      data={screenList([{ ...row, name: '가종목', matched: ['S6'] }], { algorithms: cores })} />);
    expect(html).toContain('핵심 조합');
    expect(html).not.toContain('핵심 조합 7개');
    expect(html).toContain('과매도 반등');
    expect(html).toMatch(/aria-pressed="true"[^>]*>돌파 후 지지 확인/);
    expect(html).toContain('추세 전환');
    expect(html.split('<tbody>')[1]).toContain('가종목');
    expect(html.split('<tbody>')[1]).not.toContain('나종목');
  });

  it('핵심 조합만 고르면 목록을 접고 두 개부터 결합 방식을 고를 수 있다', () => {
    const one = screen('a=R1');
    expect(one).not.toContain('aria-expanded="true"');
    expect(one).toContain('초기화');
    expect(one).not.toContain('모두 충족');
    expect(screen('a=K17,R1')).toContain('모두 충족');
  });

  it('첫 ID 탭과 OR, 점수 프리셋을 함께 복원한다', () => {
    const html = screen('a=R1,K17&mode=or&preset=score');
    expect(html).toMatch(/aria-pressed="true"[^>]*>개별 조건/);
    expect(html).toMatch(/aria-pressed="true"[^>]*>하나 이상 충족/);
    expect(html).toMatch(/aria-pressed="true"[^>]*>기술 점수 60점 이상/);
    expect(html).toContain('라종목 (000004) · 일봉 없음');
  });

  it('핵심 조합을 선택하면 받은 종목과 근거, 청산 기준을 표시한다', () => {
    const html = screen('a=R1');
    expect(html).toMatch(/aria-pressed="true"[^>]*>저점 급락 반전/);
    expect(html).toContain(data.algorithms[0].evidence!);
    expect(html).toContain(data.algorithms[0].exit!);
    expect(html.split('<tbody>')[1]).toContain('나종목');
    expect(html).toContain('결과 1종목');
  });

  it('0건이면 확인 불가 제외 가능성을 개수 없이 표시한다', () => {
    const html = screen('a=K17,K25', [], 1);
    expect(html).toContain('결과 0종목');
    expect(html).toContain('확인 불가로 제외된 종목이 있을 수 있습니다');
    expect(html).not.toContain('종목은 1개');
    expect(html).not.toContain('<table');
  });

  it.each(['masters', 'votes24'])('%s 버튼과 설명에 매수 우세 기준을 표시한다', preset => {
    const html = screen('preset=' + preset);
    expect(html.match(/title="매수 &gt; 매도/g)).toHaveLength(2);
    expect(html).toContain('매수 우세 · 매수 &gt; 매도');
  });
});

it.each([[], ['거래 정지']].map(exclusions => ({ exclusions })))('공시 누락과 제외 사유를 함께 표시한다 $exclusions', ({ exclusions }) => {
  const html = renderToStaticMarkup(<StockReport labels={new Map([['K17', '수급 조건']])}
    stock={{ ...stock, exclusions, missing_inputs: ['disclosure'] }} />);
  expect(html).toContain((exclusions[0] ?? '확인된 사유 없음') + ' · 악재 공시 확인 불가');
  expect(html).toContain('충족 조건</h3>');
});

it('접힌 행은 거장 판정과 허용 여부만 보이고 응답에 가격과 투표 수가 섞여도 펼친 상세까지 숨긴다', () => {
  const plan = { ...stock.plan!, entry: 9620, stop: 9130, target: 11650, rr: 4.14, trade_allowed: true };
  const value = { ...stock, votes24: { buy: 6, neutral: 10, sell: 7, hold: 1 }, plan };
  const line = (expanded: boolean) => renderToStaticMarkup(<table><tbody><StockRow {...shared} ids={[]}
    stock={{ ...value, ...listStock(value) }} expanded={expanded} toggle={() => {}} /></tbody></table>);
  const closed = line(false);
  expect(closed).toContain(stock.masters.representative);
  expect(closed).toContain('매매 허용');
  expect(closed.match(/<td/g)).toHaveLength(8);
  const open = line(true) + renderToStaticMarkup(<StockReport stock={value} labels={new Map()} />);
  expect(open).toContain('colSpan="9"');
  expect(open).not.toMatch(/6\/24|중립 10|9,620원|9,130원|11,650원|손익비 4/);
});

it('첫 조건 하나만 보여 주고 나머지 개수는 표시하지 않는다', () => {
  const labels = new Map(['K01', 'K02', 'K03', 'K04', 'K05'].map(id => [id, '이름' + id.slice(2)]));
  const html = renderToStaticMarkup(<table><tbody><StockRow {...shared} ids={['K05']} expanded={false} toggle={() => {}}
    labels={labels} stock={{ ...row, matched: [...labels.keys()], stage_sub: '1-A 하락' }} /></tbody></table>);
  expect(html.match(/이름\d/g)).toEqual(['이름5']);
  expect(html).not.toContain('외 4개');
  expect(html).toContain('1-A 하락');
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
  const html = renderToStaticMarkup(<JudgeScreen query="view=list&qualified=true" data={screenList()} now={now} museAt="2026-12-28T08:15:00Z" />);
  expect(html).toMatch(/조건식 .*16:45.*갱신 · 거장·판정단 .*17:15.*갱신/);
  expect(renderToStaticMarkup(<JudgeScreen query="view=list&qualified=true" data={screenList()} now={now} />)).toContain('거장·판정단 아직 없음');
});

it('매매 허용 여부와 차단 사유를 표시하고 필드가 없는 이전 배치에는 아무 표시도 하지 않는다', () => {
  // 표의 행과 펼친 상세를 이어서 그린다.
  const row = (plan: Partial<NonNullable<typeof stock.plan>>) => {
    const value = { ...stock, plan: { ...stock.plan!, ...plan } };
    return renderToStaticMarkup(<><table><tbody>
      <StockRow {...shared} ids={[]} stock={listStock(value)} expanded={false} toggle={() => {}} />
    </tbody></table><StockReport stock={value} labels={new Map()} /></>);
  };
  const blocked = row({ trade_allowed: false, block_reasons: ['제외 조건: 우선주', '손익비 1 미만'] });
  expect(blocked.match(/매매 차단/g)).toHaveLength(2);
  expect(blocked).toContain('제외 조건: 우선주 · 손익비 1 미만');
  expect(blocked).not.toContain('매매 허용');
  const allowed = row({ trade_allowed: true, block_reasons: [], rr_label: '추정 목표(저항 없음, 2R 가정)' });
  expect(allowed.match(/매매 허용/g)).toHaveLength(2);
  expect(allowed).not.toContain('손익비');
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
    const render = (value?: PlanJudgment) => renderToStaticMarkup(<><table><tbody>
      <StockRow {...shared} ids={[]} stock={row} judgments={value && response} expanded={false} toggle={() => {}} />
    </tbody></table><StockReport stock={stock} labels={new Map()} judgment={value} /></>);
    const html = render(judgment);
    expect(html).toContain('LLM 축소 · 주문 미반영');
    expect(html).toContain('LLM 판정 · 축소</strong> — 저항이 가까워 비중 축소');
    expect(html).toMatch(/shadow 기록으로 주문과 매매 허용 여부에 반영하지 않습니다.*16:50 KST.*test-model.*plan-v1/);
    expect(render()).not.toContain('LLM');
  });

  it('기준일이 같고 계획이 있는 종목에만 붙인다', () => {
    expect(judgmentFor(response, stock)).toBe(judgment);
    expect(judgmentFor(response, row)).toBe(judgment);
    expect(judgmentFor(response, { ...stock, base_date: '2026-12-29' })).toBeUndefined();
    expect(judgmentFor(response, { ...stock, plan: null })).toBeUndefined();
    expect(judgmentFor(response, { ...stock, code: '000002' })).toBeUndefined();
    expect(judgmentFor(null, stock)).toBeUndefined();
  });

  it('날짜와 종목이 같아도 input_hash 가 다르거나 없으면 붙이지 않는다', () => {
    expect(judgmentFor(response, { ...stock, input_hash: '1'.repeat(64) })).toBeUndefined();
    expect(judgmentFor(response, { ...stock, input_hash: null })).toBeUndefined();
    expect(judgmentFor(response, { ...stock, input_hash: undefined })).toBeUndefined();
    const changed = screenList([{ ...row, input_hash: '1'.repeat(64) }]);
    expect(renderToStaticMarkup(<JudgeScreen query="view=list&qualified=true" data={changed} now={0} judgments={response} />)).not.toContain('LLM 축소');
  });

  it('기술 분석 목록까지 전달한다', () => {
    const html = renderToStaticMarkup(<JudgeScreen query="view=list&qualified=true" data={screenList()} now={0} judgments={response} />);
    expect(html).toContain('LLM 축소 · 주문 미반영');
  });
});

it('펼친 상세에 계획 미생성 사유를 표시하고 이전 배치도 지원한다', () => {
  for (const plan_reason of ['종가가 진입 하단 미만', undefined]) {
    const html = renderToStaticMarkup(<StockReport labels={new Map()}
      stock={{ ...stock, plan: null, plan_reason, stage: 5 }} />);
    expect(html).toContain('매매 계획 없음 — ' + (plan_reason ?? '과열 단계로 신규 진입 금지'));
  }
});

it('규칙 판정 안내를 유지하며 확장 관점은 전문가에만 표시한다', () => {
  const judges = ['시장분석가', '뉴스 분석가', '여론 분석가', '리서치 매니저', '중립형', '트레이더', '기타']
    .map((name, i) => ({ ...stock.judges[0], no: i + 1, name }));
  const html = renderToStaticMarkup(<StockReport stock={{ ...stock, judges }} labels={new Map()} />);
  expect(html).toMatch(/규칙 판정[\s\S]*전문가[\s\S]*시장분석가[\s\S]*트레이더[\s\S]*판정단[\s\S]*기타/);
  expect(html).not.toMatch(/24명|6명|1명/);
});
