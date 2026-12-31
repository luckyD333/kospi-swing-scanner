import { fetchCatalog, fetchJudgeScreen, fetchLlmSummaries, fetchMuseResults, fetchSignals } from '@/lib/api';
import { adaptSignal } from '@/lib/adapt';
import CatalogClient from '@/components/CatalogClient';
import { homeMuse, homeScreen } from '@/lib/home-grid';

export default async function Page() {
  const [data, screenData, museData, catalog] = await Promise.all([
    fetchSignals().catch(() => null),
    fetchJudgeScreen().catch(() => null),
    fetchMuseResults('home').catch(() => null),
    // 홈 기본 목록·순서는 서버 카탈로그가 정한다(실패하면 기존 계산으로 표시).
    fetchCatalog(),
  ]);
  const cards = data?.signals.map(s => adaptSignal(s, data.generated_at_display)) ?? [];
  const muse = homeMuse(museData);
  const screen = homeScreen(screenData);
  const llm = await fetchLlmSummaries([
    ...cards.map(c => c.ticker),
    ...muse?.picks.map(p => p.code) ?? [],
    ...screen?.stocks.map(s => s.code) ?? [],
  ]).catch(() => null);

  return (
    <CatalogClient
      signalsFailed={!data}
      cards={cards}
      marketIndices={data?.market_indices ?? {}}
      generatedAtDisplay={data?.generated_at_display ?? ''}
      targetDateDisplay={data?.target_date_display}
      marketPhase={data?.market_phase ?? null}
      marketBreadth={data?.market_breadth}
      marketAxes={data?.market_axes}
      fearGreed={data?.fear_greed ?? null}
      vKospi={data?.v_kospi ?? null}
      scanFreshnessWarning={data?.scan_freshness_warning}
      generatedAt={data?.generated_at}
      muse={muse}
      screen={screen}
      llm={llm}
      initialOrder={catalog?.items.map(item => ({ ticker: item.ticker, source: item.source })) ?? null}
    />
  );
}
