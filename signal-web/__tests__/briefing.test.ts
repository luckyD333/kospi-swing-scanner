import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import { groupEvents, merge } from '@/app/market/briefing';

function parse(body_markdown: string) {
  const generated_at = '2026-12-29T09:00:00+09:00';
  return merge([{ body_markdown, generated_at, received_at: generated_at, id: '1',
    kind: 'intraday', source: 'Muse', title: '장중', news_items: [], duplicate_news: [] }]);
}

it('하위 소제목과 이어지는 본문을 시장 해석에 남긴다', () => {
  const result = parse('### 시장 해석\n#### 주요 뉴스\n해석 내용');
  expect(result.analysis[0].body).toBe('#### 주요 뉴스\n해석 내용');
  expect(result.news).toEqual([]);
});

it('들여쓴 설명과 하위 목록을 각각 상위 항목에 붙인다', () => {
  const result = parse('### 주요 뉴스\n- 소식\n  - 배경\n### 다가오는 일정\n- 발표\n  장소');
  expect(result.news).toMatchObject([{ title: '소식', summary: '배경' }]);
  expect(result.events).toMatchObject([{ text: '발표\n장소' }]);
});

function schedule(...lines: string[]) {
  return parse('### 다가오는 일정\n' + lines.join('\n')).events.map(e => e.text);
}

it('과거 월은 다음 해로 넘기고 명시한 연도를 유지한다', () => {
  expect(schedule('2/5', '2027/02/06', '12/30', '2026/02/05'))
    .toEqual(['2026/02/05', '12/30', '2/5', '2027/02/06']);
});

it('같은 링크 글자와 하이픈이 있어도 서로 다른 제목을 유지한다', () => {
  expect(parse('### 주요 뉴스\n- A - B [기사](https://a.test/1)\n- A - C [기사](https://a.test/2)\n- [D - E](https://a.test/3) — 설명').news)
    .toMatchObject([{ title: 'A - B' }, { title: 'A - C' }, { title: 'D - E', summary: '설명' }]);
});

it('오후 3:30과 15시를 24시간 기준으로 정렬한다', () => {
  expect(schedule('12/30 오후 3:30', '12/30 15:10', '12/30 15시', '12/30 14:00'))
    .toEqual(['12/30 14:00', '12/30 15시', '12/30 15:10', '12/30 오후 3:30']);
});

it('금리 소수점 뒤의 실제 날짜를 찾는다', () => {
  expect(schedule('금리 3.50% 발표 12/30', '12/31', '12/29'))
    .toEqual(['12/29', '금리 3.50% 발표 12/30', '12/31']);
});

it('인접한 표 사이의 빈 줄을 보존한다', () => {
  const tables = 'A|B\n---|---\n1|2\n\nC|D\n---|---\n3|4';
  expect(parse('### 시장 해석\n' + tables).analysis[0].body).toBe(tables);
});

it('콜론이 있는 소제목을 인식하고 주요 지표 표를 숨긴다', () => {
  const result = parse('### 시장 해석: 오늘\n강세\n### 주요 지표\nA|B\n---|---\n1|2');
  expect(result.analysis[0].body).toBe('강세');
  expect(result.other).toEqual([]);
});

it('머리글이 핵심 지표인 표만 숨기고 앞뒤 본문과 다른 표를 남긴다', () => {
  const result = parse('### 미국 정규장 마감\n\n| 핵심 지표 (13종) | 수치 (등락) |\n| --- | --- |\n| 나스닥 | 1 |\n\n'
    + '| 섹터 | 등락 |\n| --- | --- |\n| 방산 | 2 |\n### 특징주\n- 강세');
  expect(result.other[0].body).toBe(
    '### 미국 정규장 마감\n| 섹터 | 등락 |\n| --- | --- |\n| 방산 | 2 |\n### 특징주\n- 강세');
});

