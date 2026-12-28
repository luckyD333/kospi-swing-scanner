import MenuRow from '@/components/MenuRow';
import TopNav from '@/components/TopNav';
import { fetchJudgeScreen } from '@/lib/api';
import JudgeScreen from './JudgeScreen';

export default async function ScreenPage() {
  const data = await fetchJudgeScreen().catch(() => null);
  return (
    <>
      <TopNav />
      <MenuRow />
      <JudgeScreen data={data} now={Date.now()} />
    </>
  );
}
