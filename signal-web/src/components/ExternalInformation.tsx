import { formatKST } from '@/lib/judge';
import type { ExternalInformation as Item } from '@/types/external-information';
import DetailSection from './DetailSection';

const KIND_LABELS: Record<Item['kind'], string> = {
  trade_plan: '외부 매매 계획',
  price: '외부 가격',
  recommendation: '외부 추천',
  news: '외부 뉴스',
  market_commentary: '외부 시황',
};

const text = (value: unknown) => typeof value === 'string' && value ? value : null;
const num = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) ? value.toLocaleString('ko-KR') : null;

function Body({ item }: { item: Item }) {
  const p = item.payload;
  if (item.kind === 'trade_plan') {
    return <p>
      진입 {num(p.entry) ?? '—'} · 손절 {num(p.stop) ?? '—'} · 목표 {num(p.target) ?? '—'}
      {num(p.holding_days) && <> · 보유 {num(p.holding_days)}일</>}
      {text(p.reason) && <><br />{text(p.reason)}</>}
    </p>;
  }
  if (item.kind === 'price') {
    return <p>{text(p.price_type) ?? '가격'} {num(p.price) ?? '—'} {text(p.currency) ?? ''}</p>;
  }
  if (item.kind === 'recommendation') {
    return <p>
      {text(p.grade) ?? '추천'} · 점수 {num(p.score) ?? '—'}
      {typeof p.confidence === 'number' && <> · 신뢰도 {Math.round(p.confidence * 100)}%</>}
      {text(p.reason) && <><br />{text(p.reason)}</>}
    </p>;
  }
  if (item.kind === 'news') {
    const url = text(p.url);
    return <p>
      {url ? <a href={url} target="_blank" rel="noopener noreferrer">{text(p.title)} ↗</a> : text(p.title)}
      {text(p.summary) && <><br />{text(p.summary)}</>}
    </p>;
  }
  return <p><strong>{text(p.title)}</strong>{text(p.body) && <><br />{text(p.body)}</>}</p>;
}

/** 외부 서비스가 보낸 추가 정보. 출처와 기준 시각을 함께 표시하고 판정·주문에는 반영하지 않는다. */
export default function ExternalInformation({ items }: { items: Item[] }) {
  if (!items.length) return null;
  return (
    <DetailSection title="외부 추가 정보">
      {items.map(item => (
        <article key={`${item.service_id}-${item.external_id}-${item.kind}`}>
          <p>
            <strong>{KIND_LABELS[item.kind]}</strong>
            {' · 출처 '}{item.source ?? item.service_id}
            {' · 기준 '}{formatKST(item.as_of)}
          </p>
          <Body item={item} />
        </article>
      ))}
      <p>외부 서비스가 제공한 참고 정보이며 판정과 주문에는 반영하지 않습니다.</p>
    </DetailSection>
  );
}
