import JudgeList from '@/components/JudgeList';
import JudgeRefresh from '@/components/JudgeRefresh';
import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchLlmSummaries, fetchMuseResults } from '@/lib/api';

export default async function JudgePage() {
  const [data, nav] = await Promise.all([
    fetchMuseResults().catch(() => null),
    fetchMarketNav(),
  ]);
  const llm = await fetchLlmSummaries(data?.latest?.picks.map(p => p.code) ?? []).catch(() => null);
  return (
    <>
      {nav}
      <MenuRow current="/judge" />
      <JudgeRefresh />
      <JudgeList data={data} llm={llm} now={Date.now()} />
    </>
  );
}
