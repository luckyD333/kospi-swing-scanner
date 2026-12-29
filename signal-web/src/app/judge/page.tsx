import JudgeList from '@/components/JudgeList';
import JudgeRefresh from '@/components/JudgeRefresh';
import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchMuseResults } from '@/lib/api';

export default async function JudgePage() {
  const [data, nav] = await Promise.all([
    fetchMuseResults().catch(() => null),
    fetchMarketNav(),
  ]);
  return (
    <>
      {nav}
      <MenuRow current="/judge" />
      <JudgeRefresh />
      <JudgeList data={data} now={Date.now()} />
    </>
  );
}
