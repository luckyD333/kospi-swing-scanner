import type { MuseMarketResponse } from '@/types/muse-market';
import type { JudgeScreenResponse } from '@/types/judge-screen';
import type { LlmJudgmentsResponse, LlmSummaries, LlmSummary } from '@/types/llm-judgment';
import type { MusePreview, MuseResultsResponse } from '@/types/muse-results';
import type { Signal, SignalsResponse } from '@/types/signal';
import type { PerformanceResponse, PlanPerformanceResponse } from '@/types/performance';
import type { PlanJudgmentsResponse } from '@/types/plan-judgments';

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

// signal-api 는 2분 TTL 메모리 캐시. cron 의 collect_live(2분 주기)와 동일 cycle.
// Next.js 측 ISR 캐시를 끄고 매 SSR 호출마다 신규 fetch (사용자 의도: 항상 최신).
export async function fetchSignals(): Promise<SignalsResponse> {
  const res = await fetch(`${API_BASE_URL}/api/signals`, {
    cache: 'no-store',
  });
  if (!res.ok) throw new Error(`API ${res.status}: /api/signals`);
  return res.json() as Promise<SignalsResponse>;
}

type DetailSignal = Signal & { matches?: Signal[] };

export async function fetchSignal(ticker: string): Promise<DetailSignal> {
  const res = await fetch(`${API_BASE_URL}/api/signals/${ticker}`, {
    cache: 'no-store',
  });
  if (!res.ok) throw new Error(`API ${res.status}: /api/signals/${ticker}`);
  return res.json() as Promise<DetailSignal>;
}

export async function fetchPerformance(): Promise<PerformanceResponse> {
  const res = await fetch(`${API_BASE_URL}/api/performance`, {
    cache: 'no-store',
  });
  if (!res.ok) throw new Error(`API ${res.status}: /api/performance`);
  return res.json() as Promise<PerformanceResponse>;
}

export async function fetchPlanPerformance(): Promise<PlanPerformanceResponse> {
  const res = await fetch(`${API_BASE_URL}/api/plan-performance`, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`API ${res.status}: /api/plan-performance`);
  return res.json() as Promise<PlanPerformanceResponse>;
}

export async function fetchPlanJudgments(): Promise<PlanJudgmentsResponse> {
  const res = await fetch(`${API_BASE_URL}/api/plan-judgments`, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`API ${res.status}: /api/plan-judgments`);
  return res.json() as Promise<PlanJudgmentsResponse>;
}

export async function fetchLlmJudgments(ticker: string): Promise<LlmJudgmentsResponse> {
  const path = `/api/llm-judgments/${encodeURIComponent(ticker)}`;
  const res = await fetch(API_BASE_URL + path, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  // 종목 코드 형식이 아니면 조회 실패가 아니라 판정이 없는 것이다. 그래야 잘못된 주소가 404 로 끝난다.
  if (res.status === 404 || res.status === 422) return { status: 'empty', code: ticker, name: null, judgments: [] };
  if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
  return res.json() as Promise<LlmJudgmentsResponse>;
}

const SUMMARY_LIMIT = 500;

// 목록에 나오는 종목을 한 번에 조회한다. 유니버스가 500개 이하라 평소에는 요청이 1회다.
// 형식이 다른 코드가 하나라도 있으면 서버가 전체를 거부하므로 먼저 뺀다.
export async function fetchLlmSummaries(codes: string[]): Promise<LlmSummaries> {
  const wanted = [...new Set(codes.map(code => code.toUpperCase()))].filter(code => /^[0-9A-Z]{6}$/.test(code));
  const chunks = Array.from({ length: Math.ceil(wanted.length / SUMMARY_LIMIT) },
    (_, i) => wanted.slice(i * SUMMARY_LIMIT, (i + 1) * SUMMARY_LIMIT));
  const rows = await Promise.all(chunks.map(async chunk => {
    const res = await fetch(`${API_BASE_URL}/api/llm-judgments/summary?codes=${chunk.join(',')}`, {
      cache: 'no-store', signal: AbortSignal.timeout(5000),
    });
    if (!res.ok) throw new Error(`API ${res.status}: /api/llm-judgments/summary`);
    return (await res.json() as { judgments: LlmSummary[] }).judgments;
  }));
  return Object.fromEntries(rows.flat().map(row => [row.code, row]));
}

export function fetchMuseResults(): Promise<MuseResultsResponse>;
export function fetchMuseResults(view: 'home' | 'timestamp'): Promise<MusePreview>;
export async function fetchMuseResults(view?: 'home' | 'timestamp'): Promise<MusePreview> {
  const path = `/api/muse-results${view ? `?view=${view}` : ''}`;
  const res = await fetch(API_BASE_URL + path, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
  return res.json();
}

// SSR 프로세스당 한 건만 보관하고 매 요청마다 API에서 최신 여부를 확인한다.
let snapshot: { tag: string; data: JudgeScreenResponse } | undefined;

export async function fetchJudgeScreen(): Promise<JudgeScreenResponse> {
  const previous = snapshot;
  const res = await fetch(`${API_BASE_URL}/api/judge-screen`, {
    cache: 'no-store', signal: AbortSignal.timeout(5000),
    headers: previous ? { 'If-None-Match': previous.tag } : undefined,
  });
  if (res.status === 304 && previous) return previous.data;
  if (!res.ok) throw new Error(`API ${res.status}: /api/judge-screen`);
  const data: JudgeScreenResponse = await res.json();
  const tag = res.headers.get('etag');
  snapshot = tag ? { tag, data } : undefined;
  return data;
}

export async function fetchMuseMarket(id?: string, signal?: AbortSignal, date?: string): Promise<MuseMarketResponse> {
  const query = id ? `?id=${encodeURIComponent(id)}` : date ? `?date=${encodeURIComponent(date)}` : '';
  const res = await fetch(`${API_BASE_URL}/api/muse-market${query}`, { cache: 'no-store', signal });
  if (!res.ok) throw new Error(`API ${res.status}: /api/muse-market`);
  return res.json();
}
