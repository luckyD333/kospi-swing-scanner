import { unavailable } from '@/lib/detail-view';
import { DetailItem } from './DetailSection';
import styles from './Detail.module.css';

// 서버 규칙 선별 결과만 표시한다. 부족한 슬롯은 근거를 만들지 않고 비워 둔다.
function Slots({ items, reason }: { items?: string[]; reason?: string }) {
  if (!items) return <p className={styles.meta}>{unavailable(reason || '찬반 근거 없음')}</p>;
  const slots = [...items.slice(0, 3)];
  while (slots.length < 3) slots.push('확인 가능한 추가 근거 없음');
  return <ol className={styles.bullBear}>
    {slots.map((text, i) => <li key={i}
      className={text === '확인 가능한 추가 근거 없음' ? styles.meta : undefined}>{text}</li>)}
  </ol>;
}

export default function BullBearSection({ bulls, bears, reason }: {
  bulls?: string[];
  bears?: string[];
  reason?: string;
}) {
  return <div className={styles.bullBearGrid}>
    <DetailItem item="bulls" title="Bulls · 찬성 근거">
      <Slots items={bulls} reason={reason} />
    </DetailItem>
    <DetailItem item="bears" title="Bears · 반대 근거">
      <Slots items={bears} reason={reason} />
    </DetailItem>
    <p className={styles.meta}>서버 규칙 선별 · 조건·수급·공시·뉴스 실측 근거만 사용</p>
  </div>;
}
