import JudgeRefresh from '@/components/JudgeRefresh';
import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchJudgeScreen, fetchMuseResults } from '@/lib/api';
import JudgeScreen from './JudgeScreen';

export default async function ScreenPage() {
  const [data, nav, muse] = await Promise.all([
    fetchJudgeScreen().catch(() => null),
    fetchMarketNav(),
    fetchMuseResults().catch(() => null),
  ]);
  return (
    <>
      <JudgeRefresh />
      {nav}
      <MenuRow current="/screen" />
      <JudgeScreen data={data} museAt={muse?.latest?.generated_at} now={Date.now()} />
    </>
  );
}