it('앱마다 다른 소제목을 해석과 일정으로 분류하고 제목만 남은 기타는 숨긴다', () => {
  const result = parse('### 미국 정규장 마감\n## 3줄 해석\n1. 반등\n## 강세·약세 섹터\n- 방산\n'
    + '### 시장 3줄 해석 & 섹터\n- 반도체\n## 다가오는 주요 일정 (KST)\n- 12/30 폐장\n### 다가오는 큰 일정 (KST)\n- 12/29 발표');
  expect(result.analysis[0].body).toBe('1. 반등\n- 방산\n- 반도체');
  expect(result.events.map(e => e.text)).toEqual(['12/29 발표', '12/30 폐장']);
  expect(result.other).toEqual([]);
});

it('전송 가이드 예시의 공통 소제목과 개별 기사 링크가 일치한다', () => {
  const guide = readFileSync('../docs/muse-market-guide.md', 'utf8');
  const examples = [...guide.matchAll(/```json\n([\s\S]*?)```/g)];
  expect(examples.length).toBeGreaterThanOrEqual(2);
  for (const [, json] of examples) {
    const { body_markdown, news_items } = JSON.parse(json);
    for (const name of ['시장 해석', '주요 뉴스', '다가오는 일정'])
      expect(body_markdown).toContain('### ' + name);
    expect(news_items[0].url).toMatch(/\/articles\/\d+$/);
    expect(parse(body_markdown).news).toMatchObject([{ title: news_items[0].title, href: news_items[0].url }]);
  }
});

it.each([
  '### 시황 3줄 해석', '### 주목 섹터 (강세/약세)', '## 3줄 해석', '## 강세·약세 예상 섹터', '## 강세·약세 섹터',
  '### 시장 3줄 해석 & 섹터', '### 📌 **주목 섹터**',
])('운영 해석 소제목 %s 아래 본문을 시장 해석으로만 보낸다', heading => {
  const result = parse(heading + '\n- 반도체 강세');
  expect(result.analysis.map(a => a.body)).toEqual(['- 반도체 강세']);
  expect(result.other).toEqual([]);
});

const session = '### 미국 12/28(월) 정규장 마감 · 나스닥 상승';

it('운영 본문 전체에서 해석·뉴스·일정을 나누고 기타를 비운다', () => {
  const result = parse(session + '\n| 핵심 지표 | 수치 |\n| --- | --- |\n| 나스닥 | 1 |\n'
    + '### 시황 3줄 해석\n1. 반등\n### 주목 섹터 (강세/약세)\n- 방산\n### 주요 헤드라인 (12/28 미국 증시 마감)\n- 소식\n'
    + '### 다가오는 주요 일정 (KST)\n- 12/30 폐장\n### 다가오는 큰 일정 (KST)\n- 12/29 발표');
  expect(result.analysis[0].body).toBe('1. 반등\n- 방산');
  expect(result.news.map(n => n.title)).toEqual(['소식']);
  expect(result.events.map(e => e.text)).toEqual(['12/29 발표', '12/30 폐장']);
  expect(result.other).toEqual([]);
});

it('날짜와 장 마감을 적은 소제목은 본문이 있으면 제목과 함께 시장 해석에 남긴다', () => {
  const result = parse(session + '\n기술주가 올랐다.\n### 특징주\n- 강세');
  expect(result.analysis[0].body).toBe(session + '\n기술주가 올랐다.');
  expect(result.other[0].body).toBe('### 특징주\n- 강세');
});

it('날짜와 마감이 있어도 뉴스·일정·청약 소제목은 해석으로 옮기지 않는다', () => {
  for (const title of ['12/28 미국 증시 마감 뉴스', '12/30 국내 증시 마감 일정', '12/30 공모 청약 마감']) {
    const result = parse('### ' + title + '\n- 내용');
    expect(result.analysis).toEqual([]);
    expect(result.other).toHaveLength(1);
  }
});

it('시장 해석과 같은 문장을 기타에서 빼고 본문이 없어진 소제목도 숨긴다', () => {
  const result = parse('### 시장 해석\n1. **반도체**가 올랐다. 환율은 내렸다.\n'
    + '### 요약\n- 반도체가 올랐다.\n### 메모\n- 환율은 내렸다\n- 거래량 감소\n```\n# 주석\n```');
  expect(result.analysis[0].body).toBe('1. **반도체**가 올랐다. 환율은 내렸다.');
  expect(result.other[0].body).toBe('### 메모\n- 거래량 감소\n```\n# 주석\n```');
});

