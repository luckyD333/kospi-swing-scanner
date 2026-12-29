import MenuRow from '@/components/MenuRow';
import TopNav from '@/components/TopNav';
import { fetchPerformance } from '@/lib/api';
import Performance from './Performance';

export default async function PerformancePage() {
  const data = await fetchPerformance().catch(() => null);
  return (
    <>
      <TopNav />
      <MenuRow />
      <Performance data={data} />
    </>
  );
}
