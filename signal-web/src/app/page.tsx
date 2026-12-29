import { fetchJudgeScreen, fetchMuseResults, fetchSignals } from '@/lib/api';
import { confirmedTickers } from '@/lib/catalog';
import HomeSections from '@/components/HomeSections';
import { adaptSignal } from '@/lib/adapt';
import CatalogClient from '@/components/CatalogClient';

export default async function Page() {
  const [data, screen, muse] = await Promise.all([
    fetchSignals().catch(() => null),
    fetchJudgeScreen().catch(() => null),
    fetchMuseResults().catch(() => null),
  ]);
  const cards = data?.signals.map(s => adaptSignal(s, data.generated_at_display)) ?? [];
  const confirmed = data?.scan_freshness_warning ? [] : confirmedTickers(cards);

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
    >
      <HomeSections confirmed={confirmed} screen={screen} muse={muse} />
    </CatalogClient>
  );
}
