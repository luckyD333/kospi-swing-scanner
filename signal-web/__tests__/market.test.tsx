// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { groupEvents, merge } from "@/app/market/briefing";
import styles from "@/app/market/market.module.css";
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import Refresh from '@/app/market/Refresh';
import { renderToStaticMarkup as render } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import Markdown from '@/app/market/Markdown';
import MarketPage from '@/app/market/page';
import Loading from '@/app/market/loading';
import JudgePage from '@/app/judge/page';

const refresh = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));
afterEach(() => { vi.unstubAllGlobals(); });

it('표와 본문 서식을 React 요소로 렌더링한다', () => {
  const html = render(<Markdown source={'## 요약\n|지수|값|\n|---|---:|\n|**코스피**|1|\n- 하나\n1. 둘\n> 인용\n---\n`code`'} />);
  for (const tag of ['h2', 'table', 'th', 'td', 'strong', 'ul', 'ol', 'blockquote', 'hr', 'code']) {
    expect(html).toContain('<' + tag);
  }
});

it('HTML을 이스케이프하고 http와 https만 링크로 만든다', () => {
  const html = render(<Markdown source={'<script>alert(1)</script><img onerror=x> [위험](javascript:alert(1)) [a](https://example.org) [b](http://example.org)'} />);
  expect(html).toContain('&lt;script&gt;');
  expect(html).not.toMatch(/<script|<img|javascript:/);
  expect(html.match(/<a href="https?:\/\/example.org" rel="noopener noreferrer" target="_blank"/g)).toHaveLength(2);
});

const latest = {
  id: 'new', kind: 'intraday', title: '최신 동향', source: 'Muse',
  generated_at: '2026-12-29T09:00:00+09:00', body_markdown: '최신 본문', duplicate_news: [{}],
};
const old = { ...latest, id: 'old', kind: 'close', generated_at: '2026-12-28T15:30:00+09:00',
  title: '전일 동향', body_markdown: '이전 본문', duplicate_news: [] };
const data = { status: 'ok', latest, history: [latest,
  { ...latest, id: 'early', kind: 'premarket', generated_at: '2026-12-29T00:01:00+09:00' }, old] };

async function page(response: Response, id?: string) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response));
  return render(await MarketPage({ searchParams: Promise.resolve({ id }) }));
}

it('로딩, 빈 이력, 조회 실패를 구분한다', async () => {
  expect(render(<Loading />)).toContain('불러오는 중');
  expect(await page(Response.json({ status: 'empty', latest: null, history: [] }))).toContain('등록된 시황이 없습니다');
  expect(await page(new Response(null, { status: 503 }))).toContain('불러오지 못했습니다');
});

it('최신 본문과 KST 날짜별 이력을 표시한다', async () => {
  const html = await page(Response.json(data));
  for (const value of ['최신 본문', '장중', 'KST', '/market?id=new', '/market?date=2026-12-28']) {
    expect(html).toContain(value);
  }
  expect(html.match(/>2026-12-29<\/a>/g)).toHaveLength(1);
  expect(html).not.toContain('Muse');
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('?date=latest'), { cache: 'no-store' });
});

it('선택한 이력의 본문을 조회한다', async () => {
  const html = await page(Response.json({ ...data, selected: old }), 'old');
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/api/muse-market?id=old'), { cache: 'no-store' });
  expect(html).toContain(old.title);
  expect(html).toContain('이전 본문');
  expect(html).not.toContain('최신 본문');
});

it('추천 화면은 시황을 조회하거나 제목 링크를 표시하지 않는다', async () => {
  const fetchMock = vi.fn(async (_url: string) => Response.json({ status: 'empty', latest: null, history: [] }));
  vi.stubGlobal('fetch', fetchMock);
  const html = render(await JudgePage());
  expect(html).toContain('아직 추천이 없습니다');
  expect(html).not.toContain('시황 · ');
  expect(fetchMock.mock.calls.some(([url]) => url.includes('/muse-market'))).toBe(false);
});

