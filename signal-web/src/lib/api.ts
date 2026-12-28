import type { JudgeScreenResponse } from '@/types/judge-screen';
import type { MuseResultsResponse } from '@/types/muse-results';
import type { Signal, SignalsResponse } from '@/types/signal';
import type { StrategyPerformanceResponse } from '@/types/performance';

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

export async function fetchSignal(ticker: string): Promise<Signal> {
  const res = await fetch(`${API_BASE_URL}/api/signals/${ticker}`, {
    cache: 'no-store',
  });
  if (!res.ok) throw new Error(`API ${res.status}: /api/signals/${ticker}`);
  return res.json() as Promise<Signal>;
}

export async function fetchStrategyPerformance(): Promise<StrategyPerformanceResponse> {
  const res = await fetch(`${API_BASE_URL}/api/strategy-performance`, {
    cache: 'no-store',
  });
  if (!res.ok) throw new Error(`API ${res.status}: /api/strategy-performance`);
  return res.json() as Promise<StrategyPerformanceResponse>;
}

export async function fetchMuseResults(): Promise<MuseResultsResponse> {
  const res = await fetch(`${API_BASE_URL}/api/muse-results`, { cache: 'no-store' });
  if (!res.ok) throw new Error(`API ${res.status}: /api/muse-results`);
  return res.json() as Promise<MuseResultsResponse>;
}

export async function fetchJudgeScreen(): Promise<JudgeScreenResponse> {
  const res = await fetch(`${API_BASE_URL}/api/judge-screen`, { cache: 'no-store' });
  if (!res.ok) throw new Error(`API ${res.status}: /api/judge-screen`);
  return res.json() as Promise<JudgeScreenResponse>;
}
