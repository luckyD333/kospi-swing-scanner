import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchPerformance, fetchPlanPerformance } from '@/lib/api';
import Performance from './Performance';
import PlanLedger from './PlanLedger';

export default async function PerformancePage() {
  const [data, plans, nav] = await Promise.all([
    fetchPerformance().catch(() => null),
    fetchPlanPerformance().catch(() => null),
    fetchMarketNav(),
  ]);
  return (
    <>
      {nav}
      <MenuRow current="/performance" />
      <Performance data={data}><PlanLedger data={plans} /></Performance>
    </>
  );
}
