import { fetchSignals } from '@/lib/api';
import { adaptSignal } from '@/lib/adapt';
import CatalogClient from '@/components/CatalogClient';

export default async function Page() {
  const data = await fetchSignals();
  const cards = data.signals.map(s => adaptSignal(s, data.generated_at_display));

  return (
    <CatalogClient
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
    />
  );
}
