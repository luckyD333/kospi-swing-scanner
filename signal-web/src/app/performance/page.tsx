import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchPerformance } from '@/lib/api';
import Performance from './Performance';

export default async function PerformancePage() {
  const [data, nav] = await Promise.all([
    fetchPerformance().catch(() => null),
    fetchMarketNav(),
  ]);
  return (
    <>
      {nav}
      <MenuRow current="/performance" />
      <Performance data={data} />
    </>
  );
}