it('5·6단계 제목까지 지원하고 7단계는 본문으로 둔다', () => {
  const html = render(<Markdown source={'##### 요약\n###### 상세\n####### 본문'} />);
  expect(html).toBe('<h5>요약</h5><h6>상세</h6><p>####### 본문</p>');
});

it('표를 20열과 본문 100행으로 제한하고 이후 문단을 유지한다', () => {
  const source = [
    '제목|'.repeat(20) + '초과열',
    '---|'.repeat(21),
    ...Array(100).fill('값|'.repeat(20) + '초과열'),
    '|초과행|',
    '다음 문단',
  ].join('\n');
  const html = render(<Markdown source={source} />);
  expect(html.match(/<th>/g)).toHaveLength(20);
  expect(html.match(/<td>/g)).toHaveLength(2000);
  expect(html).not.toContain('초과');
  expect(html).toContain('<p>다음 문단</p>');
});

it('가장 최근 날짜와 삭제된 원문을 구분한다', async () => {
  const html = await page(Response.json({ latest: old, history: [old], briefings: [old] }));
  expect(html).not.toContain('aria-label="시황 날짜"');
  expect(html).toContain('2026-12-28 15:30 KST 생성');
  expect(html).toContain('이전 본문');
  expect(await page(Response.json({ status: 'empty', history: [], selected: null }), 'deleted'))
    .toMatch(/선택한 브리핑을 찾을 수 없습니다.*오늘 시황만 보관합니다/);
});

it('12/29 장전 해석 4개와 뉴스 8개, 일정 10개만 합치고 원문을 보존한다', async () => {
  const news_items = Array.from({ length: 8 }, (_, i) => ({ title: '기사' + i, url: 'https://press.test/' + i }));
  const body_markdown = [
    '## 📊 최신 동향', '### 핵심 지표', '|지수|값|', '|---|---|', '|코스피|1|',
    '### 시장 해석', '- 하나', '- 둘', '- 셋', '- 넷',
    '### 주요 헤드라인', ...news_items.map(a => '- [' + a.title + '](' + a.url + ')'),
    '### 다가오는 일정', ...Array.from({ length: 10 }, (_, i) => '- 12/29 일정' + i),
  ].join('\n');
  const item = { ...latest, kind: 'premarket', source: 'other-app', news_items, body_markdown };
  document.body.innerHTML = await page(Response.json({ latest: item, history: [item], briefings: [item] }));
  const sections = document.querySelectorAll('main section');
  expect(sections[0].querySelectorAll('li')).toHaveLength(4);
  expect(sections[1].querySelectorAll('li')).toHaveLength(8);
  expect(sections[2].querySelectorAll('li')).toHaveLength(10);
  expect(sections[3].querySelector('details')?.open).toBe(false);
  expect(document.querySelector('pre')?.textContent).toBe(body_markdown);
  expect(document.querySelector('main table')).toBeNull();
  expect(document.querySelector('main')?.textContent).not.toContain('other-app');
});

it('뉴스는 10건만 먼저 보이고 나머지는 접으며 하루치면 날짜 버튼을 만들지 않는다', async () => {
  const news_items = Array.from({ length: 13 }, (_, i) => ({ title: '기사' + i, url: 'https://press.test/' + i }));
  const item = { ...latest, news_items, body_markdown: '### 시장 해석\n- 하나' };
  document.body.innerHTML = await page(Response.json({ status: 'ok', latest: item, history: [item], briefings: [item] }));
  const news = document.querySelectorAll('main section')[1];
  expect(news.querySelectorAll(':scope > ul > li')).toHaveLength(10);
  expect(news.querySelector('details > summary')?.textContent).toBe('나머지 뉴스 3건');
  expect(news.querySelectorAll('li')).toHaveLength(13);
  expect(document.querySelector('nav[aria-label="시황 날짜"]')).toBeNull();
});

