import JudgeList from '@/components/JudgeList';
import JudgeRefresh from '@/components/JudgeRefresh';
import MenuRow from '@/components/MenuRow';
import TopNav from '@/components/TopNav';
import { fetchMuseResults } from '@/lib/api';

export default async function JudgePage() {
  const data = await fetchMuseResults().catch(() => null);
  return (
    <>
      <TopNav />
      <MenuRow current="/judge" />
      <JudgeRefresh />
      <JudgeList data={data} now={Date.now()} />
    </>
  );
}
