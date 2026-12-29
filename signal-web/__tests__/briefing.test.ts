import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import { merge } from '@/app/market/briefing';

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

it('대괄호 제목 링크와 시각이 다른 일정을 보존한다', () => {
  const data = parse('### 주요 뉴스\n- [[속보] 발표](https://example.org/a)\n### 다가오는 일정\n- 12/30 발표\n- 12/30 발표\n- 12/30 10:00 발표');
  expect(data.news).toMatchObject([{ title: '[속보] 발표', href: 'https://example.org/a' }]);
  expect(data.events).toHaveLength(2);
});
