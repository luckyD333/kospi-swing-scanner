import JudgeRefresh from '@/components/JudgeRefresh';
import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchJudgeScreen, fetchLlmSummaries, fetchMuseResults, fetchPlanJudgments } from '@/lib/api';
import JudgeScreen from './JudgeScreen';

export default async function ScreenPage() {
  const [data, nav, muse, judgments] = await Promise.all([
    fetchJudgeScreen().catch(() => null),
    fetchMarketNav(),
    fetchMuseResults('timestamp').catch(() => null),
    fetchPlanJudgments().catch(() => null),
  ]);
  const llm = await fetchLlmSummaries(data?.stocks.map(s => s.code) ?? []).catch(() => null);
  return (
    <>
      <JudgeRefresh />
      <MenuRow current="/screen" />
      {nav}
      <JudgeScreen data={data} museAt={muse?.latest?.generated_at} judgments={judgments} llm={llm} now={Date.now()} />
    </>
  );
}
