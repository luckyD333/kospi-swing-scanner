import JudgeRefresh from '@/components/JudgeRefresh';
import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchMuseResults, fetchPlanJudgments, fetchScreenList } from '@/lib/api';
import { listQuery, parseSelection } from '@/lib/judge-screen';
import JudgeScreen from './JudgeScreen';

export default async function ScreenPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const search = Object.entries(await searchParams).map(([key, value]) => [key, [value ?? ''].flat()[0]]);
  const query = listQuery(parseSelection(new URLSearchParams(search).toString()));
  const [data, nav, muse, judgments] = await Promise.all([
    fetchScreenList(query).catch(() => null),
    fetchMarketNav(),
    fetchMuseResults('timestamp').catch(() => null),
    fetchPlanJudgments().catch(() => null),
  ]);
  return (
    <>
      <JudgeRefresh />
      <MenuRow current="/screen" />
      {nav}
      <JudgeScreen data={data} query={query} museAt={muse?.latest?.generated_at} judgments={judgments} now={Date.now()} />
    </>
  );
}
