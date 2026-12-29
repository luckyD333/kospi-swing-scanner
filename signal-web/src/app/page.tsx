import { fetchJudgeScreen, fetchSignals } from '@/lib/api';
import { confirmedTickers } from '@/lib/catalog';
import { readHomeCandidates } from '@/lib/home-candidates';
import HomeCandidates, { HomeSummary } from '@/components/HomeCandidates';
import { adaptSignal } from '@/lib/adapt';
import CatalogClient from '@/components/CatalogClient';

export default async function Page() {
  const [data, screen] = await Promise.all([fetchSignals(), fetchJudgeScreen().catch(() => null)]);
  const cards = data.signals.map(s => adaptSignal(s, data.generated_at_display));

  const candidates = readHomeCandidates(screen, confirmedTickers(cards));

  return (
    <CatalogClient
      summary={candidates && <HomeSummary data={candidates} />}
      cards={cards}
      marketIndices={data.market_indices}
      generatedAtDisplay={data.generated_at_display}
      targetDateDisplay={data.target_date_display}
      marketPhase={data.market_phase ?? null}
      marketBreadth={data.market_breadth}
      marketAxes={data.market_axes}
      fearGreed={data.fear_greed ?? null}
      vKospi={data.v_kospi ?? null}
      scanFreshnessWarning={data.scan_freshness_warning}
      generatedAt={data.generated_at}
    >
      <HomeCandidates data={candidates} />
    </CatalogClient>
  );
}
