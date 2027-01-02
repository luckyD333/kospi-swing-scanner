import { fetchSignals } from '@/lib/api';
import TopNav from './TopNav';

export default async function fetchMarketNav(current?: string) {
  const data = await fetchSignals().catch(() => null);
  return <MarketNav data={data} current={current} />;
}

export function MarketNav({ data, current }: {
  data: Awaited<ReturnType<typeof fetchSignals>> | null;
  current?: string;
}) {
  return (
    <TopNav
      current={current}
      fearGreed={data?.fear_greed}
      marketPhase={data?.market_phase}
      marketAxes={data?.market_axes}
      marketIndices={data?.market_indices}
      vKospi={data?.v_kospi}
    />
  );
}
