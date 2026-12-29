import { renderToStaticMarkup as render } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import Markdown from '@/app/market/Markdown';
import MarketPage from '@/app/market/page';
import Loading from '@/app/market/loading';
import JudgePage from '@/app/judge/page';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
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
  for (const value of ['최신 본문', '중복 뉴스 1건', '장전', '장중', '마감', 'Muse', 'KST', '/market?id=old']) {
    expect(html).toContain(value);
  }
  expect(html.match(/>2026-12-29<\/h3>/g)).toHaveLength(1);
  expect(html).toContain('>2026-12-28</h3>');
});

it('선택한 이력의 본문을 조회한다', async () => {
  const html = await page(Response.json({ ...data, selected: old }), 'old');
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/api/muse-market?id=old'), { cache: 'no-store' });
  expect(html).toContain('이전 본문');
  expect(html).not.toContain('최신 본문');
});

it.each([latest, null])('추천 화면에 최신 제목이 있을 때만 표시한다', async (item) => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(
    url.endsWith('/muse-market') ? { latest: item } : { status: 'empty', latest: null, history: [] }
  )));
  expect(render(await JudgePage()).includes('시황 · 최신 동향')).toBe(!!item);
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

it('시황 조회가 2초 만에 중단되면 링크 없이 추천 화면을 표시한다', async () => {
  const controller = new AbortController();
  const timeout = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(controller.signal);
  try {
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      if (url.endsWith('/muse-market')) {
        return new Promise<Response>((_, reject) => {
          init.signal?.addEventListener('abort', () => reject(controller.signal.reason));
        });
      }
      return Response.json({ status: 'empty', latest: null, history: [] });
    }));
    const pending = JudgePage();
    expect(timeout).toHaveBeenCalledWith(2000);
    controller.abort();
    const html = render(await pending);
    expect(html).toContain('아직 추천이 없습니다');
    expect(html).not.toContain('시황 · ');
  } finally {
    timeout.mockRestore();
  }
});