it('다른 출처나 다른 시각 브리핑의 해석과 같은 기타 본문은 지우지 않는다', () => {
  const item = (id: string, source: string, hour: string, body_markdown: string) => ({ id, source, body_markdown,
    generated_at: `2026-12-29T${hour}:00:00+09:00`, received_at: `2026-12-29T${hour}:00:00+09:00`,
    kind: 'intraday' as const, title: '장중', news_items: [], duplicate_news: [] });
  const memo = '### 메모\n- 반도체 강세';
  const result = merge([item('3', 'A', '11', '### 시장 해석\n- 반도체 강세\n' + memo),
    item('2', 'B', '11', memo), item('1', 'A', '09', memo)]);
  expect(result.other.map(o => [o.item.id, o.body])).toEqual([['2', memo], ['1', memo]]);
});

it.each([
  '### 주목 섹터 관련 뉴스', '### 강세·약세 섹터 주요 일정', '### 주목 섹터 뉴스 (12/28)', '**주목 섹터 관련 뉴스**',
])('뉴스·일정 성격 제목 %s 아래 본문은 해석이 아니라 기타에 보존한다', heading => {
  const result = parse('### 시장 해석\n- 반등\n' + heading + '\n- 내용');
  expect(result.analysis.map(a => a.body)).toEqual(['- 반등']);
  expect(result.other.map(o => o.body)).toEqual([heading + '\n- 내용']);
});

it('해석 제목의 콜론 뒤나 괄호 안에 뉴스·일정이 나와도 시장 해석으로 둔다', () => {
  for (const title of ['시장 해석: 뉴스에 흔들린 증시', '시장 해석 (일정 반영)'])
    expect(parse('### ' + title + '\n- 반등').analysis.map(a => a.body)).toEqual(['- 반등']);
});

it.each(['미국 장중 2.5% 급락 종목', '코스피 장중 2.5 하락', '나스닥 장중 3-5% 하락'])(
  '소수나 비율이 든 소제목 "%s"을 날짜로 보지 않는다', title => {
    const result = parse('### ' + title + '\n- 내용');
    expect(result.analysis).toEqual([]);
    expect(result.other[0].body).toBe('### ' + title + '\n- 내용');
  });

it.each(['미국 12/28(월) 정규장 마감', '미국 12.28(월) 정규장 마감', '미국 12월 28일 정규장 마감', '미국 2026.12.28 정규장 마감'])(
  '날짜가 든 장 상황 소제목 "%s"은 시장 해석으로 둔다', title => {
    const result = parse('### ' + title + '\n- 내용');
    expect(result.analysis[0].body).toBe('### ' + title + '\n- 내용');
    expect(result.other).toEqual([]);
  });

it('물음표나 느낌표가 다른 문장은 지우지 않고 마침표만 다른 문장은 지운다', () => {
  const result = parse('### 시장 해석\n- 반도체 강세\n### 메모\n- 반도체 강세?\n- 반도체 강세!\n- 반도체 강세.');
  expect(result.other[0].body).toBe('### 메모\n- 반도체 강세?\n- 반도체 강세!');
});

it('같은 출처의 이전 해석은 접고 다른 출처의 해석은 펼친다', () => {
  const generated_at = '2026-12-29T09:00:00+09:00';
  const item = (id: string, source: string, body_markdown: string) => ({ id, source, body_markdown, generated_at,
    received_at: generated_at, kind: 'close' as const, title: '마감', news_items: [], duplicate_news: [] });
  const result = merge([item('3', 'A', '### 주목 섹터\n- 방산'), item('2', 'B', session + '\n- 반등'),
    item('1', 'A', '### 시황 3줄 해석\n- 방산')]);
  expect(result.analysis.map(a => [a.item.id, a.open])).toEqual([['3', true], ['2', true], ['1', false]]);
});

