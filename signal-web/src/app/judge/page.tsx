import JudgeList from '@/components/JudgeList';
import JudgeRefresh from '@/components/JudgeRefresh';
import TopNav from '@/components/TopNav';
import { fetchMuseResults } from '@/lib/api';

export default async function JudgePage() {
  const data = await fetchMuseResults().catch(() => null);
  return (
    <>
      <TopNav />
      <JudgeRefresh />
      <JudgeList data={data} now={Date.now()} />
    </>
  );
}
