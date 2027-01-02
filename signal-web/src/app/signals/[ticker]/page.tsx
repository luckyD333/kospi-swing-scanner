import { notFound } from 'next/navigation';
import { fetchStockSnapshot, fetchPanel, fetchPerformance, fetchJudgeScreen, fetchLlmDetail, fetchMuseResults, fetchPlanJudgments, fetchSignal, fetchSignals, fetchStockDetail } from '@/lib/api';
import { adaptDetailV2, adaptSignal } from '@/lib/adapt';
import { activeSignalCards, groupSignalCards, isHidden, signalTickers } from '@/lib/catalog';
import { naverFinanceUrl } from '@/lib/external-links';
import { orderedCandidates, readHomeCandidates } from '@/lib/home-candidates';
import { judgmentFor } from '@/lib/plan-judgments';
import DetailClient, { type DetailSource } from '@/components/DetailClient';

export default async function Page({ params }: { params: Promise<{ ticker: string }> }) {
  const { ticker } = await params;
  if (!/^[0-9a-z]{6}$/i.test(ticker)) notFound();
  const same = (code: string) => code.toUpperCase() === ticker.toUpperCase();

  // 신호가 없으면 null, 조회에 실패하면 undefined
  const [signal, context, muse, judge, judgments, llm, stockDetail, panel, saved] = await Promise.all([
    fetchSignal(ticker).catch((error: Error) => error.message.startsWith('API 404') ? null : undefined),
    fetchSignals().catch(() => null),
    fetchMuseResults().catch(() => null),
    fetchJudgeScreen().catch(() => null),
    fetchPlanJudgments().catch(() => null),
    fetchLlmDetail(ticker).catch(() => null),
    // 404는 공개 종목 없음(null), 그 외 실패는 undefined로 구분한다.
    fetchStockDetail(ticker).catch(() => undefined),
    fetchPanel(ticker).catch(() => undefined),
    fetchStockSnapshot(ticker).catch(() => undefined),
  ]);

  const screen = judge?.status === 'ok' ? judge : null;
  const pick = muse?.latest?.picks.find(p => same(p.code));
  const stock = screen?.stocks.find(s => same(s.code));
  const failed = screen?.failed?.find(s => same(s.code));
  const item = pick ?? stock ?? failed;
  const llmJudgments = llm?.judgments ?? [];
  const representative = llm?.representativeJudgment ?? null;
  const finalValue = llm?.finalValue ?? null;

  const hasPublic = signal || item || panel?.summary || llmJudgments.length
    || representative || finalValue || stockDetail;
  const performance = !hasPublic
    ? await fetchPerformance().catch(() => null) : undefined;
  // 보유 여부는 존재 확인에만 쓰고 가격·계좌 정보는 화면에 쓰지 않는다.
  const holding = performance?.accounts?.flatMap(a => a.positions).find(p => same(p.ticker));
  if (!hasPublic && !holding) {
    // 일부 조회가 실패했다면 없는 종목이라고 단정할 수 없다.
    if (signal === undefined || !muse || !judge || !llm || stockDetail === undefined
      || panel === undefined || performance === null) {
      throw new Error('종목 데이터를 불러오지 못했습니다');
    }
    notFound();
  }

  const signals = signalTickers(context);
  const candidates = signals && readHomeCandidates(screen, signals.confirmed);
  const candidate = candidates ? orderedCandidates(candidates).find(c => same(c.stock.code)) : undefined;

  // 전략 목록을 조회하지 못하면 만료 여부를 확인할 수 없으므로 선정된 것으로 보지 않는다.
  // 상세 API의 점수순 matches 대신 목록과 같은 순위의 유효한 전략을 먼저 놓는다.
  const cards = context && signals?.confirmed.some(same)
    ? activeSignalCards(context.signals.filter(s => same(s.ticker))
      .map(s => adaptSignal(s, context.generated_at_display))).filter(c => !isHidden(c))
    : [];
  const representativeCard = groupSignalCards(cards)[0];
  const matches = (signal?.matches ?? []).filter(m =>
    !m.signal_freshness?.plan_expired && m.signal_status !== 'STALE' && m.signal_status !== 'STOPPED_OUT' &&
    m.signal_status !== 'TARGET_REACHED' &&
    cards.some(c => c.strategyId === m.strategy.id && c.timeframe === (m.strategy.timeframe ?? ''))
  );
  const primary = (m: typeof matches[number]) =>
    m.strategy.id === representativeCard?.strategyId && m.strategy.timeframe === representativeCard.timeframe;
  matches.sort((a, b) => Number(primary(b)) - Number(primary(a)));
  const showStrategy = matches.length > 0;

  const sources: DetailSource[] = [];
  if (showStrategy && context) sources.push({ id: 'strategy-reason', label: '전략 신호' });
  if (pick || panel?.summary) sources.push({ id: 'judgment', label: 'AI 분석' });
  if (stock) sources.push({ id: 'conditions', label: '기술 분석' });
  // 탈락한 판정만 있으면 선정 출처가 아니므로 배지를 달지 않고 구역만 보여 준다.
  if (llmJudgments.some(j => j.passed) || representative?.passed) {
    sources.push({ id: 'source-llm', label: 'LLM 판정' });
  }

  const notices: string[] = [];
  if (signal === undefined) {
    notices.push('전략 신호를 불러오지 못했습니다');
  } else if (!context) {
    notices.push('전략 신호 목록을 불러오지 못해 전략 선정 여부를 확인할 수 없습니다');
  } else if (signal && !showStrategy) {
    notices.push(context.scan_freshness_warning
      ? '전략 신호 스캔이 지연되어 전략 정보를 표시하지 않습니다'
      : '전략 신호는 만료되었거나 진입 시점이 지나 표시하지 않습니다');
  }
  if (!muse) notices.push('AI 분석을 불러오지 못했습니다');
  if (!judge) notices.push('기술 분석을 불러오지 못했습니다');
  if (!llm) notices.push('LLM 판정을 불러오지 못했습니다');
  if (stockDetail === undefined && !llm?.quoteSnapshot) notices.push('최신 시세를 불러오지 못했습니다');

  // 헤더 가격은 단일 스냅샷 객체에서만 온다. 선정·기술·보유 가격은 후보가 아니다.
  const quoteSnapshot = stockDetail?.quoteSnapshot ?? llm?.quoteSnapshot ?? null;
  const detail = adaptDetailV2(signal ? { ...signal, matches } : {
    ticker: ticker.toUpperCase(),
    name: pick?.name ?? stock?.name ?? failed?.name ?? stockDetail?.name ?? llm?.name ?? ticker,
    generated_at_display: context?.generated_at_display,
    external_links: { naver_finance: naverFinanceUrl(ticker.toUpperCase()) },
  });
  const now = Date.now();
  const strategyReason = signal === undefined ? '전략 신호 조회 실패'
    : !context ? '전략 신호 목록 조회 실패'
    : context.scan_freshness_warning ? '전략 신호 스캔 지연'
    : signal?.matches?.length ? '전략 신호 만료 또는 진입 시점 경과'
    : '현재 확인된 전략 신호 없음';

  return (
    <DetailClient key={ticker}
      detail={detail}
      quoteSnapshot={quoteSnapshot}
      sources={sources}
      notices={notices}
      ai={{
        panel, now, pick: pick ?? null,
        pickGeneratedAt: pick && muse?.latest?.generated_at,
        discussion: pick && muse?.latest?.discussion?.filter(turn => turn.code && same(turn.code)),
        pickReason: !muse ? 'AI 분석 목록 조회 실패' : 'AI 최종 10에 선정되지 않음',
        representative,
        finalValue,
        referencePlan: llm?.referencePlan ?? null,
        disclosureObservation: llm?.disclosureObservation ?? null,
        planReason: !llm ? 'AI 매매 계획 조회 실패' : undefined,
        llmJudgments, llmReason: !llm ? 'LLM 전략별 판정 조회 실패' : 'LLM 전략별 판정 없음',
      }}
      technical={{
        now, stock: stock ?? null,
        screen: screen && stock ? { generated_at: screen.generated_at, algorithms: screen.algorithms } : null,
        stockReason: stock ? undefined : !judge ? '기술 분석 조회 실패' : failed?.reason || '현재 기술 분석 결과에 없음',
        candidate: candidate && {
          label: candidate.label, tone: candidate.tone, combination: candidate.combination, remaining: candidate.remaining,
        },
        judgment: stock && judgmentFor(judgments, stock),
        matches: detail.matches, showStrategy, strategyReason,
        generatedAtDisplay: detail.generatedAtDisplay, signalDate: detail.signalDate,
      }}
      bulls={stockDetail?.bulls}
      bears={stockDetail?.bears}
      bullBearReason={stockDetail === undefined ? '찬반 근거 조회 실패'
        : stockDetail === null ? '서버 선별 근거 없음' : undefined}
      marketIndices={context?.market_indices ?? {}}
      targetDateDisplay={context?.target_date_display}
      saved={saved}
      marketBreadth={context?.market_breadth}
      marketAxes={context?.market_axes}
      fearGreed={context?.fear_greed ?? null}
      vKospi={context?.v_kospi ?? null}
      scanFreshnessWarning={context?.scan_freshness_warning}
      marketPhase={context?.market_phase ?? null}
    />
  );
}
