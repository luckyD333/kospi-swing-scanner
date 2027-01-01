import Link from 'next/link';
import JudgeRefresh from '@/components/JudgeRefresh';
import HomeCandidates, { HomeSummary } from '@/components/HomeCandidates';
import { MarketNav } from '@/components/MarketNav';
import MenuRow from '@/components/MenuRow';
import PageHeader from '@/components/PageHeader';
import styles from '@/components/Page.module.css';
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
      <main className={styles.page}>
        <PageHeader
          title="신호 대기"
          meta={candidates && <HomeSummary data={candidates} />}
          action={<Link href="/screen" className={styles.button} style={{ textDecoration: 'none' }}>기술 분석에서 조건으로 찾기</Link>}
        >
          아직 매수 신호가 아닌 종목입니다. 핵심조합의 남은 조건이 적은 순서로 보여 주며, 신호가 확정된 종목은 홈에 있습니다
        </PageHeader>
        <HomeCandidates data={candidates} llm={llm} />
      </main>
    </>
  );
}
