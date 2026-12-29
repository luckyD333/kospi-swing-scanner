import JudgeList from '@/components/JudgeList';
import JudgeRefresh from '@/components/JudgeRefresh';
import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchMuseMarket, fetchMuseResults } from '@/lib/api';

export default async function JudgePage() {
  const [data, market, nav] = await Promise.all([
    fetchMuseResults().catch(() => null),
    fetchMuseMarket(undefined, AbortSignal.timeout(2_000)).catch(() => null),
    fetchMarketNav(),
  ]);
  return (
    <>
      {nav}
      <MenuRow current="/judge" />
      {market?.latest && (
        <a href="/market" style={{
          display: 'block', margin: '16px auto 0', maxWidth: 1040, padding: '0 clamp(16px, 5vw, 40px)',
          color: 'var(--link)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
        }}>시황 · {market.latest.title}</a>
      )}
      <JudgeRefresh />
      <JudgeList data={data} now={Date.now()} />
    </>
  );
}
