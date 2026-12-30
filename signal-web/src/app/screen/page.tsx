import JudgeRefresh from '@/components/JudgeRefresh';
import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchJudgeScreen } from '@/lib/api';
import JudgeScreen from './JudgeScreen';

export default async function ScreenPage() {
  const [data, nav] = await Promise.all([
    fetchJudgeScreen().catch(() => null),
    fetchMarketNav(),
  ]);
  return (
    <>
      <JudgeRefresh />
      {nav}
      <MenuRow current="/screen" />
      <JudgeScreen data={data} now={Date.now()} />
    </>
  );
}
