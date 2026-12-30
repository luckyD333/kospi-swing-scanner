import { fetchJudgeScreen, fetchMuseResults, fetchSignals } from '@/lib/api';
import { adaptSignal } from '@/lib/adapt';
import CatalogClient from '@/components/CatalogClient';
import { homeMuse, homeScreen } from '@/lib/home-grid';

export default async function Page() {
  const [data, screen, muse] = await Promise.all([
    fetchSignals().catch(() => null),
    fetchJudgeScreen().catch(() => null),
    fetchMuseResults('home').catch(() => null),
  ]);
  const cards = data?.signals.map(s => adaptSignal(s, data.generated_at_display)) ?? [];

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
      muse={homeMuse(muse)}
      screen={homeScreen(screen)}
    />
  );
}
