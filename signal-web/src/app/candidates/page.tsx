import JudgeRefresh from '@/components/JudgeRefresh';
import HomeCandidates, { HomeSummary } from '@/components/HomeCandidates';
import { MarketNav } from '@/components/MarketNav';
import MenuRow from '@/components/MenuRow';
import { fetchJudgeScreen, fetchSignals } from '@/lib/api';
import { confirmedSignals } from '@/lib/catalog';
import { readHomeCandidates } from '@/lib/home-candidates';

export default async function CandidatesPage() {
  const [data, screen] = await Promise.all([
    fetchSignals().catch(() => null),
    fetchJudgeScreen().catch(() => null),
  ]);
  // 확정 종목을 확인할 수 없으면 후보로 잘못 표시하지 않는다.
  const confirmed = confirmedSignals(data);
  const candidates = confirmed && readHomeCandidates(screen, confirmed);

  return (
    <>
      <JudgeRefresh />
      <MarketNav data={data} />
      <MenuRow current="/candidates" />
      <main>
        {candidates && <HomeSummary data={candidates} />}
        <HomeCandidates data={candidates} />
      </main>
    </>
  );
}