it('표로 온 일정은 날짜를 뺀 뒤 앞에 남는 가운뎃점을 지운다', () => {
  const { events } = merged('2026-12-30', '### 다가오는 일정\n| 날짜 | 일정 |\n|---|---|\n| 12/30 | 15:30 | 폐장 |\n| 12/31 | 휴장 |');
  expect(groupEvents(events).map(g => g.items)).toEqual([['15:30 · 폐장'], ['휴장']]);
});

it('선택일 앱별 최신 해석, 최초 기사와 시각, 일정 순서와 기타를 표시한다', async () => {
  const row = (source: string, time: string, body: string) => ({
    ...latest, source, id: time, generated_at: '2026-12-29T' + time + ':00+09:00',
    body_markdown: '### 시장 해석\n해석 ' + time + '\n' + body,
  });
  const briefings = [
    row('A', '10:00', '### 주요 뉴스\n- [변경](https://a.test/1)\n- [최초](https://a.test/2)\n- [신규](https://b.test/3)'),
    row('B', '09:30', '### 특징주\n종목\n### 다가오는 일정\n- 미정\n- 2027/01/02\n- 12/30 15:30'),
    row('A', '09:00', '### 새 뉴스\n- [최초](https://a.test/1)\n### 다가오는 일정\n- 12/29 23:00\n- 12/29 종일'),
  ];
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ ...data, briefings })));
  document.body.innerHTML = render(await MarketPage({ searchParams: Promise.resolve({ date: '2026-12-29' }) }));
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('?date=2026-12-29'), { cache: 'no-store' });
  const sections = document.querySelectorAll('main section');
  expect(sections[0].querySelectorAll(':scope > article')).toHaveLength(2);
  expect(Array.from(sections[0].querySelectorAll('details'), d => [d.querySelector('summary')?.textContent, d.open]))
    .toEqual([['이전 해석 1건', false]]);
  const articles = sections[1].querySelectorAll('li');
  expect(articles).toHaveLength(2);
  expect(articles[1].textContent).toMatch(/09:00.*a.test.*최초/);
  expect(articles[0].textContent).toContain('신규');
  expect(Array.from(sections[2].querySelectorAll('li'), li => li.textContent))
    .toEqual(['종일', '23:00', '15:30', '2027/01/02', '미정']);
  expect(sections[3].textContent).toContain('기타특징주');
});

it('2분마다 갱신하고 이탈하면 중지한다', () => {
  vi.useFakeTimers();
  const root = createRoot(document.createElement('div'));
  try {
    flushSync(() => root.render(<Refresh />));
    vi.advanceTimersByTime(119999);
    expect(refresh).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(refresh).toHaveBeenCalledTimes(1);
    root.unmount();
    vi.advanceTimersByTime(120000);
    expect(refresh).toHaveBeenCalledTimes(1);
  } finally {
    vi.useRealTimers();
  }
});

it('본문과 표의 부호 있는 등락률만 강조하고 코드와 날짜는 유지한다', () => {
  const source = '2026-12-29 2026년 3-5% 10% -42 +12 **+1.25%** `-2%`\n|등락|\n|---|\n|-0.8%|\n|−3%|';
  document.body.innerHTML = render(<Markdown source={source} />);
  const spans = Array.from(document.querySelectorAll('span'));
  expect(spans.map(s => s.textContent)).toEqual(['+1.25%', '-0.8%', '−3%']);
  expect(spans[0].className).not.toEqual(spans[1].className);
});

it.each([
  ['브리핑 생성일이 어제인 일정에는 오늘을 붙이지 않는다', '2026-12-30T08:00:00+09:00', '12/29 화'],
  ['UTC로 전날인 한국 시각 오전에도 오늘 일정에 붙인다', '2026-12-29T08:00:00+09:00', '12/29 화 (오늘)'],
])('%s', async (_, now, heading) => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(now) });
  try {
    const item = { ...latest, body_markdown: '### 다가오는 일정\n- 12/29 발표' };
    document.body.innerHTML = await page(Response.json({ ...data, latest: item, briefings: [item] }));
    const title = document.querySelector('main h3')!;
    expect(title.textContent).toBe(heading);
    expect(title.getAttribute('aria-current')).toBe(heading.endsWith('(오늘)') ? 'date' : null);
  } finally {
    vi.useRealTimers();
  }
});

