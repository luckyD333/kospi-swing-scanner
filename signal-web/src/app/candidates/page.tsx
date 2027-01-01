import JudgeRefresh from '@/components/JudgeRefresh';
import HomeCandidates, { HomeSummary } from '@/components/HomeCandidates';
import { MarketNav } from '@/components/MarketNav';
import MenuRow from '@/components/MenuRow';
import { fetchJudgeScreen, fetchLlmSummaries, fetchSignals } from '@/lib/api';
import { signalTickers } from '@/lib/catalog';
import { orderedCandidates, readHomeCandidates } from '@/lib/home-candidates';

export default async function CandidatesPage() {
  const [data, screen] = await Promise.all([
    fetchSignals().catch(() => null),
    fetchJudgeScreen().catch(() => null),
  ]);
  // 확정 종목을 확인할 수 없으면 후보로 잘못 표시하지 않는다.
  const signals = signalTickers(data);
  const candidates = signals && readHomeCandidates(screen, signals.confirmed);
  const llm = await fetchLlmSummaries(
    candidates ? orderedCandidates(candidates).map(c => c.stock.code) : [],
  ).catch(() => null);

  return (
    <>
      <JudgeRefresh />
      <MenuRow current="/candidates" />
      <MarketNav data={data} />
      <main>
        {candidates && <HomeSummary data={candidates} />}
        <HomeCandidates data={candidates} llm={llm} />
      </main>
    </>
  );
}