it('대괄호 제목 링크와 시각이 다른 일정을 보존한다', () => {
  const data = parse('### 주요 뉴스\n- [[속보] 발표](https://example.org/a)\n### 다가오는 일정\n- 12/30 발표\n- 12/30 발표\n- 12/30 10:00 발표');
  expect(data.news).toMatchObject([{ title: '[속보] 발표', href: 'https://example.org/a' }]);
  expect(data.events).toHaveLength(2);
});

const briefing = (source: string, time: string, events: string) => ({
  id: source + time, source, kind: 'intraday' as const, title: '브리핑', news_items: [],
  generated_at: '2026-12-30T' + time + ':00+09:00', received_at: '2026-12-30T' + time + ':00+09:00',
  body_markdown: events ? '### 다가오는 일정\n' + events : '### 시장 해석\n- 해석',
}) as unknown as Parameters<typeof merge>[0][number];

it('앱마다 일정이 있는 최신 브리핑의 일정만 쓴다', () => {
  const { events } = merge([
    briefing('A', '15:27', ''),
    briefing('B', '15:01', '- 12/31 휴장'),
    briefing('A', '14:27', '- 12/30 15:30 폐장'),
    briefing('A', '13:27', '- 12/30 15:30 올해 마지막 거래일'),
    briefing('B', '14:01', '- 12/31 연말 휴장'),
  ]);
  expect(events.map(e => e.text)).toEqual(['12/30 15:30 폐장', '12/31 휴장']);
});

it('일정을 날짜별로 묶고 제목에서 날짜를 뺀다', () => {
  const { events } = merge([briefing('A', '15:27',
    '- **12/30(수) 15:30**: 정규장 폐장\n- 2026/12/30 23:45 시카고 PMI\n- 2027/01/04 개장\n- 2027/01/05\n- 미정 발표')]);
  expect(groupEvents(events, Date.parse('2026-12-30T08:00:00+09:00'))).toEqual([
    { label: '12/30 수', today: true, items: ['15:30 정규장 폐장', '23:45 시카고 PMI'] },
    { label: '1/4 월', today: false, items: ['개장'] },
    { label: '1/5 화', today: false, items: ['2027/01/05'] },
    { label: '날짜 미정', today: false, items: ['미정 발표'] },
  ]);
});

it('23시 59분 일정을 다음 날로 넘기지 않는다', () => {
  const { events } = merge([briefing('A', '15:27', '- 12/30 23:59 마감\n- 12/31 개장')]);
  expect(groupEvents(events).map(g => [g.label, g.items])).toEqual([['12/30 수', ['23:59 마감']], ['12/31 목', ['개장']]]);
});

// 정렬 값이 같은 다음 날 0시 일정이 먼저 들어와도 날짜 순서를 지킨다.
it('다음 날 종일 일정이 앞에 적혀도 23시 59분의 날짜가 먼저 온다', () => {
  const { events } = merge([briefing('A', '15:27', '- 12/31 개장\n- 12/30 23:59 마감')]);
  expect(groupEvents(events).map(g => g.label)).toEqual(['12/30 수', '12/31 목']);
});

it.each(['12/30~12/31 FOMC 회의', '1/26~27 FOMC 회의', '1/26(화)~27(수) FOMC 회의', '1/26 - 1/27 FOMC 회의'])(
  '기간 일정 "%s"은 첫 날짜 묶음에 원문 그대로 보여 준다', text => {
    const { events } = merge([briefing('A', '15:27', '- ' + text)]);
    expect(groupEvents(events).map(g => [g.label, g.items]))
      .toEqual([[text.startsWith('12/30') ? '12/30 수' : '1/26 화', [text]]]);
  });

it.each(['12/30 - 정규장 폐장', '12/30 - 15:30 폐장', '12/30 - 15시 폐장'])(
  '기간이 아닌 "%s"은 제목에서 날짜를 뺀다', text => {
    const { events } = merge([briefing('A', '15:27', '- ' + text)]);
    expect(groupEvents(events)[0].items).toEqual([text.slice('12/30 '.length)]);
  });
