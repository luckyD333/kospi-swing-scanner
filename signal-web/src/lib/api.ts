import type { Sections } from '@/components/DeepAnalysis';
import type { MuseMarketResponse } from '@/types/muse-market';
import type { JudgeScreenResponse, ScreenListResponse, ScreenStock } from '@/types/judge-screen';
import type { LlmDetailResponse, LlmJudgmentsResponse, LlmSummaries, LlmSummary, StockDetailResponse } from '@/types/llm-judgment';
import type { MusePreview, MuseResultsResponse } from '@/types/muse-results';
import type { Signal, SignalsResponse } from '@/types/signal';
import type { PerformanceResponse, PlanPerformanceResponse } from '@/types/performance';
import type { PlanJudgmentsResponse } from '@/types/plan-judgments';
import type { CandidatesResponse, CatalogResponse } from '@/types/catalog';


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

// 종목 상세 계약. 대표 판정 원본·최종 값·참고 가격·공시 관측·스냅샷을 분리해 받는다.
export async function fetchLlmDetail(ticker: string): Promise<LlmDetailResponse> {
  const path = `/api/llm-judgments/${encodeURIComponent(ticker)}?view=detail`;
  const res = await fetch(API_BASE_URL + path, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
  return res.json() as Promise<LlmDetailResponse>;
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

// 5초 제한과 호출한 쪽의 취소를 함께 건다. AbortSignal.any 는 Safari 17.4, Chrome 116 부터라 쓰지 않는다.
async function fetchWithin5s<T>(path: string, signal?: AbortSignal): Promise<T> {
  const controller = new AbortController();
  const abort = () => controller.abort();
  const timer = setTimeout(abort, 5000);
  signal?.addEventListener('abort', abort);
  try {
    const res = await fetch(API_BASE_URL + path, { cache: 'no-store', signal: controller.signal });
    if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
    return await res.json() as T;
  } finally {
    clearTimeout(timer);
  }
}

// 스크리너 목록. 거르기와 정렬은 서버가 하고 query 는 lib/judge-screen.ts 의 listQuery 로 만든다.
export function fetchScreenList(query: string, signal?: AbortSignal) {
  return fetchWithin5s<ScreenListResponse>(`/api/judge-screen?${query}`, signal);
}

// 스크리너에서 펼친 종목의 판정 전체
export async function fetchScreenStock(code: string, signal?: AbortSignal): Promise<ScreenStock> {
  const path = `/api/stocks/${encodeURIComponent(code)}`;
  const { judgment } = await fetchWithin5s<{ judgment: ScreenStock | null }>(path, signal);
  if (!judgment) throw new Error(`판정 없음: ${path}`);
  return judgment;
}

// 상세 조회용 종목 응답. 200이면 judgment가 없어도 정상(ETF·기술 판정 부재)이고,
// 404는 공개 종목이 없는 것, 그 외 실패는 조회 실패로 구분한다.
export async function fetchStockDetail(code: string): Promise<StockDetailResponse | null> {
  const path = `/api/stocks/${encodeURIComponent(code)}?view=detail`;
  const res = await fetch(API_BASE_URL + path, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
  return res.json() as Promise<StockDetailResponse>;
}

export async function fetchMuseMarket(id?: string, signal?: AbortSignal, date?: string): Promise<MuseMarketResponse> {
  const query = id ? `?id=${encodeURIComponent(id)}` : date ? `?date=${encodeURIComponent(date)}` : '';
  const res = await fetch(`${API_BASE_URL}/api/muse-market${query}`, { cache: 'no-store', signal });
  if (!res.ok) throw new Error(`API ${res.status}: /api/muse-market`);
  return res.json();
}

// ── 서버 필터·정렬 API (이슈 5) ──────────────────────────────────────────
// 화면 필터·정렬은 서버가 수행하고, 프론트는 선택 상태와 표시만 맡는다.
// 응답 형태가 예상과 다르면 null 을 돌려 기존 표시를 유지한다.

type Opinion = { name: string; verdict: string; reason: string };
export type Panel = {
  generated_at: string; summary: string; risks: string; agreement: string; disagreement: string;
  // 실제 재무 입력을 사용한 경우에만 true. 구형 저장본은 서버가 false로 정규화한다.
  fundamentalsInjected?: boolean;
  masters: Opinion[]; experts: Opinion[];
  evidence?: {
    kind: 'disclosure' | 'news'; title: string; url: string; published_at: string;
    source: string; section: string; clause: string; impact: string;
  }[];
};

export function fetchStockSnapshot(code: string) {
  return fetchWithin5s<Sections>(`/api/stocks/${encodeURIComponent(code)}/snapshot`);
}

export function fetchPanel(code: string) {
  return fetchWithin5s<Panel | null>(`/api/stocks/${encodeURIComponent(code)}/analysis`);
}

async function fetchJson<T>(path: string): Promise<T | null> {
  try {
    const res = await fetch(API_BASE_URL + path, {
      cache: 'no-store', signal: AbortSignal.timeout(5000),
    });
    if (!res.ok) return null;
    return await res.json() as T;
  } catch {
    return null;
  }
}

export interface CatalogParams {
  source?: string;
  asset?: string;
  aiPass?: boolean;
  sort?: string;
}

export async function fetchCatalog(params: CatalogParams = {}): Promise<CatalogResponse | null> {
  const query = new URLSearchParams();
  if (params.source && params.source !== 'ALL') {
    query.set('source', { '전략 신호': 'strategy', 'AI 추천': 'ai', '스크리너': 'screen' }[params.source] ?? params.source);
  }
  if (params.asset && params.asset !== 'ALL') query.set('asset', params.asset === '주식' ? 'stock' : 'etf');
  if (params.aiPass) query.set('ai_pass', 'true');
  if (params.sort) query.set('sort', params.sort);
  const data = await fetchJson<CatalogResponse>(`/api/catalog${query.size ? `?${query}` : ''}`);
  return data && Array.isArray(data.items) ? data : null;
}

export interface CandidatesParams {
  aiPass?: boolean;
  sort?: 'score' | 'confidence';
}

export async function fetchCandidates(params: CandidatesParams = {}): Promise<CandidatesResponse | null> {
  const query = new URLSearchParams();
  if (params.aiPass) query.set('ai_pass', 'true');
  if (params.sort) query.set('sort', params.sort);
  const data = await fetchJson<CandidatesResponse>(`/api/candidates${query.size ? `?${query}` : ''}`);
  return data && data.stages && typeof data.stages === 'object' ? data : null;
}
