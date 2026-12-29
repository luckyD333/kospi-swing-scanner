import { fetchSignals } from '@/lib/api';
import TopNav from './TopNav';

export default async function fetchMarketNav() {
  const data = await fetchSignals().catch(() => null);
  return <MarketNav data={data} />;
}

export function MarketNav({ data }: { data: Awaited<ReturnType<typeof fetchSignals>> | null }) {
  return (
    <TopNav
      fearGreed={data?.fear_greed}
      marketPhase={data?.market_phase}
      marketAxes={data?.market_axes}
      marketIndices={data?.market_indices}
      vKospi={data?.v_kospi}
      generatedAtDisplay={data?.generated_at_display}
    />
  );
}