function merged(day: string, body_markdown: string) {
  return merge([{ ...latest, kind: 'intraday', generated_at: day + 'T09:00:00+09:00',
    received_at: latest.generated_at, news_items: [], duplicate_news: [], body_markdown }]);
}

it('펜스 내부의 공백과 제목을 보존하고 바깥 수치만 강조한다', () => {
  const code = '  +2%\n\n### 주요 뉴스\n- -3%';
  const { analysis } = merged('2026-12-29', '### 시장 해석\n```txt\n' + code + '\n```\n+4%');
  document.body.innerHTML = render(<Markdown source={analysis[0].body} />);
  expect(document.querySelector('pre code')?.textContent).toBe(code);
  expect(Array.from(document.querySelectorAll('span'), s => s.textContent)).toEqual(['+4%']);
});

it('삼각형 등락률에 부호와 같은 방향색을 적용한다', () => {
  document.body.innerHTML = render(<Markdown source="▲1.24% / ▼0.36%" />);
  expect(Array.from(document.querySelectorAll('span'), s => s.className)).toEqual([styles.up, styles.down]);
});

function schedule(day: string, ...rows: string[]) {
  return merged(day, '### 다가오는 일정\n- ' + rows.join('\n- ')).events.map(e => e.highlight);
}

it('지표 소수는 건너뛰고 실제 날짜만 강조한다', () => {
  expect(schedule('2026-12-29', '미국 CPI 3.2 예상 (12/30)', '10.5만 명', '발표 (12.31)'))
    .toEqual([{ label: '12/30', tone: 'soon' }, { label: '12.31', tone: 'soon' }, undefined]);
});

it('지난달과 작년 말 일정을 기준일 앞에 정렬한다', () => {
  expect(schedule('2026-12-01', '12/01', '11/30')).toEqual([
    { label: '11/30', tone: 'past' }, { label: '12/01', tone: 'today' }]);
  expect(schedule('2027-01-02', '01/02', '12/31')).toEqual([
    { label: '12/31', tone: 'past' }, { label: '01/02', tone: 'today' }]);
});

it('연말 기준 전날, 당일, 1~3일 뒤, 4일 뒤 경계를 날짜순으로 구분한다', () => {
  expect(schedule('2026-12-29', '1/2', '1/1', '12/30', '12/29', '12/28')).toEqual([
    { label: '12/28', tone: 'past' }, { label: '12/29', tone: 'today' },
    { label: '12/30', tone: 'soon' }, { label: '1/1', tone: 'soon' }, { label: '1/2', tone: 'later' },
  ]);
});

it('링크 없는 뉴스에는 출처 배지를 생략한다', async () => {
  const item = { ...latest, body_markdown: '### 주요 뉴스\n- 단신\n- [기사명](https://www.example.org)' };
  document.body.innerHTML = await page(Response.json({ ...data, briefings: [item] }));
  expect(Array.from(document.getElementsByClassName(styles.source), s => s.textContent)).toEqual(['example.org']);
  expect(document.querySelector('main li')?.textContent).toContain('단신');
});

it('공용 등락색은 canvas에서 일반 텍스트 AA 대비를 만족한다', () => {
  const css = readFileSync('src/app/market/market.module.css', 'utf8');
  const globals = readFileSync('src/app/globals.css', 'utf8');
  function luminance(token: string) {
    const hex = globals.match(new RegExp('--' + token + ':\\s*#([a-f0-9]{6})', 'i'))![1];
    const [r, g, b] = hex.match(/../g)!.map(pair => {
      const c = parseInt(pair, 16) / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  for (const [name, token] of [['up', 'gain'], ['down', 'loss']]) {
    expect(css.replace(/\s/g, '')).toContain('.' + name + '{color:var(--' + token + ');}');
    expect((luminance(token) + 0.05) / (luminance('canvas') + 0.05)).toBeGreaterThanOrEqual(4.5);
  }
});
